if [ -x .venv/bin/pio ]; then PIO=.venv/bin/pio
elif [ -x .venv/Scripts/pio.exe ]; then PIO=.venv/Scripts/pio.exe
elif command -v pio >/dev/null; then PIO=pio
else echo "PlatformIO not found: run ./install.sh" >&2; exit 1; fi
