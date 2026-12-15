"""MVE-BLE/1 packet and unit codecs (Python reference implementation).

Wire format is specified in shared/protocol/MVE-BLE-1.md. All multi-byte fields
are little-endian. This module must stay byte-for-byte compatible with
shared/c/mve_ble.c; the cross-language test vectors enforce that.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

from . import constants as C

# magic, version, type, flags, node_id, stream_id, layer, session_id,
# frame_id, seq, frag_index, frag_count, timestamp_ms, payload_len
_HDR = struct.Struct("<BBBBBBBBHHHHIH")
assert _HDR.size == C.HEADER_SIZE

# content_type, unit_flags, ref_frame_id, width, height, param_a, param_b, reserved, body_crc32
_UNIT = struct.Struct("<BBHHHBBHI")
assert _UNIT.size == C.UNIT_HEADER_SIZE

# source, status, seq, sensor_ms, ax, ay, az, gx, gy, gz, temp_c100, reserved
_TELEM = struct.Struct("<BBHIhhhhhhhH")
assert _TELEM.size == C.TELEMETRY_RECORD_SIZE

# uptime_s, free_heap, free_psram, tx_bytes_per_s, queue_objects, sensor_pid,
# jpeg_quality, mode, frame_interval_ms, reserved
_STATUS = struct.Struct("<IIIIHHBBHI")
STATUS_RECORD_SIZE = _STATUS.size

KNOWN_TYPES = {C.PT_DATA, C.PT_ACK, C.PT_NACK, C.PT_TELEMETRY, C.PT_STATUS,
               C.PT_KEYFRAME_REQUEST, C.PT_CONTROL}
KNOWN_CONTENT = {C.CT_JPEG, C.CT_BITPLANE_BASE, C.CT_BITPLANE_REFINE, C.CT_MVE_LATENT,
                 C.CT_TEMPORAL_KEY, C.CT_TEMPORAL_DELTA, C.CT_RAW_GRAY8}


class ProtocolError(ValueError):
    """Raised for any malformed or unsupported packet. `code` is machine-readable."""

    def __init__(self, code: str, msg: str):
        super().__init__(f"{code}: {msg}")
        self.code = code


def crc16_ccitt(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection, xorout 0)."""
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def crc32(data: bytes) -> int:
    """CRC-32/ISO-HDLC (same as zlib.crc32)."""
    return zlib.crc32(data) & 0xFFFFFFFF


@dataclass
class Packet:
    type: int
    node_id: int = 0
    stream_id: int = 0
    layer: int = 0
    session_id: int = 0
    frame_id: int = 0
    seq: int = 0
    frag_index: int = 0
    frag_count: int = 1
    timestamp_ms: int = 0
    flags: int = 0
    payload: bytes = b""
    version: int = C.PROTOCOL_VERSION

    @property
    def priority(self) -> int:
        return self.flags & C.FLAG_PRIORITY_MASK

    @property
    def is_keyframe(self) -> bool:
        return bool(self.flags & C.FLAG_KEYFRAME)

    @property
    def object_key(self) -> tuple[int, int, int, int, int]:
        """Identity of the logical object (unit) this packet belongs to."""
        return (self.node_id, self.session_id, self.stream_id, self.frame_id, self.layer)

    def encode(self) -> bytes:
        if len(self.payload) > C.MAX_PAYLOAD:
            raise ProtocolError("PAYLOAD_TOO_LARGE", f"{len(self.payload)} > {C.MAX_PAYLOAD}")
        for name, val, hi in (("node_id", self.node_id, 0xFF), ("stream_id", self.stream_id, 0xFF),
                              ("layer", self.layer, 0xFF), ("session_id", self.session_id, 0xFF),
                              ("flags", self.flags, 0xFF), ("frame_id", self.frame_id, 0xFFFF),
                              ("seq", self.seq, 0xFFFF), ("frag_index", self.frag_index, 0xFFFF),
                              ("frag_count", self.frag_count, 0xFFFF),
                              ("timestamp_ms", self.timestamp_ms, 0xFFFFFFFF)):
            if not 0 <= val <= hi:
                raise ProtocolError("FIELD_RANGE", f"{name}={val}")
        hdr = _HDR.pack(C.MAGIC, self.version, self.type, self.flags, self.node_id, self.stream_id,
                        self.layer, self.session_id, self.frame_id, self.seq, self.frag_index,
                        self.frag_count, self.timestamp_ms, len(self.payload))
        body = hdr + bytes(self.payload)
        return body + struct.pack("<H", crc16_ccitt(body))


