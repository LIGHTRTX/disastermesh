#!/usr/bin/env bash
# Generate the config header from config.json and compile the firmware.
set -euo pipefail
cd "$(dirname "$0")"
. ./_pio.sh
ENV="$("$VPY" tools/gen_config.py)" || exit 2
echo "[build] environment: $ENV"
"$PIO" run -e "$ENV"
echo "[build] firmware: .pio/build/$ENV/firmware.bin"
