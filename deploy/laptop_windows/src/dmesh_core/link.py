"""Transport-independent (sans-IO) link layer for MVE-BLE/1.

* `fragment_unit`    – split an encoded unit into DATA packets.
* `Reassembler`      – receive side: dedup, bounds, reassembly, NACK generation, expiry.
* `ReliableSender`   – send side: priority scheduling, ACK/NACK handling, retransmission,
                       bounded queue with explicit drop accounting.

Neither class touches sockets/BLE. Real BLE adapters (Pi, laptop) and the simulator
feed bytes in and pull bytes out, so the simulator exercises exactly this code.
Time is always passed in explicitly (`now`, seconds, monotonic).
"""
from __future__ import annotations

import math
from collections import OrderedDict, deque
from dataclasses import dataclass, field

from . import constants as C
from .packet import Packet, ProtocolError, decode_nack_list, encode_nack_list

MIN_PAYLOAD = C.MIN_MTU - C.ATT_OVERHEAD - C.HEADER_SIZE - C.TRAILER_SIZE
MAX_FRAGMENTS = math.ceil(C.UNIT_MAX_SIZE / MIN_PAYLOAD)


def fragment_unit(data: bytes, *, payload_size: int, node_id: int, session_id: int,
                  stream_id: int, frame_id: int, layer: int, priority: int,
                  keyframe: bool = False, timestamp_ms: int = 0) -> list[Packet]:
    if not 1 <= payload_size <= C.MAX_PAYLOAD:
        raise ProtocolError("BAD_PAYLOAD_SIZE", str(payload_size))
    if not data:
        raise ProtocolError("EMPTY_UNIT", "nothing to send")
    if len(data) > C.UNIT_MAX_SIZE:
        raise ProtocolError("UNIT_TOO_LARGE", str(len(data)))
    count = math.ceil(len(data) / payload_size)
    if count > 0xFFFF:
        raise ProtocolError("TOO_MANY_FRAGMENTS", str(count))
    flags = (priority & C.FLAG_PRIORITY_MASK) | (C.FLAG_KEYFRAME if keyframe else 0)
    return [Packet(type=C.PT_DATA, node_id=node_id, session_id=session_id, stream_id=stream_id,
                   frame_id=frame_id, layer=layer, frag_index=i, frag_count=count,
                   timestamp_ms=timestamp_ms, flags=flags,
                   payload=data[i * payload_size:(i + 1) * payload_size])
            for i in range(count)]


def control_packet(ptype: int, ref: Packet | tuple, payload: bytes = b"", frag_count: int = 1,
                   timestamp_ms: int = 0) -> Packet:
    """Build ACK/NACK/KEYFRAME_REQUEST addressed to an object key."""
    if isinstance(ref, Packet):
        node, session, stream, frame, layer = ref.object_key
    else:
        node, session, stream, frame, layer = ref
    return Packet(type=ptype, node_id=node, session_id=session, stream_id=stream, frame_id=frame,
                  layer=layer, frag_count=max(1, frag_count), payload=payload,
                  timestamp_ms=timestamp_ms)