def decode_packet(buf: bytes) -> Packet:
    """Parse and fully validate one packet. Raises ProtocolError on any defect."""
    if len(buf) < C.HEADER_SIZE + C.TRAILER_SIZE:
        raise ProtocolError("TOO_SHORT", f"{len(buf)} bytes")
    (magic, ver, ptype, flags, node, stream, layer, session, frame_id, seq, fidx, fcnt, ts,
     plen) = _HDR.unpack_from(buf, 0)
    if magic != C.MAGIC:
        raise ProtocolError("BAD_MAGIC", hex(magic))
    if ver != C.PROTOCOL_VERSION:
        raise ProtocolError("BAD_VERSION", str(ver))
    if plen > C.MAX_PAYLOAD:
        raise ProtocolError("PAYLOAD_TOO_LARGE", str(plen))
    if len(buf) != C.HEADER_SIZE + plen + C.TRAILER_SIZE:
        raise ProtocolError("LENGTH_MISMATCH", f"declared {plen}, buffer {len(buf)}")
    end = C.HEADER_SIZE + plen
    (crc_rx,) = struct.unpack_from("<H", buf, end)
    if crc16_ccitt(buf[:end]) != crc_rx:
        raise ProtocolError("BAD_CRC", f"rx {crc_rx:#06x}")
    if ptype not in KNOWN_TYPES:
        raise ProtocolError("BAD_TYPE", str(ptype))
    if fcnt == 0 or fidx >= fcnt:
        raise ProtocolError("BAD_FRAGMENT", f"{fidx}/{fcnt}")
    if ptype == C.PT_NACK and (plen % 2 or plen // 2 > C.NACK_MAX_ENTRIES):
        raise ProtocolError("BAD_NACK", f"payload {plen}")
    return Packet(type=ptype, node_id=node, stream_id=stream, layer=layer, session_id=session,
                  frame_id=frame_id, seq=seq, frag_index=fidx, frag_count=fcnt, timestamp_ms=ts,
                  flags=flags, payload=bytes(buf[C.HEADER_SIZE:end]), version=ver)


def payload_size_for_mtu(mtu: int) -> int:
    """Largest packet payload that fits in one ATT notification at a negotiated MTU."""
    if mtu < C.MIN_MTU:
        raise ProtocolError("MTU_TOO_SMALL", f"MTU {mtu} < required {C.MIN_MTU}")
    return min(mtu - C.ATT_OVERHEAD - C.HEADER_SIZE - C.TRAILER_SIZE, C.MAX_PAYLOAD)


# ---------------------------------------------------------------- units

@dataclass
class Unit:
    """A reassembled logical object: unit header + body."""
    content_type: int
    body: bytes
    ref_frame_id: int = 0
    width: int = 0
    height: int = 0
    param_a: int = 0
    param_b: int = 0
    unit_flags: int = 0
    meta: dict = field(default_factory=dict)

    def encode(self) -> bytes:
        hdr = _UNIT.pack(self.content_type, self.unit_flags, self.ref_frame_id, self.width,
                         self.height, self.param_a, self.param_b, 0, crc32(self.body))
        out = hdr + self.body
        if len(out) > C.UNIT_MAX_SIZE:
            raise ProtocolError("UNIT_TOO_LARGE", str(len(out)))
        return out


def decode_unit(buf: bytes) -> Unit:
    if len(buf) < C.UNIT_HEADER_SIZE:
        raise ProtocolError("UNIT_TOO_SHORT", str(len(buf)))
    if len(buf) > C.UNIT_MAX_SIZE:
        raise ProtocolError("UNIT_TOO_LARGE", str(len(buf)))
    ct, uf, ref, w, h, pa, pb, rsv, bcrc = _UNIT.unpack_from(buf, 0)
    if ct not in KNOWN_CONTENT:
        raise ProtocolError("BAD_CONTENT_TYPE", str(ct))
    if rsv != 0:
        raise ProtocolError("UNIT_RESERVED", str(rsv))
    body = bytes(buf[C.UNIT_HEADER_SIZE:])
    if crc32(body) != bcrc:
        raise ProtocolError("UNIT_BAD_CRC", f"{bcrc:#010x}")
    return Unit(content_type=ct, body=body, ref_frame_id=ref, width=w, height=h, param_a=pa,
                param_b=pb, unit_flags=uf)


# ---------------------------------------------------------------- small records

@dataclass
class TelemetryRecord:
    source: int
    status: int
    seq: int
    sensor_ms: int
    accel_mg: tuple[int, int, int]
    gyro_cdps: tuple[int, int, int]
    temp_c100: int

    def encode(self) -> bytes:
        return _TELEM.pack(self.source, self.status, self.seq & 0xFFFF, self.sensor_ms & 0xFFFFFFFF,
                           *self.accel_mg, *self.gyro_cdps, self.temp_c100, 0)

    @classmethod
    def decode(cls, buf: bytes) -> "TelemetryRecord":
        if len(buf) != _TELEM.size:
            raise ProtocolError("BAD_TELEMETRY", f"{len(buf)} bytes")
        s, st, seq, ms, ax, ay, az, gx, gy, gz, t, _ = _TELEM.unpack(buf)
        return cls(s, st, seq, ms, (ax, ay, az), (gx, gy, gz), t)

    def to_dict(self) -> dict:
        return {"source": self.source, "status": self.status, "seq": self.seq,
                "sensor_ms": self.sensor_ms,
                "accel_g": [v / 1000.0 for v in self.accel_mg],
                "gyro_dps": [v / 100.0 for v in self.gyro_cdps],
                "temp_c": self.temp_c100 / 100.0,
                "note": "IMU motion/orientation data only; not a position fix"}


@dataclass
class StatusRecord:
    uptime_s: int = 0
    free_heap: int = 0
    free_psram: int = 0
    tx_bytes_per_s: int = 0
    queue_objects: int = 0
    sensor_pid: int = 0
    jpeg_quality: int = 0
    mode: int = 0
    frame_interval_ms: int = 0

    def encode(self) -> bytes:
        return _STATUS.pack(self.uptime_s, self.free_heap, self.free_psram, self.tx_bytes_per_s,
                            self.queue_objects, self.sensor_pid, self.jpeg_quality, self.mode,
                            self.frame_interval_ms, 0)

    @classmethod
    def decode(cls, buf: bytes) -> "StatusRecord":
        if len(buf) != _STATUS.size:
            raise ProtocolError("BAD_STATUS", f"{len(buf)} bytes")
        v = _STATUS.unpack(buf)
        return cls(*v[:9])


def encode_control(op: int, value: int) -> bytes:
    return struct.pack("<BH", op, value)


def decode_control(payload: bytes) -> tuple[int, int]:
    if len(payload) != 3:
        raise ProtocolError("BAD_CONTROL", f"{len(payload)} bytes")
    return struct.unpack("<BH", payload)


def encode_nack_list(missing: list[int]) -> bytes:
    missing = sorted(set(missing))[: C.NACK_MAX_ENTRIES]
    return struct.pack(f"<{len(missing)}H", *missing)


def decode_nack_list(payload: bytes) -> list[int]:
    return list(struct.unpack(f"<{len(payload) // 2}H", payload))


MAX_INFLATE = 16 * 1024 * 1024


def safe_inflate(data: bytes, limit: int = MAX_INFLATE) -> bytes:
    """zlib-decompress with an output cap (defends against decompression bombs)."""
    d = zlib.decompressobj()
    try:
        out = d.decompress(data, limit)
    except zlib.error as e:
        raise ProtocolError("DEFLATE_ERROR", str(e)) from e
    if d.unconsumed_tail:
        raise ProtocolError("DEFLATE_LIMIT", f"output exceeds {limit} bytes")
    if not d.eof:
        raise ProtocolError("DEFLATE_TRUNCATED", "incomplete deflate stream")
    return out
