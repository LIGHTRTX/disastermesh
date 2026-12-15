#!/usr/bin/env bash
# Install PlatformIO (local .venv) + AVR platform for the Arduino Uno node. Run from anywhere.
set -euo pipefail
cd "$(dirname "$0")"
fail() { echo "INSTALL FAILED: $*" >&2; exit 1; }
echo "[install] OS: $(uname -s) $(uname -m)"
PY="${PYTHON:-python3}"; command -v "$PY" >/dev/null || PY=python
command -v "$PY" >/dev/null || fail "python3 not found"
[ -d .venv ] || "$PY" -m venv .venv || fail "venv creation failed"
if [ -x .venv/bin/python ]; then VPY=.venv/bin/python; else VPY=.venv/Scripts/python.exe; fi
"$VPY" -m pip install -q --upgrade pip "platformio>=6.1,<7" || fail "pip install platformio failed"
PIO="$("$VPY" -c 'import sys,os; print(os.path.join(os.path.dirname(sys.executable), "pio"))')"
"$PIO" pkg install -e uno || fail "AVR platform download failed (needs internet once)"
case "$(uname -s)" in Linux) groups | grep -qw dialout || echo "[install] NOTE: sudo usermod -aG dialout $USER (serial access)";; esac
echo "[install] done. Next: ./build.sh && ./flash.sh"
