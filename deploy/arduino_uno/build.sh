#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
. ./_pio.sh
"$PIO" run -e uno
