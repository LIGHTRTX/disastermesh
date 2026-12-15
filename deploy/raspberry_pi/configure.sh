#!/usr/bin/env bash
# Create config.yaml from the template (never overwrites an existing one) and validate it.
#   ./configure.sh [--force-new]   --force-new backs up the existing config to config.yaml.bak.<time>
set -euo pipefail
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "run ./install.sh first" >&2; exit 1; }
if [ "${1:-}" = "--force-new" ] && [ -f config.yaml ]; then
  cp config.yaml "config.yaml.bak.$(date +%Y%m%d%H%M%S)"; rm config.yaml
fi
if [ -f config.yaml ]; then
  echo "[configure] keeping existing config.yaml"
else
  cp config.example.yaml config.yaml
  chmod 600 config.yaml
  echo "[configure] created config.yaml from config.example.yaml - review adapters and node ids"
fi
PYTHONPATH=src .venv/bin/python -m dmesh_gateway check-config --config config.yaml
# Apply the gateway BLE name as adapter alias (optional; ignored if bluetoothctl is missing)
NAME=$(PYTHONPATH=src .venv/bin/python -c "import dmesh_gateway.config as c; print(c.load('config.yaml')['ble']['gateway_name'])")
if command -v bluetoothctl >/dev/null; then
  bluetoothctl system-alias "$NAME" >/dev/null 2>&1 && echo "[configure] adapter alias set to $NAME" \
    || echo "[configure] could not set adapter alias (not fatal)" >&2
fi
