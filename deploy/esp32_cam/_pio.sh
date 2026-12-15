# sourced by build/flash/monitor: locate pio from the local venv (or PATH)
if [ -x .venv/bin/pio ]; then PIO=.venv/bin/pio
elif [ -x .venv/Scripts/pio.exe ]; then PIO=.venv/Scripts/pio.exe
elif command -v pio >/dev/null; then PIO=pio
else echo "PlatformIO not found: run ./install.sh" >&2; exit 1; fi
if [ -x .venv/bin/python ]; then VPY=.venv/bin/python; elif [ -x .venv/Scripts/python.exe ]; then VPY=.venv/Scripts/python.exe; else VPY=python3; fi
