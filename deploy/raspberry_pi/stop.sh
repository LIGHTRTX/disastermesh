#!/usr/bin/env bash
# Stop the gateway started by run.sh --daemon (or the systemd service if active).
set -euo pipefail
cd "$(dirname "$0")"
if command -v systemctl >/dev/null && systemctl is-active --quiet dmesh-gateway 2>/dev/null; then
  sudo systemctl stop dmesh-gateway && echo "systemd service stopped"; exit 0
fi
if [ ! -f state/gateway.pid ]; then echo "gateway not running (no state/gateway.pid)"; exit 0; fi
PID=$(cat state/gateway.pid)
if kill -0 "$PID" 2>/dev/null; then
  kill -TERM "$PID"
  for _ in $(seq 1 50); do kill -0 "$PID" 2>/dev/null || break; sleep 0.1; done
  if kill -0 "$PID" 2>/dev/null; then echo "gateway did not stop within 5 s; sending SIGKILL" >&2; kill -KILL "$PID"; fi
  echo "gateway stopped (pid $PID)"
else
  echo "stale pid file removed"
fi
rm -f state/gateway.pid
