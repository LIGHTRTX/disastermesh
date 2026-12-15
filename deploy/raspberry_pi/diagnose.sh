#!/usr/bin/env bash
# Hardware + software diagnostics. ./diagnose.sh [--full [--hold SECONDS]]
#   default : adapters, BlueZ, scanning, advertising, GATT registration, scan-while-advertising
#   --full  : also hold real camera + laptop connections simultaneously (devices must be on)
set -uo pipefail
cd "$(dirname "$0")"
rc=0
echo "== software =="
[ -x .venv/bin/python ] || { echo "FAIL: .venv missing - run ./install.sh"; exit 1; }
.venv/bin/python -V
export PYTHONPATH="$(pwd)/src"
CFG=config.yaml; [ -f $CFG ] || { echo "WARN: config.yaml missing, using template"; CFG=config.example.yaml; }
.venv/bin/python -m dmesh_gateway check-config --config $CFG || rc=1
echo "== serial (Arduino) =="
.venv/bin/python - <<'P' || true
from serial.tools import list_ports
ps = list(list_ports.comports())
print("serial ports:", [(p.device, hex(p.vid) if p.vid else None, p.description) for p in ps] or "none")
P
echo "== BLE =="
.venv/bin/python -m dmesh_gateway diagnose --config $CFG "$@" || rc=1
exit $rc
