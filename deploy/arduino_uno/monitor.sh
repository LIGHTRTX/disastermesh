#!/usr/bin/env bash
# Show raw DMT/1 lines.  ./monitor.sh [PORT]   Close it before starting the Pi gateway (port is exclusive).
set -euo pipefail
cd "$(dirname "$0")"
. ./_pio.sh
ARGS=(device monitor -b 115200); [ -n "${1:-}" ] && ARGS+=(-p "$1")
exec "$PIO" "${ARGS[@]}"
