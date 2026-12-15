"""Laptop-side receiver engine (sans-IO): reassembly, unit validation, MVE decoding,
refinement association, temporal reference safety, ACK/NACK/keyframe requests.

Every decoded image carries a provenance label so original evidence, deterministic
reconstructions and AI estimates are never confused:

  ORIGINAL_RECEIVED            bytes exactly as produced by the camera (JPEG as captured,
                               or bit-plane base+refinement reconstructed losslessly)
  DETERMINISTIC_PARTIAL        deterministic reconstruction from incomplete data
                               (e.g. MSB base without refinement) - lower precision
  DETERMINISTIC_RECONSTRUCTION deterministic lossy decode (temporal residual, learned
                               linear latent) - no invented content, but not the original
  AI_ESTIMATED                 reserved for generative/neural estimates; never evidence
"""
from __future__ import annotations

import io
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field

import numpy as np

from . import bitplane
from . import constants as C
from .link import Reassembler, ReassemblerConfig, SeqWindow, control_packet
from .packet import (Packet, ProtocolError, StatusRecord, TelemetryRecord, Unit, decode_packet,
                     decode_unit)
from .temporal import ReferenceError, TemporalDecoder

ORIGINAL_RECEIVED = "ORIGINAL_RECEIVED"
DETERMINISTIC_PARTIAL = "DETERMINISTIC_PARTIAL"
DETERMINISTIC_RECONSTRUCTION = "DETERMINISTIC_RECONSTRUCTION"
AI_ESTIMATED = "AI_ESTIMATED"
PROVENANCES = (ORIGINAL_RECEIVED, DETERMINISTIC_PARTIAL, DETERMINISTIC_RECONSTRUCTION, AI_ESTIMATED)

CONTENT_NAMES = {v: k for k, v in vars(C).items() if k.startswith("CT_")}


@dataclass
class FrameRecord:
    key: tuple                  # (node, session, stream, frame_id)
    content_type: int
    provenance: str
    image: np.ndarray | None
    raw_unit: bytes             # exact unit bytes as received (audit trail)
    timestamp_ms: int
    received_at: float
    latency_s: float
    priority: int
    status: str = "complete"
    notes: list = field(default_factory=list)

    def summary(self) -> dict:
        h, w = (self.image.shape[:2] if self.image is not None else (0, 0))
        return {"key": list(self.key), "frame_id": self.key[3], "node_id": self.key[0],
                "content_type": CONTENT_NAMES.get(self.content_type, str(self.content_type)),
                "provenance": self.provenance, "status": self.status, "width": w, "height": h,
                "bytes": len(self.raw_unit), "timestamp_ms": self.timestamp_ms,
                "received_at": self.received_at, "latency_s": round(self.latency_s, 4),
                "priority": self.priority, "notes": self.notes}


def decode_jpeg(data: bytes) -> np.ndarray:
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(data))
        if im.format != "JPEG":
            raise ProtocolError("NOT_JPEG", str(im.format))
        if im.width * im.height > 4096 * 4096:
            raise ProtocolError("JPEG_TOO_LARGE", f"{im.width}x{im.height}")
        return np.asarray(im.convert("RGB"))
    except ProtocolError:
        raise
    except Exception as e:  # PIL raises many types for corrupt data
        raise ProtocolError("JPEG_DECODE", str(e)) from e


