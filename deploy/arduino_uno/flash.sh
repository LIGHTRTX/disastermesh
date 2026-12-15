#!/usr/bin/env bash
# Build and upload to the Uno.  ./flash.sh [PORT]   (e.g. /dev/ttyACM0 or COM5)
set -euo pipefail
cd "$(dirname "$0")"
. ./_pio.sh
ARGS=(run -e uno -t upload); [ -n "${1:-}" ] && ARGS+=(--upload-port "$1")
"$PIO" "${ARGS[@]}"
echo "[flash] done. Check output: ./monitor.sh   (expect \$DMB then \$DMC then \$DMT lines)"
