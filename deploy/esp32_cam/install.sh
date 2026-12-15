#!/usr/bin/env bash
# Install the ESP32-CAM toolchain (PlatformIO in a local .venv) and fetch platform + libraries.
#   ./install.sh            Works from any directory; Linux/macOS/WSL/Git-Bash.
set -euo pipefail
cd "$(dirname "$0")"
fail() { echo "INSTALL FAILED: $*" >&2; exit 1; }
echo "[install] OS: $(uname -s) $(uname -m)"
PY="${PYTHON:-python3}"; command -v "$PY" >/dev/null || PY=python
command -v "$PY" >/dev/null || fail "python3 not found"
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || fail "Python >= 3.8 required"
if [ ! -d .venv ]; then "$PY" -m venv .venv || fail "venv creation failed (install python3-venv)"; fi
if [ -x .venv/bin/python ]; then VPY=.venv/bin/python; else VPY=.venv/Scripts/python.exe; fi
"$VPY" -m pip install -q --upgrade pip || fail "pip upgrade failed"
"$VPY" -m pip install -q "platformio>=6.1,<7" || fail "pip install platformio failed"
PIO="$("$VPY" -c 'import sys,os; print(os.path.join(os.path.dirname(sys.executable), "pio"))')"
"$PIO" --version || fail "pio not runnable"
"$PIO" pkg install -e esp32cam_aithinker || fail "platform/library download failed (needs internet once)"
[ -f config.json ] && echo "[install] keeping existing config.json" || { cp config.example.json config.json; echo "[install] created config.json - review board_profile/node_id"; }
case "$(uname -s)" in Linux) groups | grep -qw dialout || echo "[install] NOTE: add yourself to 'dialout' for serial access: sudo usermod -aG dialout $USER";; esac
echo "[install] done. Next: ./build.sh"
