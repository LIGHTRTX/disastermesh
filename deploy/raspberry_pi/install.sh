#!/usr/bin/env bash
# DisasterMesh Raspberry Pi gateway installer. Run from anywhere:  ./install.sh [--sim-only] [--no-apt] [--systemd]
#   --sim-only  skip BlueZ/hardware checks (development machines, CI)
#   --no-apt    never call apt-get; only report missing system packages
#   --systemd   install and enable the dmesh-gateway systemd service (needs sudo)
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
SIM_ONLY=0; NO_APT=0; SYSTEMD=0
for a in "$@"; do case "$a" in
  --sim-only) SIM_ONLY=1;; --no-apt) NO_APT=1;; --systemd) SYSTEMD=1;;
  -h|--help) sed -n '2,6p' "$0"; exit 0;;
  *) echo "unknown option $a" >&2; exit 2;; esac; done

fail() { echo "INSTALL FAILED: $*" >&2; exit 1; }
info() { echo "[install] $*"; }

OS="$(uname -s)"; ARCH="$(uname -m)"
info "OS=$OS ARCH=$ARCH"
if [ -r /etc/os-release ]; then . /etc/os-release; info "distribution: ${PRETTY_NAME:-unknown}"; fi
if [ -r /proc/device-tree/model ]; then info "board: $(tr -d '\0' </proc/device-tree/model)"; fi
[ "$OS" = "Linux" ] || { [ $SIM_ONLY = 1 ] || fail "the gateway needs Linux + BlueZ (use --sim-only for simulation on $OS)"; }

PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null || fail "python3 not found"
"$PY" - <<'P' || fail "Python >= 3.10 required (found $($PY -V 2>&1))"
import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)
P
info "python: $($PY -V 2>&1)"

need_pkgs=()
"$PY" -c "import venv, ensurepip" 2>/dev/null || need_pkgs+=(python3-venv)
if [ $SIM_ONLY = 0 ]; then
  command -v bluetoothctl >/dev/null || need_pkgs+=(bluez)
  command -v btmgmt >/dev/null || need_pkgs+=(bluez)
fi
if [ ${#need_pkgs[@]} -gt 0 ]; then
  pk=$(printf '%s\n' "${need_pkgs[@]}" | sort -u | tr '\n' ' ')
  if [ $NO_APT = 0 ] && command -v apt-get >/dev/null; then
    info "installing system packages: $pk"
    sudo apt-get update && sudo apt-get install -y $pk || fail "apt-get install $pk failed"
  else
    fail "missing system packages: $pk  (install with: sudo apt-get install $pk)"
  fi
fi

if [ $SIM_ONLY = 0 ]; then
  ls /sys/class/bluetooth/hci* >/dev/null 2>&1 && info "bluetooth adapters: $(ls /sys/class/bluetooth | tr '\n' ' ')" \
    || echo "[install] WARNING: no Bluetooth adapter detected (hci*). Hardware mode will not work." >&2
  systemctl is-active --quiet bluetooth && info "bluetooth service active" \
    || echo "[install] WARNING: bluetooth service not active (sudo systemctl enable --now bluetooth)" >&2
  id -nG | grep -qw bluetooth || echo "[install] NOTE: add yourself to the bluetooth group for D-Bus GATT access: sudo usermod -aG bluetooth,dialout $USER" >&2
fi

if [ ! -x .venv/bin/python ]; then
  info "creating virtual environment .venv"
  "$PY" -m venv .venv || fail "venv creation failed"
fi
.venv/bin/python -m pip install --upgrade pip >/dev/null || fail "pip upgrade failed"
info "installing Python dependencies"
.venv/bin/python -m pip install -r requirements.txt || fail "pip install -r requirements.txt failed"

PYTHONPATH=src .venv/bin/python - <<'P' || fail "import check failed"
import dmesh_core, dmesh_gateway, yaml, serial, bleak, dbus_next  # noqa
from dmesh_core import constants as C
print("[install] imports OK, protocol", dmesh_core.PROTOCOL, "service", C.SERVICE_UUID)
P

mkdir -p state logs
if [ ! -f config.yaml ]; then info "no config.yaml yet: run ./configure.sh"; else info "existing config.yaml kept"; fi

if [ $SYSTEMD = 1 ]; then
  sed -e "s#@DIR@#$DIR#g" -e "s#@USER@#$USER#g" systemd/dmesh-gateway.service.in > state/dmesh-gateway.service
  sudo cp state/dmesh-gateway.service /etc/systemd/system/dmesh-gateway.service || fail "cannot install service"
  sudo systemctl daemon-reload && sudo systemctl enable dmesh-gateway || fail "systemctl enable failed"
  info "systemd service installed (start with: sudo systemctl start dmesh-gateway)"
fi
info "done"
