#!/usr/bin/env python3
"""Report the development/deployment toolchain present on this machine (nothing is installed)."""
import json
import platform
import shutil
import subprocess
import sys


def ver(cmd):
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        return (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else "present"
    except Exception as e:
        return f"error: {e}"


def main():
    r = {"python": sys.version.split()[0], "platform": platform.platform(), "machine": platform.machine(),
         "cc": ver(["cc", "--version"]), "g++": ver(["g++", "--version"]), "pio": ver(["pio", "--version"]),
         "git": ver(["git", "--version"]), "bluetoothctl": ver(["bluetoothctl", "--version"]),
         "btmgmt": "present" if shutil.which("btmgmt") else None, "nvidia-smi": ver(["nvidia-smi", "-L"]),
         "ollama": ver(["ollama", "--version"]), "pwsh/powershell": ver(["pwsh", "-v"]) or
         ("present" if shutil.which("powershell.exe") or shutil.which("powershell") else None)}
    mods = {}
    for m in ("numpy", "PIL", "scipy", "yaml", "serial", "bleak", "dbus_next", "fastapi", "uvicorn", "cv2",
              "pytest", "torch"):
        try:
            mods[m] = getattr(__import__(m), "__version__", "present")
        except Exception:
            mods[m] = None
    r["python_modules"] = mods
    print(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