class ReceiverEngine:
    def __init__(self, reasm_cfg: ReassemblerConfig | None = None, latent_codec=None,
                 max_frames: int = 200, refine_wait_s: float = 30.0, on_frame=None,
                 on_telemetry=None, clock=time.time):
        self.reasm = Reassembler(reasm_cfg)
        self.seq = SeqWindow()
        self.latent_codec = latent_codec
        self.temporal = TemporalDecoder()
        self.frames: OrderedDict[tuple, FrameRecord] = OrderedDict()
        self.bases: OrderedDict[tuple, Unit] = OrderedDict()
        self.max_frames = max_frames
        self.refine_wait_s = refine_wait_s
        self.out: deque[bytes] = deque()
        self._ctl_seq = 0
        self.on_frame = on_frame or (lambda rec: None)
        self.on_telemetry = on_telemetry or (lambda d: None)
        self.clock = clock
        self.telemetry: deque[dict] = deque(maxlen=500)
        self.device_status: dict = {}
        self.events: deque[dict] = deque(maxlen=300)
        self._keyframe_requested: dict[tuple, float] = {}
        self.stats = {"rx_packets": 0, "rx_bytes": 0, "invalid": 0, "dup_seq": 0,
                      "units": 0, "unit_errors": 0, "refine_rejected": 0, "keyframe_requests": 0,
                      "telemetry": 0, "invalid_reasons": {}}

    # -------------------------------------------------------------- utilities
    def _send(self, pkt: Packet):
        pkt.seq = self._ctl_seq
        self._ctl_seq = (self._ctl_seq + 1) & 0xFFFF
        self.out.append(pkt.encode())

    def pop_outgoing(self) -> bytes | None:
        return self.out.popleft() if self.out else None

    def _event(self, kind, **kw):
        self.events.append({"t": self.clock(), "event": kind, **kw})

    def _invalid(self, code):
        self.stats["invalid"] += 1
        r = self.stats["invalid_reasons"]
        r[code] = r.get(code, 0) + 1
        self._event("invalid", code=code)

    def link_reset(self):
        self.seq.reset()

    def _remember(self, rec: FrameRecord):
        self.frames[rec.key] = rec
        self.frames.move_to_end(rec.key)
        while len(self.frames) > self.max_frames:
            self.frames.popitem(last=False)
        self.on_frame(rec)

    # -------------------------------------------------------------- input
    def on_bytes(self, raw: bytes, now: float) -> None:
        self.stats["rx_packets"] += 1
        self.stats["rx_bytes"] += len(raw)
        try:
            pkt = decode_packet(raw)
        except ProtocolError as e:
            self._invalid(e.code)
            return
        if not self.seq.check(pkt.seq):
            self.stats["dup_seq"] += 1
            return
        if pkt.type == C.PT_DATA:
            ev = self.reasm.add(pkt, now)
            if ev.kind == "duplicate_complete":
                self._send(control_packet(C.PT_ACK, pkt, frag_count=pkt.frag_count))
            elif ev.kind == "rejected":
                self._invalid(ev.reason)
            elif ev.kind == "complete":
                self._on_object(ev.obj, now)
        elif pkt.type == C.PT_TELEMETRY:
            self._send(control_packet(C.PT_ACK, pkt))
            try:
                rec = TelemetryRecord.decode(pkt.payload)
            except ProtocolError as e:
                self._invalid(e.code)
                return
            d = rec.to_dict()
            d.update(node_id=pkt.node_id, received_at=self.clock(), timestamp_ms=pkt.timestamp_ms)
            self.telemetry.append(d)
            self.stats["telemetry"] += 1
            self.on_telemetry(d)
        elif pkt.type == C.PT_STATUS:
            try:
                st = StatusRecord.decode(pkt.payload)
                self.device_status[pkt.node_id] = dict(vars(st), received_at=self.clock())
            except ProtocolError as e:
                self._invalid(e.code)
        else:
            self._invalid("UNEXPECTED_TYPE")

    def _on_object(self, obj, now):
        node, session, stream, frame, layer = obj.key
        try:
            unit = decode_unit(obj.data)
        except ProtocolError as e:
            self.stats["unit_errors"] += 1
            self.reasm.forget(obj.key)
            self._invalid(e.code)
            return  # not ACKed -> sender keeps it / retries
        # ACK as soon as the unit is intact; decoding problems are not transport problems.
        self._send(control_packet(C.PT_ACK, obj.key, frag_count=obj.frag_count))
        self.stats["units"] += 1
        fkey = (node, session, stream, frame)
        base = dict(raw_unit=obj.data, timestamp_ms=obj.timestamp_ms, received_at=self.clock(),
                    latency_s=now - obj.first_seen, priority=obj.priority)
        ct = unit.content_type
        try:
            if ct == C.CT_JPEG:
                img = decode_jpeg(unit.body)
                self._remember(FrameRecord(fkey, ct, ORIGINAL_RECEIVED, img, **base))
            elif ct == C.CT_RAW_GRAY8:
                if len(unit.body) != unit.width * unit.height:
                    raise ProtocolError("RAW_LENGTH", "")
                img = np.frombuffer(unit.body, np.uint8).reshape(unit.height, unit.width)
                self._remember(FrameRecord(fkey, ct, ORIGINAL_RECEIVED, img, **base))
            elif ct == C.CT_BITPLANE_BASE:
                if unit.ref_frame_id != frame or layer != C.LAYER_BASE:
                    raise ProtocolError("BASE_FRAME_MISMATCH", f"{unit.ref_frame_id} vs {frame}")
                img = bitplane.decode_base(unit, fill="mid")
                self.bases[fkey] = unit
                while len(self.bases) > self.max_frames:
                    self.bases.popitem(last=False)
                rec = FrameRecord(fkey, ct, DETERMINISTIC_PARTIAL, img, status="awaiting_refinement",
                                  notes=[f"{unit.param_a}-MSB base only; low bits estimated as "
                                         "mid-step (deterministic, not observed)"], **base)
                self._remember(rec)
            elif ct == C.CT_BITPLANE_REFINE:
                self._apply_refine(unit, fkey, layer, base)
            elif ct in (C.CT_TEMPORAL_KEY, C.CT_TEMPORAL_DELTA):
                self._temporal(unit, fkey, base)
            elif ct == C.CT_MVE_LATENT:
                if self.latent_codec is None:
                    raise ProtocolError("NO_LATENT_MODEL", "receiver has no latent model loaded")
                img = self.latent_codec.decode(unit)
                self._remember(FrameRecord(fkey, ct, DETERMINISTIC_RECONSTRUCTION, img,
                                           notes=["learned linear latent decode (lossy)"], **base))
        except ProtocolError as e:
            self.reasm.forget(obj.key)
            self._invalid(e.code)
            self._event("decode_failed", key=list(fkey), code=e.code)

    def _apply_refine(self, unit, fkey, layer, base):
        if layer == C.LAYER_BASE or unit.ref_frame_id != fkey[3]:
            self.stats["refine_rejected"] += 1
            raise ProtocolError("REFINE_FRAME_MISMATCH",
                                f"packet frame {fkey[3]} / unit ref {unit.ref_frame_id} / layer {layer}")
        bunit = self.bases.get(fkey)
        if bunit is None:
            self.stats["refine_rejected"] += 1
            raise ProtocolError("REFINE_WITHOUT_BASE", f"no base for frame {fkey[3]}")
        try:
            img = bitplane.apply_refine(bunit, unit)
        except ProtocolError:
            self.stats["refine_rejected"] += 1
            raise
        prev = self.frames.get(fkey)
        rec = FrameRecord(fkey, C.CT_BITPLANE_REFINE, ORIGINAL_RECEIVED, img,
                          notes=["base + refinement: exact reconstruction"], **base)
        if prev is not None:
            rec.raw_unit = prev.raw_unit + base["raw_unit"]
            rec.timestamp_ms = prev.timestamp_ms
        self.bases.pop(fkey, None)
        self._remember(rec)

    def _temporal(self, unit, fkey, base):
        stream_key = fkey[:3]
        try:
            img = self.temporal.decode(unit, fkey)
        except ReferenceError as e:
            self._request_keyframe(fkey, str(e))
            rec = FrameRecord(fkey, unit.content_type, DETERMINISTIC_RECONSTRUCTION, None,
                              status="reference_missing", notes=[str(e)], **base)
            self._remember(rec)
            return
        self._keyframe_requested.pop(stream_key, None)
        self._remember(FrameRecord(fkey, unit.content_type, DETERMINISTIC_RECONSTRUCTION, img,
                                   notes=[f"temporal {'keyframe' if unit.content_type == C.CT_TEMPORAL_KEY else 'delta'}, "
                                          f"q={unit.param_a}"],
                                   **base))

    def _request_keyframe(self, fkey, reason):
        stream_key = fkey[:3]
        last = self._keyframe_requested.get(stream_key, -1e9)
        if self.clock() - last < 1.0:
            return  # rate-limit
        self._keyframe_requested[stream_key] = self.clock()
        node, session, stream, frame = fkey
        self._send(control_packet(C.PT_KEYFRAME_REQUEST, (node, session, stream, frame, 0)))
        self.stats["keyframe_requests"] += 1
        self._event("keyframe_requested", key=list(fkey), reason=reason)

    def tick(self, now: float) -> None:
        nacks, expired = self.reasm.tick(now)
        for n in nacks:
            self._send(n)
        for k in expired:
            self._event("frame_expired_incomplete", key=list(k))
        t = self.clock()
        for rec in self.frames.values():
            if rec.status == "awaiting_refinement" and t - rec.received_at > self.refine_wait_s:
                rec.status = "refinement_missing"
                rec.notes.append("refinement never arrived; image remains MSB-only estimate")

    def health(self) -> dict:
        return {"stats": self.stats, "reassembly": dict(self.reasm.stats,
                                                        partials=len(self.reasm.partials)),
                "seq_gaps": self.seq.gaps, "frames": len(self.frames),
                "temporal": self.temporal.stats}
