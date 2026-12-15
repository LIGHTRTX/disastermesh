#!/usr/bin/env python3
"""PHYSICAL TEST: validate the real Arduino's serial output with the exact parser the Pi uses.

    python tools/hardware_diagnostics/serial_telemetry_check.py /dev/ttyACM0 --seconds 20
Writes research/results/physical_arduino_serial_<timestamp>.json. Requires pyserial + hardware.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared" / "python"))
from dmesh_core.telemetry import LineAssembler  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--baud", type=int, default=115200)
    a = ap.parse_args()
    import serial
    asm, kinds, boot, samples = LineAssembler(), {}, None, []
    with serial.Serial(a.port, a.baud, timeout=0.5) as s:
        s.dtr = False
        time.sleep(0.1)
        s.dtr = True  # Uno resets on DTR: capture the boot line
        t0 = time.time()
        while time.time() - t0 < a.seconds:
            for kind, val, _text in asm.feed(s.read(256)):
                k = val.kind if kind == "ok" else kind
                kinds[k] = kinds.get(k, 0) + 1
                if kind == "ok" and val.kind == "DMB":
                    boot = val.fields
                if kind == "ok" and val.kind == "DMT":
                    samples.append(val.record.to_dict())
    rate = len(samples) / a.seconds
    res = {"classification": "PHYSICAL HARDWARE TEST", "port": a.port, "seconds": a.seconds, "counts": kinds,
           "boot": {"fw": boot[0], "who_am_i": hex(boot[1]), "status": boot[2]} if boot else None,
           "sample_rate_hz": round(rate, 2), "parser_stats": asm.stats, "last_sample": samples[-1] if samples else None,
           "passed": bool(samples) and asm.stats["errors"] == 0}
    out = ROOT / "research" / "results" / f"physical_arduino_serial_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
