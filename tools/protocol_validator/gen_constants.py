#!/usr/bin/env python3
"""Generate MVE-BLE/1 constants for C and Python from shared/protocol/mve_ble_v1.json.

The JSON file is the single source of truth. Generated files:
  shared/c/mve_ble_constants.h
  shared/python/dmesh_core/constants.py

Usage:
  python tools/protocol_validator/gen_constants.py          # write files
  python tools/protocol_validator/gen_constants.py --check  # exit 1 if files are stale
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "shared" / "protocol" / "mve_ble_v1.json"
C_OUT = ROOT / "shared" / "c" / "mve_ble_constants.h"
PY_OUT = ROOT / "shared" / "python" / "dmesh_core" / "constants.py"

BANNER = "AUTO-GENERATED from shared/protocol/mve_ble_v1.json by tools/protocol_validator/gen_constants.py. DO NOT EDIT."


def _flat(spec: dict) -> list[tuple[str, object]]:
    """Flatten the spec into (NAME, value) pairs shared by both languages."""
    out: list[tuple[str, object]] = [
        ("PROTOCOL_VERSION", spec["protocol_version"]),
        ("MAGIC", spec["magic"]),
    ]
    b = spec["ble"]
    out += [
        ("SERVICE_UUID", b["service_uuid"]),
        ("DATA_CHAR_UUID", b["data_char_uuid"]),
        ("CONTROL_CHAR_UUID", b["control_char_uuid"]),
        ("STATUS_CHAR_UUID", b["status_char_uuid"]),
        ("CAMERA_NAME_PREFIX", b["camera_name_prefix"]),
        ("GATEWAY_NAME_PREFIX", b["gateway_name_prefix"]),
        ("PREFERRED_MTU", b["preferred_mtu"]),
        ("MIN_MTU", b["min_mtu"]),
        ("ATT_OVERHEAD", b["att_overhead"]),
    ]
    p = spec["packet"]
    out += [
        ("HEADER_SIZE", p["header_size"]),
        ("TRAILER_SIZE", p["trailer_size"]),
        ("MAX_PAYLOAD", p["max_payload"]),
    ]
    out += [(f"FLAG_{k.upper()}", v) for k, v in p["flags"].items()]
    out += [(f"PT_{k}", v) for k, v in spec["packet_types"].items()]
    out += [(f"PRIO_{k}", v) for k, v in spec["priority"].items()]
    u = spec["unit"]
    out += [("UNIT_HEADER_SIZE", u["header_size"]), ("UNIT_MAX_SIZE", u["max_size"])]
    out += [(f"UNIT_FLAG_{k.upper()}", v) for k, v in u["flags"].items()]
    out += [(f"CT_{k}", v) for k, v in spec["content_types"].items()]
    out += [(f"LAYER_{k}", v) for k, v in spec["layers"].items()]
    t = spec["telemetry"]
    out += [("TELEMETRY_RECORD_SIZE", t["record_size"])]
    out += [(f"TSRC_{k}", v) for k, v in t["sources"].items()]
    out += [(f"TSTAT_{k}", v) for k, v in t["status_bits"].items()]
    out += [(f"CTRL_{k}", v) for k, v in spec["control_ops"].items()]
    out += [(f"CAM_MODE_{k}", v) for k, v in spec["camera_modes"].items()]
    out += [("NACK_MAX_ENTRIES", spec["nack_max_entries"])]
    return out


def validate(spec: dict) -> list[str]:
    errs = []
    p = spec["packet"]
    if p["header_size"] != 22 or p["trailer_size"] != 2:
        errs.append("header/trailer size changed: update codecs in C and Python")
    if spec["ble"]["preferred_mtu"] - spec["ble"]["att_overhead"] - 24 > p["max_payload"]:
        errs.append("max_payload smaller than preferred MTU payload")
    if 512 - spec["ble"]["att_overhead"] - 24 < p["max_payload"]:
        errs.append("max_payload exceeds largest possible BLE ATT value (512-byte MTU)")
    for group in ("packet_types", "content_types"):
        vals = list(spec[group].values())
        if len(vals) != len(set(vals)):
            errs.append(f"duplicate values in {group}")
    if spec["nack_max_entries"] * 2 > p["max_payload"]:
        errs.append("NACK list cannot fit in max payload")
    return errs


def render_c(pairs) -> str:
    lines = [f"/* {BANNER} */", "#ifndef MVE_BLE_CONSTANTS_H", "#define MVE_BLE_CONSTANTS_H", ""]
    for name, val in pairs:
        if isinstance(val, str):
            lines.append(f'#define MVE_{name} "{val}"')
        else:
            lines.append(f"#define MVE_{name} {val}")
    lines += ["", "#endif /* MVE_BLE_CONSTANTS_H */", ""]
    return "\n".join(lines)


def render_py(pairs) -> str:
    lines = [f'"""{BANNER}"""', ""]
    for name, val in pairs:
        lines.append(f"{name} = {val!r}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify generated files are current")
    args = ap.parse_args()
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    errs = validate(spec)
    if errs:
        for e in errs:
            print("SPEC ERROR:", e, file=sys.stderr)
        return 2
    pairs = _flat(spec)
    targets = {C_OUT: render_c(pairs), PY_OUT: render_py(pairs)}
    stale = []
    for path, text in targets.items():
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current != text:
            if args.check:
                stale.append(path)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8", newline="\n")
                print("wrote", path.relative_to(ROOT))
    if stale:
        for s in stale:
            print("STALE:", s.relative_to(ROOT), file=sys.stderr)
        return 1
    if args.check:
        print("generated constants are up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