def fit_to_mtu(raw: bytes, mtu: int) -> bytes:
    """Make a control packet fit one ATT write. NACK lists are trimmed (the peer will
    NACK the remainder in the next round); any other oversize packet is a bug."""
    limit = mtu - C.ATT_OVERHEAD
    if len(raw) <= limit:
        return raw
    from .packet import decode_packet
    pkt = decode_packet(raw)
    if pkt.type != C.PT_NACK:
        raise ProtocolError("PACKET_EXCEEDS_MTU", f"{len(raw)} > {limit}")
    keep = max(1, (limit - C.HEADER_SIZE - C.TRAILER_SIZE) // 2)
    pkt.payload = encode_nack_list(decode_nack_list(pkt.payload)[:keep])
    return pkt.encode()


class SeqWindow:
    """Duplicate detection on per-link packet sequence numbers (u16, wraps)."""

    def __init__(self, size: int = 512):
        self.size = size
        self._seen: deque[int] = deque()
        self._set: set[int] = set()
        self.highest: int | None = None
        self.gaps = 0

    def reset(self):
        self._seen.clear()
        self._set.clear()
        self.highest = None

    def check(self, seq: int) -> bool:
        """Return True if new, False if duplicate."""
        if seq in self._set:
            return False
        if self.highest is not None:
            delta = (seq - self.highest) & 0xFFFF
            if 1 < delta < 0x8000:
                self.gaps += delta - 1
            if delta < 0x8000:
                self.highest = seq
        else:
            self.highest = seq
        self._seen.append(seq)
        self._set.add(seq)
        if len(self._seen) > self.size:
            self._set.discard(self._seen.popleft())
        return True


@dataclass
class CompletedObject:
    key: tuple
    data: bytes
    priority: int
    flags: int
    timestamp_ms: int
    frag_count: int
    first_seen: float
    completed: float


@dataclass
class _Partial:
    frag_count: int
    priority: int
    flags: int
    timestamp_ms: int
    first_seen: float
    last_update: float
    frags: dict = field(default_factory=dict)
    nbytes: int = 0
    nack_rounds: int = 0
    last_nack: float = 0.0


@dataclass
class ReassemblerConfig:
    max_partials: int = 32
    nack_timeout_s: float = 0.25
    max_nack_rounds: int = 5
    expiry_s: float = 10.0
    completed_memory: int = 512


@dataclass
class RxEvent:
    kind: str  # complete | duplicate_complete | partial | duplicate_fragment | rejected
    key: tuple | None = None
    obj: CompletedObject | None = None
    reason: str = ""


class Reassembler:
    def __init__(self, cfg: ReassemblerConfig | None = None):
        self.cfg = cfg or ReassemblerConfig()
        self.partials: OrderedDict[tuple, _Partial] = OrderedDict()
        self.completed: OrderedDict[tuple, int] = OrderedDict()  # key -> frag_count
        self.stats = {"fragments": 0, "duplicates": 0, "completed": 0, "expired": 0,
                      "rejected": 0, "evicted": 0, "nacks": 0}

    def reset(self):
        self.partials.clear()

    def add(self, pkt: Packet, now: float) -> RxEvent:
        if pkt.type != C.PT_DATA:
            raise ValueError("Reassembler only accepts DATA packets")
        key = pkt.object_key
        self.stats["fragments"] += 1
        if key in self.completed:
            self.stats["duplicates"] += 1
            return RxEvent("duplicate_complete", key)
        if pkt.frag_count > MAX_FRAGMENTS:
            self.stats["rejected"] += 1
            return RxEvent("rejected", key, reason="TOO_MANY_FRAGMENTS")
        p = self.partials.get(key)
        if p is None:
            self._make_room(now, pkt.priority)
            p = _Partial(pkt.frag_count, pkt.priority, pkt.flags, pkt.timestamp_ms, now, now)
            self.partials[key] = p
        elif p.frag_count != pkt.frag_count:
            # Inconsistent object description: refuse to mix fragments of two objects.
            del self.partials[key]
            self.stats["rejected"] += 1
            return RxEvent("rejected", key, reason="FRAG_COUNT_MISMATCH")
        if pkt.frag_index in p.frags:
            self.stats["duplicates"] += 1
            return RxEvent("duplicate_fragment", key)
        if p.nbytes + len(pkt.payload) > C.UNIT_MAX_SIZE:
            del self.partials[key]
            self.stats["rejected"] += 1
            return RxEvent("rejected", key, reason="UNIT_TOO_LARGE")
        p.frags[pkt.frag_index] = pkt.payload
        p.nbytes += len(pkt.payload)
        p.last_update = now
        if len(p.frags) < p.frag_count:
            return RxEvent("partial", key)
        del self.partials[key]
        data = b"".join(p.frags[i] for i in range(p.frag_count))
        self._remember(key, p.frag_count)
        self.stats["completed"] += 1
        return RxEvent("complete", key, CompletedObject(key, data, p.priority, p.flags,
                                                         p.timestamp_ms, p.frag_count,
                                                         p.first_seen, now))

    def _remember(self, key, frag_count):
        self.completed[key] = frag_count
        while len(self.completed) > self.cfg.completed_memory:
            self.completed.popitem(last=False)

    def _make_room(self, now, priority):
        while len(self.partials) >= self.cfg.max_partials:
            # evict lowest priority, then oldest
            victim = min(self.partials.items(), key=lambda kv: (kv[1].priority, kv[1].first_seen))[0]
            del self.partials[victim]
            self.stats["evicted"] += 1

    def forget(self, key) -> None:
        """Unit failed validation after reassembly: allow a retransmitted copy to be accepted
        instead of treating it as a duplicate (which would wrongly re-ACK it)."""
        self.completed.pop(key, None)

    def missing(self, key) -> list[int]:
        p = self.partials.get(key)
        if p is None:
            return []
        return [i for i in range(p.frag_count) if i not in p.frags]

    def tick(self, now: float) -> tuple[list[Packet], list[tuple]]:
        """Return (nack_packets, expired_keys)."""
        nacks, expired = [], []
        for key, p in list(self.partials.items()):
            gave_up = (p.nack_rounds >= self.cfg.max_nack_rounds
                       and now - p.last_nack > self.cfg.nack_timeout_s * 2)
            if now - p.first_seen > self.cfg.expiry_s or gave_up:
                del self.partials[key]
                expired.append(key)
                self.stats["expired"] += 1
                continue
            idle = now - max(p.last_update, p.last_nack)
            if idle >= self.cfg.nack_timeout_s and p.nack_rounds < self.cfg.max_nack_rounds:
                miss = [i for i in range(p.frag_count) if i not in p.frags]
                nacks.append(control_packet(C.PT_NACK, key, encode_nack_list(miss), p.frag_count))
                p.nack_rounds += 1
                p.last_nack = now
                self.stats["nacks"] += 1
        return nacks, expired


# ---------------------------------------------------------------- sender

@dataclass
class _OutObject:
    key: tuple
    kind: str  # "unit" | "single"
    packets: list
    priority: int
    created: float
    expires: float
    nbytes: int
    next_frag: int = 0
    retx: "deque[int]" = field(default_factory=deque)
    sent_complete_at: float | None = None
    retries: int = 0
    needs_ack: bool = True


@dataclass
class SenderConfig:
    max_objects: int = 16
    max_bytes: int = 512 * 1024
    ack_timeout_s: float = 1.5
    max_retries: int = 4
    default_ttl_s: float = 30.0


class ReliableSender:
    """Priority-ordered, ACK/NACK-driven sender with bounded memory."""

    def __init__(self, cfg: SenderConfig | None = None, on_drop=None, on_acked=None):
        self.cfg = cfg or SenderConfig()
        self.objects: OrderedDict[tuple, _OutObject] = OrderedDict()
        self.seq = 0
        self.on_drop = on_drop or (lambda key, reason: None)
        self.on_acked = on_acked or (lambda key: None)
        self.stats = {"sent_packets": 0, "sent_bytes": 0, "retransmitted": 0, "acked": 0,
                      "dropped_overflow": 0, "dropped_expired": 0, "dropped_retries": 0,
                      "rejected_new": 0}

    @property
    def nbytes(self) -> int:
        return sum(o.nbytes for o in self.objects.values())

    def has_capacity(self, nbytes: int) -> bool:
        return len(self.objects) < self.cfg.max_objects and self.nbytes + nbytes <= self.cfg.max_bytes

    def submit(self, packets: list[Packet], *, priority: int, now: float, ttl_s: float | None = None,
               needs_ack: bool = True) -> bool:
        """Queue an object (list of packets sharing one object key). Returns False if rejected."""
        key = packets[0].object_key
        nbytes = sum(len(p.payload) for p in packets)
        if key in self.objects:
            return True  # already queued: idempotent
        while not self.has_capacity(nbytes):
            victim = self._lowest()
            if victim is None or victim.priority > priority:
                # Everything queued is more important than the newcomer.
                self.stats["rejected_new"] += 1
                self.on_drop(key, "overflow_rejected")
                return False
            self._drop(victim.key, "overflow")
            self.stats["dropped_overflow"] += 1
        ttl = self.cfg.default_ttl_s if ttl_s is None else ttl_s
        self.objects[key] = _OutObject(key, "unit" if packets[0].type == C.PT_DATA else "single",
                                       packets, priority, now, now + ttl, nbytes,
                                       needs_ack=needs_ack)
        return True

    def _lowest(self):
        if not self.objects:
            return None
        # lowest priority, then OLDEST (same rule as the store and the firmware TxQueue)
        return min(self.objects.values(), key=lambda o: (o.priority, o.created))

    def _drop(self, key, reason):
        if self.objects.pop(key, None) is not None:
            self.on_drop(key, reason)

    def reset_link(self):
        """Peer disconnected: everything not ACKed must be resent from scratch."""
        for o in self.objects.values():
            o.next_frag = 0
            o.retx.clear()
            o.sent_complete_at = None
        self.seq = 0

    def _stamp(self, pkt: Packet, retx: bool) -> bytes:
        pkt.seq = self.seq
        self.seq = (self.seq + 1) & 0xFFFF
        if retx:
            pkt.flags |= C.FLAG_RETRANSMISSION
        else:
            pkt.flags &= ~C.FLAG_RETRANSMISSION
        raw = pkt.encode()
        self.stats["sent_packets"] += 1
        self.stats["sent_bytes"] += len(raw)
        return raw

    def next_packet(self, now: float) -> bytes | None:
        if not self.objects:
            return None
        order = sorted(self.objects.values(), key=lambda o: (-o.priority, o.created))
        for o in order:  # retransmissions first, by priority
            if o.retx:
                idx = o.retx.popleft()
                self.stats["retransmitted"] += 1
                return self._stamp(o.packets[idx], True)
        for o in order:
            if o.next_frag < len(o.packets):
                pkt = o.packets[o.next_frag]
                o.next_frag += 1
                raw = self._stamp(pkt, False)
                if o.next_frag == len(o.packets):
                    o.sent_complete_at = now
                    if not o.needs_ack:
                        self.objects.pop(o.key, None)
                return raw
        return None

    def on_control(self, pkt: Packet, now: float) -> None:
        o = self.objects.get(pkt.object_key)
        if o is None:
            return
        if pkt.type == C.PT_ACK:
            del self.objects[o.key]
            self.stats["acked"] += 1
            self.on_acked(o.key)
        elif pkt.type == C.PT_NACK:
            for idx in decode_nack_list(pkt.payload):
                if idx < len(o.packets) and idx not in o.retx:
                    o.retx.append(idx)
            o.sent_complete_at = now  # restart ACK timer

    def tick(self, now: float) -> None:
        for o in list(self.objects.values()):
            if now > o.expires:
                self._drop(o.key, "expired")
                self.stats["dropped_expired"] += 1
            elif o.sent_complete_at is not None and not o.retx and \
                    now - o.sent_complete_at > self.cfg.ack_timeout_s:
                if o.retries >= self.cfg.max_retries:
                    self._drop(o.key, "retries")
                    self.stats["dropped_retries"] += 1
                    continue
                o.retries += 1
                # Probe with the last fragment: receiver either re-ACKs (already complete)
                # or learns frag_count and NACKs what it lacks.
                o.retx.append(len(o.packets) - 1)
                o.sent_complete_at = now

    def queue_snapshot(self) -> list[dict]:
        return [{"key": list(o.key), "priority": o.priority, "bytes": o.nbytes,
                 "progress": f"{o.next_frag}/{len(o.packets)}", "retries": o.retries}
                for o in self.objects.values()]
