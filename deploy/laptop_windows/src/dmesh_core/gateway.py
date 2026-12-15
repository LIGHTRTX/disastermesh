"""Raspberry Pi store-and-forward gateway engine (sans-IO).

Upstream  = camera link (Pi is BLE central, camera is peripheral).
Downstream = laptop link (Pi is BLE peripheral, laptop is central).

Reliability is hop-by-hop: the gateway ACKs a unit to the camera once the unit is
complete, validated and stored. It then owns the unit and re-fragments it for the
downstream link's own MTU, preserving (node, session, stream, frame, layer),
timestamp, priority and keyframe flag. A unit leaves the store only when the laptop
ACKs it, it expires, or it is evicted by the overflow policy.
"""
from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field

from . import constants as C
from .link import (Reassembler, ReassemblerConfig, ReliableSender, SenderConfig, SeqWindow,
                   control_packet, fragment_unit)
from .packet import Packet, ProtocolError, TelemetryRecord, decode_control, decode_packet, \
    decode_unit, payload_size_for_mtu

log = logging.getLogger("dmesh.gateway")

TELEMETRY_STREAM = 0xFE
STATUS_STREAM = 0xFD


@dataclass
class GatewayConfig:
    node_id: int = 0x20
    session_id: int = 1
    telemetry_node_id: int = 0x30
    window: int = 4
    reassembly: ReassemblerConfig = field(default_factory=ReassemblerConfig)
    sender: SenderConfig = field(default_factory=lambda: SenderConfig(max_objects=8,
                                                                       max_bytes=1 << 20))


