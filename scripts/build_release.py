#!/usr/bin/env python3
"""Release build: full validation, then device packages + firmware binaries into dist/.
Refuses to build if any validation stage fails."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    if subprocess.run([sys.executable, str(ROOT / "scripts/run_all_tests.py")]).returncode:
        print("validation failed: no release built", file=sys.stderr)
        return 1
    if subprocess.run([sys.executable, str(ROOT / "scripts/package_devices.py")]).returncode:
        return 1
    fw = ROOT / "dist" / "firmware"
    fw.mkdir(parents=True, exist_ok=True)
    for src, name in ((ROOT / "deploy/esp32_cam/.pio/build/esp32cam_aithinker/firmware.bin", "esp32cam_aithinker.bin"),
                      (ROOT / "deploy/arduino_uno/.pio/build/uno/firmware.hex", "arduino_uno.hex")):
        if src.exists():
            shutil.copy2(src, fw / name)
            print(f"dist/firmware/{name}")
        else:
            print(f"note: {src.relative_to(ROOT)} not built (PlatformIO missing?)")
    print("Release artefacts in dist/. Hardware validation (RELEASE_CHECKLIST.md) is still required.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
