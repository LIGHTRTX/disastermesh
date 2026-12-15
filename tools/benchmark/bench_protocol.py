#!/usr/bin/env python3
"""SOFTWARE benchmark of the Python protocol path (encode/decode/reassemble), CPU only."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shared" / "python"))
from dmesh_core.link import Reassembler, fragment_unit  # noqa: E402
from dmesh_core.packet import decode_packet  # noqa: E402


def main():
    data = bytes(range(256)) * 40  # ~10 KB, typical QVGA JPEG size
    n = 200
    t = time.perf_counter()
    for i in range(n):
        raws = [p.encode() for p in fragment_unit(data, payload_size=220, node_id=1, session_id=1, stream_id=0,
                                                  frame_id=i, layer=0, priority=2)]
    t_enc = time.perf_counter() - t
    t = time.perf_counter()
    for _ in range(n):
        r = Reassembler()
        for raw in raws:
            r.add(decode_packet(raw), 0.0)
    t_dec = time.perf_counter() - t
    res = {"classification": "SOFTWARE BENCHMARK", "unit_bytes": len(data), "packets_per_unit": len(raws),
           "encode_units_per_s": round(n / t_enc, 1), "decode_reassemble_units_per_s": round(n / t_dec, 1),
           "decode_bytes_per_s": round(n * len(data) / t_dec)}
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
