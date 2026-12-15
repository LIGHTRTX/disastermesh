#!/usr/bin/env bash
# Flash the ESP32-CAM.  ./flash.sh [PORT]
# AI-Thinker boards have no USB: use the ESP32-CAM-MB adapter or a 3.3 V USB-UART; GPIO0 must be
# held LOW during reset to enter the bootloader (the MB adapter does this automatically).
set -euo pipefail
cd "$(dirname "$0")"
. ./_pio.sh
ENV="$("$VPY" tools/gen_config.py)" || exit 2
PORT="${1:-$("$VPY" -c 'import json,os; p="config.json" if os.path.exists("config.json") else "config.example.json"; print(json.load(open(p)).get("upload_port",""))')}"
ARGS=(run -e "$ENV" -t upload)
[ -n "$PORT" ] && ARGS+=(--upload-port "$PORT")
"$PIO" "${ARGS[@]}"
echo "[flash] done. Watch boot output with ./monitor.sh"
