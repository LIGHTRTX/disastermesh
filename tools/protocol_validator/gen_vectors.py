#!/usr/bin/env python3
"""Generate MVE-BLE/1 cross-language test vectors from the Python reference codec.

Writes:
  shared/test_vectors/mve_ble_v1_vectors.json  (canonical, human-readable)
  shared/test_vectors/mve_ble_v1_vectors.txt   (same vectors, line format for the C harness)

The C harness (tests/cross_language/c_harness.c) encodes every vector with the C
implementation and must reproduce the expected bytes exactly; it also decodes the
invalid vectors and must reject them with the same error code.
`--check` verifies the committed vectors still match the Python implementation.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared" / "python"))

import numpy as np  # noqa: E402

from dmesh_core import constants as C  # noqa: E402
from dmesh_core import telemetry  # noqa: E402
from dmesh_core.bitplane import pack_bits  # noqa: E402
from dmesh_core.packet import (Packet, ProtocolError, TelemetryRecord, Unit, crc16_ccitt,  # noqa: E402
                               crc32, decode_packet, encode_nack_list)

OUT_JSON = ROOT / "shared" / "test_vectors" / "mve_ble_v1_vectors.json"
OUT_TXT = ROOT / "shared" / "test_vectors" / "mve_ble_v1_vectors.txt"
FIELDS = ["version", "type", "flags", "node_id", "stream_id", "layer", "session_id", "frame_id",
          "seq", "frag_index", "frag_count", "timestamp_ms"]


def build() -> dict:
    v: dict = {"protocol": "MVE-BLE/1", "generator": "tools/protocol_validator/gen_vectors.py"}
    crc_inputs = [b"", b"123456789", bytes(range(256)), b"\xff" * 33]
    v["crc"] = [{"data": d.hex(), "crc16": crc16_ccitt(d), "crc32": crc32(d)} for d in crc_inputs]

    rec = TelemetryRecord(C.TSRC_MPU6050_ARDUINO, 0, 513, 123456, (12, -998, 1003), (-150, 25, 7), 2731)
    pk = [
        dict(type=C.PT_DATA, flags=C.PRIO_HIGH | C.FLAG_KEYFRAME, node_id=0x10, stream_id=0, layer=0,
             session_id=0x5A, frame_id=1, seq=0, frag_index=0, frag_count=3, timestamp_ms=1000,
             payload=bytes(range(32))),
        dict(type=C.PT_DATA, flags=C.PRIO_LOW | C.FLAG_RETRANSMISSION, node_id=0x10, stream_id=1,
             layer=1, session_id=0xFF, frame_id=0xFFFF, seq=0xFFFF, frag_index=0xFFFE,
             frag_count=0xFFFF, timestamp_ms=0xFFFFFFFF, payload=b"\x00" * C.MAX_PAYLOAD),
        dict(type=C.PT_ACK, flags=0, node_id=0x10, stream_id=0, layer=0, session_id=7, frame_id=42,
             seq=9, frag_index=0, frag_count=12, timestamp_ms=0, payload=b""),
        dict(type=C.PT_NACK, flags=0, node_id=0x10, stream_id=0, layer=0, session_id=7, frame_id=42,
             seq=10, frag_index=0, frag_count=12, timestamp_ms=0, payload=encode_nack_list([1, 5, 11])),
        dict(type=C.PT_TELEMETRY, flags=C.PRIO_NORMAL, node_id=0x30, stream_id=0xFE, layer=0,
             session_id=1, frame_id=513, seq=77, frag_index=0, frag_count=1, timestamp_ms=99,
             payload=rec.encode()),
        dict(type=C.PT_KEYFRAME_REQUEST, flags=0, node_id=0x10, stream_id=0, layer=0, session_id=3,
             frame_id=300, seq=1, frag_index=0, frag_count=1, timestamp_ms=5, payload=b""),
        dict(type=C.PT_CONTROL, flags=0, node_id=0x10, stream_id=0, layer=0, session_id=3,
             frame_id=0, seq=2, frag_index=0, frag_count=1, timestamp_ms=5,
             payload=struct.pack("<BH", C.CTRL_SET_JPEG_QUALITY, 20)),
    ]
    v["packets"] = []
    for d in pk:
        p = Packet(**d)
        v["packets"].append({**{k: getattr(p, k) for k in FIELDS}, "payload": p.payload.hex(),
                             "encoded": p.encode().hex()})

    good = bytearray(Packet(type=C.PT_DATA, frag_count=2, payload=b"abc").encode())

    def recrc(b: bytearray) -> bytes:
        b = bytearray(b)
        b[-2:] = struct.pack("<H", crc16_ccitt(bytes(b[:-2])))
        return bytes(b)

    bad = {
        "TOO_SHORT": bytes(good[:10]),
        "BAD_MAGIC": recrc(bytearray([0x00]) + good[1:]),
        "BAD_VERSION": recrc(good[:1] + bytearray([2]) + good[2:]),
        "LENGTH_MISMATCH": bytes(good) + b"\x00",
        "BAD_CRC": bytes(good[:-1]) + bytes([good[-1] ^ 0x55]),
        "BAD_TYPE": recrc(good[:2] + bytearray([0x7F]) + good[3:]),
        "BAD_FRAGMENT": recrc(good[:12] + bytearray(struct.pack("<HH", 2, 2)) + good[16:]),
        "PAYLOAD_TOO_LARGE": bytes(good[:20]) + struct.pack("<H", C.MAX_PAYLOAD + 1) + bytes(good[22:]),
        "BAD_NACK": Packet(type=C.PT_NACK, payload=b"\x01\x00\x02").encode(),  # odd length
    }
    v["invalid"] = []
    for code, raw in bad.items():
        try:
            decode_packet(raw)
            raise SystemExit(f"vector {code} unexpectedly decoded")
        except ProtocolError as e:
            if e.code != code:
                raise SystemExit(f"vector {code}: python raised {e.code}") from e
        v["invalid"].append({"code": code, "data": raw.hex()})

    rng = np.random.default_rng(1234)
    samples = rng.integers(0, 256, size=37, dtype=np.uint8)
    v["bitplane"] = []
    for nbits in (1, 3, 4, 6, 7, 8):
        v["bitplane"].append({"mode": "msb", "nbits": nbits, "samples": samples.tobytes().hex(),
                              "expected": pack_bits(samples >> (8 - nbits), nbits).hex()})
        v["bitplane"].append({"mode": "lsb", "nbits": nbits, "samples": samples.tobytes().hex(),
                              "expected": pack_bits(samples & ((1 << nbits) - 1), nbits).hex()})

    u = Unit(C.CT_JPEG, b"\xff\xd8hello\xff\xd9", ref_frame_id=1234, width=320, height=240, param_a=12)
    v["units"] = [{"content_type": u.content_type, "unit_flags": 0, "ref_frame_id": 1234,
                   "width": 320, "height": 240, "param_a": 12, "param_b": 0,
                   "body_crc32": crc32(u.body), "expected_header": u.encode()[:16].hex()}]

    v["telemetry_lines"] = [
        {"kind": "DMT", "fields": [513, 123456, 12, -998, 1003, -150, 25, 7, 2731, 0]},
        {"kind": "DMT", "fields": [65535, 4294967295, -32768, 32767, 0, -1, 1, 0, -32768, 255]},
        {"kind": "DMB", "fields": [100, 104, 0]},
        {"kind": "DMC", "fields": [500, -120, 35, 16200, 12, -40, 3]},
        {"kind": "DME", "fields": [2]},
    ]
    for t in v["telemetry_lines"]:
        t["line"] = telemetry.format_line(t["kind"], t["fields"]).rstrip("\n")
    return v


def to_txt(v: dict) -> str:
    out = ["# MVE-BLE/1 vectors for the C harness. Generated; do not edit."]
    for c in v["crc"]:
        out.append(f"CRC {c['data'] or '-'} {c['crc16']} {c['crc32']}")
    for p in v["packets"]:
        out.append("PKT " + " ".join(str(p[k]) for k in FIELDS) + f" {p['payload'] or '-'} {p['encoded']}")
    for b in v["invalid"]:
        out.append(f"BAD {b['data']} {b['code']}")
    for b in v["bitplane"]:
        out.append(f"BP{'M' if b['mode'] == 'msb' else 'L'} {b['nbits']} {b['samples']} {b['expected']}")
    for u in v["units"]:
        out.append(f"UNIT {u['content_type']} {u['unit_flags']} {u['ref_frame_id']} {u['width']} "
                   f"{u['height']} {u['param_a']} {u['param_b']} {u['body_crc32']} {u['expected_header']}")
    for t in v["telemetry_lines"]:
        out.append(f"TL{t['kind'][2]} " + " ".join(str(f) for f in t["fields"]) + f" {t['line']}")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    v = build()
    js = json.dumps(v, indent=1) + "\n"
    txt = to_txt(v)
    if a.check:
        ok = OUT_JSON.exists() and OUT_JSON.read_text() == js and OUT_TXT.read_text() == txt
        print("vectors up to date" if ok else "VECTORS STALE: run gen_vectors.py", file=sys.stderr if not ok else sys.stdout)
        return 0 if ok else 1
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(js, newline="\n")
    OUT_TXT.write_text(txt, newline="\n")
    print(f"wrote {len(v['packets'])} packet, {len(v['invalid'])} invalid, {len(v['bitplane'])} bitplane, "
          f"{len(v['telemetry_lines'])} telemetry vectors")
    return 0


if __name__ == "__main__":
    sys.exit(main())
