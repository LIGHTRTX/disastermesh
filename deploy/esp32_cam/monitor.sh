#!/usr/bin/env bash
# Serial monitor (115200). Shows camera sensor PID, PSRAM, BLE MTU, queue and throughput lines.
#   ./monitor.sh [PORT]     type 'status', 'quality N', 'interval MS' or 'reboot'
set -euo pipefail
cd "$(dirname "$0")"
. ./_pio.sh
ARGS=(device monitor -b 115200)
[ -n "${1:-}" ] && ARGS+=(-p "$1")
exec "$PIO" "${ARGS[@]}"