class GatewayEngine:
    def __init__(self, store, cfg: GatewayConfig | None = None, clock=time.time):
        self.cfg = cfg or GatewayConfig()
        self.store = store
        self.clock = clock  # wall clock for store expiry; `now` args are monotonic link time
        self.reasm = Reassembler(self.cfg.reassembly)
        self.up_seq = SeqWindow()
        self.down_seq = SeqWindow()
        self.down: ReliableSender | None = None
        self.down_payload = 0
        self.up_out: deque[bytes] = deque()
        self._up_ctl_seq = 0
        self._telem_seq = 0
        self.upstream_connected = False
        self.events: deque[dict] = deque(maxlen=200)
        self.stats = {"rx_packets": 0, "rx_invalid": 0, "rx_duplicate_seq": 0, "units_stored": 0,
                      "units_rejected": 0, "units_forwarded_acked": 0, "telemetry_in": 0,
                      "invalid_reasons": {}}

    # ------------------------------------------------------------ helpers
    def _event(self, kind, **kw):
        self.events.append({"t": self.clock(), "event": kind, **kw})

    def _invalid(self, code):
        self.stats["rx_invalid"] += 1
        r = self.stats["invalid_reasons"]
        r[code] = r.get(code, 0) + 1

    def _queue_up(self, pkt: Packet):
        pkt.seq = self._up_ctl_seq
        self._up_ctl_seq = (self._up_ctl_seq + 1) & 0xFFFF
        self.up_out.append(pkt.encode())

    # ------------------------------------------------------------ upstream (camera)
    def upstream_connection(self, connected: bool):
        self.upstream_connected = connected
        self.up_seq.reset()
        self._event("upstream_" + ("connected" if connected else "disconnected"))

    def on_upstream_bytes(self, raw: bytes, now: float) -> None:
        self.stats["rx_packets"] += 1
        try:
            pkt = decode_packet(raw)
        except ProtocolError as e:
            self._invalid(e.code)
            self._event("invalid_packet", code=e.code, link="upstream")
            return
        if not self.up_seq.check(pkt.seq):
            self.stats["rx_duplicate_seq"] += 1
            return
        if pkt.type == C.PT_DATA:
            ev = self.reasm.add(pkt, now)
            if ev.kind == "duplicate_complete":
                self._queue_up(control_packet(C.PT_ACK, pkt, frag_count=pkt.frag_count))
            elif ev.kind == "rejected":
                self._invalid(ev.reason)
            elif ev.kind == "complete":
                self._accept_unit(ev.obj)
        elif pkt.type == C.PT_STATUS:
            self._forward_single(pkt, now)
        elif pkt.type == C.PT_TELEMETRY:
            self._store_single(pkt, "telemetry")
        else:
            self._invalid("UNEXPECTED_TYPE_UPSTREAM")

    def _accept_unit(self, obj):
        try:
            unit = decode_unit(obj.data)
        except ProtocolError as e:
            # Packet CRCs passed but the unit body is corrupt: do not ACK, do not store.
            self.stats["units_rejected"] += 1
            self.reasm.forget(obj.key)
            self._invalid(e.code)
            self._event("unit_rejected", key=list(obj.key), code=e.code)
            return
        meta = {"flags": obj.flags, "timestamp_ms": obj.timestamp_ms,
                "content_type": unit.content_type, "received_at": self.clock()}
        ok = self.store.put(obj.key, "unit", obj.priority, obj.data, meta)
        if ok:
            self.stats["units_stored"] += 1
            self._queue_up(control_packet(C.PT_ACK, obj.key, frag_count=obj.frag_count))
            self._event("unit_stored", key=list(obj.key), bytes=len(obj.data),
                        priority=obj.priority)
        else:
            # Not ACKed: the camera keeps it and may retry once the store drains.
            self.reasm.forget(obj.key)
            self.stats["units_rejected"] += 1
            self._event("store_full", key=list(obj.key))

    def _store_single(self, pkt: Packet, kind: str):
        self.store.put(pkt.object_key, kind, pkt.priority, pkt.payload,
                       {"type": pkt.type, "timestamp_ms": pkt.timestamp_ms, "flags": pkt.flags})

    def _forward_single(self, pkt: Packet, now: float):
        if self.down is not None:
            p = Packet(type=pkt.type, node_id=pkt.node_id, session_id=pkt.session_id,
                       stream_id=STATUS_STREAM, frame_id=pkt.frame_id, layer=0,
                       timestamp_ms=pkt.timestamp_ms, flags=pkt.flags, payload=pkt.payload)
            self.down.submit([p], priority=C.PRIO_LOW, now=now, ttl_s=5.0, needs_ack=False)

    def ingest_telemetry(self, rec: TelemetryRecord, now_ms: int = 0) -> None:
        """Arduino record arrived over USB serial: buffer it as a TELEMETRY item."""
        self.stats["telemetry_in"] += 1
        key = (self.cfg.telemetry_node_id, self.cfg.session_id, TELEMETRY_STREAM,
               self._telem_seq, 0)
        self._telem_seq = (self._telem_seq + 1) & 0xFFFF
        self.store.put(key, "telemetry", C.PRIO_NORMAL, rec.encode(),
                       {"type": C.PT_TELEMETRY, "timestamp_ms": now_ms & 0xFFFFFFFF,
                        "flags": C.PRIO_NORMAL})

    def pop_upstream(self) -> bytes | None:
        return self.up_out.popleft() if self.up_out else None

    # ------------------------------------------------------------ downstream (laptop)
    def downstream_connection(self, connected: bool, mtu: int = C.PREFERRED_MTU):
        self.down_seq.reset()
        if connected:
            self.down_payload = payload_size_for_mtu(mtu)
            self.down = ReliableSender(self.cfg.sender)
            self._event("downstream_connected", mtu=mtu, payload=self.down_payload,
                        buffered=len(self.store))
        else:
            # In-flight state is discarded; units remain in the store for re-delivery.
            self.down = None
            self._event("downstream_disconnected", buffered=len(self.store))

    def set_downstream_mtu(self, mtu: int) -> None:
        """Called when the BLE stack reports the negotiated MTU (e.g. BlueZ WriteValue options)."""
        try:
            payload = payload_size_for_mtu(mtu)
        except ProtocolError as e:
            self._invalid(e.code)
            return
        if payload != self.down_payload:
            self.down_payload = payload
            self._event("downstream_mtu", mtu=mtu, payload=payload)

    def on_downstream_bytes(self, raw: bytes, now: float) -> None:
        try:
            pkt = decode_packet(raw)
        except ProtocolError as e:
            self._invalid(e.code)
            return
        if not self.down_seq.check(pkt.seq):
            return
        if pkt.type == C.PT_ACK:
            if self.store.remove(pkt.object_key):
                self.stats["units_forwarded_acked"] += 1
            if self.down:
                self.down.on_control(pkt, now)
        elif pkt.type == C.PT_NACK:
            if self.down:
                self.down.on_control(pkt, now)
        elif pkt.type == C.PT_CONTROL and pkt.payload[:1] == bytes([C.CTRL_HELLO_MTU]):
            # Laptop reports the ATT MTU it negotiated; re-fragment future units to fit.
            try:
                _, mtu = decode_control(pkt.payload)
            except ProtocolError as e:
                self._invalid(e.code)
                return
            self.set_downstream_mtu(mtu)
        elif pkt.type in (C.PT_KEYFRAME_REQUEST, C.PT_CONTROL):
            # Relay to the camera unchanged (addressed by node/session/stream).
            self._queue_up(Packet(type=pkt.type, node_id=pkt.node_id, session_id=pkt.session_id,
                                  stream_id=pkt.stream_id, frame_id=pkt.frame_id,
                                  layer=pkt.layer, payload=pkt.payload))
            self._event("relayed_" + ("keyframe_request" if pkt.type == C.PT_KEYFRAME_REQUEST
                                      else "control"))
        else:
            self._invalid("UNEXPECTED_TYPE_DOWNSTREAM")

    def _refill(self, now: float):
        if self.down is None:
            return
        inflight = set(self.down.objects)
        free = self.cfg.window - len(inflight)
        if free <= 0:
            return
        for item in self.store.ordered(exclude=inflight)[:free]:
            ttl = max(0.5, item.expires - self.clock())
            if item.kind == "unit":
                node, session, stream, frame, layer = item.key
                pkts = fragment_unit(item.data, payload_size=self.down_payload, node_id=node,
                                     session_id=session, stream_id=stream, frame_id=frame,
                                     layer=layer, priority=item.priority,
                                     keyframe=bool(item.meta.get("flags", 0) & C.FLAG_KEYFRAME),
                                     timestamp_ms=item.meta.get("timestamp_ms", 0))
            else:
                node, session, stream, frame, layer = item.key
                pkts = [Packet(type=item.meta.get("type", C.PT_TELEMETRY), node_id=node,
                               session_id=session, stream_id=stream, frame_id=frame, layer=layer,
                               timestamp_ms=item.meta.get("timestamp_ms", 0),
                               flags=item.priority, payload=item.data)]
            self.down.submit(pkts, priority=item.priority, now=now, ttl_s=ttl)

    def next_downstream(self, now: float) -> bytes | None:
        if self.down is None:
            return None
        self._refill(now)
        return self.down.next_packet(now)

    # ------------------------------------------------------------ housekeeping
    def tick(self, now: float) -> None:
        nacks, expired = self.reasm.tick(now)
        for n in nacks:
            self._queue_up(n)
        for k in expired:
            self._event("partial_expired", key=list(k))
        for k in self.store.expire():
            self._event("buffer_expired", key=list(k))
        if self.down:
            self.down.tick(now)

    def health(self) -> dict:
        return {
            "upstream_connected": self.upstream_connected,
            "downstream_connected": self.down is not None,
            "downstream_payload": self.down_payload,
            "store": self.store.snapshot(),
            "reassembly": dict(self.reasm.stats, partials=len(self.reasm.partials)),
            "downstream_sender": dict(self.down.stats) if self.down else None,
            "upstream_seq_gaps": self.up_seq.gaps,
            **{k: v for k, v in self.stats.items()},
        }
