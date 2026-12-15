#!/usr/bin/env python3
"""Decode/validate MVE-BLE/1 packets from a capture: one hex packet per line (e.g. from a BLE sniffer
export or the gateway debug log). Prints one JSON object per packet and a summary.

    python tools/protocol_validator/decode_packets.py capture.txt
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shared" / "python"))
from dmesh_core.packet import ProtocolError, decode_packet  # noqa: E402

TYPES = {1: "DATA", 2: "ACK", 3: "NACK", 4: "TELEMETRY", 5: "STATUS", 6: "KEYFRAME_REQUEST", 7: "CONTROL"}


def main(path):
    ok = bad = 0
    errors = {}
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        line = line.strip().replace(" ", "").replace(":", "")
        if not line or line.startswith("#"):
            continue
        try:
            p = decode_packet(bytes.fromhex(line))
            ok += 1
            print(json.dumps({"line": n, "type": TYPES[p.type], "node": p.node_id, "session": p.session_id,
                              "stream": p.stream_id, "frame": p.frame_id, "layer": p.layer, "seq": p.seq,
                              "frag": f"{p.frag_index}/{p.frag_count}", "priority": p.priority,
                              "payload_len": len(p.payload)}))
        except (ProtocolError, ValueError) as e:
            bad += 1
            code = getattr(e, "code", "NOT_HEX")
            errors[code] = errors.get(code, 0) + 1
            print(json.dumps({"line": n, "error": code}))
    print(json.dumps({"valid": ok, "invalid": bad, "errors": errors}), file=sys.stderr)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
