#!/usr/bin/env bash
# Start the gateway.
#   ./run.sh                       hardware mode (BLE + serial), foreground
#   ./run.sh --daemon              hardware mode in background (pid in state/gateway.pid)
#   ./run.sh --sim [--duration N]  SIMULATED camera + laptop (no radio), foreground
set -euo pipefail
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "run ./install.sh first" >&2; exit 1; }
export PYTHONPATH="$(pwd)/src"
MODE=run; DAEMON=0; EXTRA=()
while [ $# -gt 0 ]; do case "$1" in
  --sim) MODE=sim;; --daemon) DAEMON=1;;
  --duration|--fps) EXTRA+=("$1" "$2"); shift;;
  *) echo "unknown option $1" >&2; exit 2;; esac; shift; done
CFG=config.yaml
if [ ! -f "$CFG" ]; then
  [ $MODE = sim ] && CFG=config.example.yaml || { echo "config.yaml missing: run ./configure.sh" >&2; exit 1; }
fi
mkdir -p state logs
if [ -f state/gateway.pid ] && kill -0 "$(cat state/gateway.pid)" 2>/dev/null; then
  echo "gateway already running (pid $(cat state/gateway.pid)); ./stop.sh first" >&2; exit 1
fi
if [ $DAEMON = 1 ]; then
  nohup .venv/bin/python -m dmesh_gateway "$MODE" --config "$CFG" "${EXTRA[@]}" >>logs/stdout.log 2>&1 &
  echo $! > state/gateway.pid
  echo "gateway started (pid $!) - logs/gateway.log, health: state/health.json"
else
  echo $$ > state/gateway.pid
  trap 'rm -f state/gateway.pid' EXIT
  .venv/bin/python -m dmesh_gateway "$MODE" --config "$CFG" "${EXTRA[@]}"
fi
