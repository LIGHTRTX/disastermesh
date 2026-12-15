#!/usr/bin/env python3
"""Check the device installation contract: every deploy/<device> folder has README, installer, config
template, dependency spec, start/stop/diagnose (where applicable), tests; scripts parse."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = {
    "esp32_cam": ["README.md", "install.sh", "build.sh", "flash.sh", "monitor.sh", "config.example.json",
                  "platformio.ini", "firmware/src/main.cpp", "firmware/lib/mve_ble/mve_ble.c", "tests"],
    "raspberry_pi": ["README.md", "install.sh", "configure.sh", "run.sh", "stop.sh", "diagnose.sh",
                     "requirements.txt", "config.example.yaml", "systemd/dmesh-gateway.service.in",
                     "src/dmesh_gateway/__main__.py", "src/dmesh_core/gateway.py", "tests"],
    "laptop_windows": ["README.md", "install.ps1", "configure.ps1", "run.ps1", "stop.ps1", "diagnose.ps1",
                       "requirements.txt", "config.example.yaml", "src/dmesh_laptop/__main__.py",
                       "src/dmesh_core/receiver.py", "models/README.md", "tests"],
    "arduino_uno": ["README.md", "install.sh", "build.sh", "flash.sh", "monitor.sh", "platformio.ini",
                    "src/main.cpp", "lib/dm_telemetry/dm_telemetry.c", "tests"],
}


def main():
    problems = []
    for dev, items in CONTRACT.items():
        d = ROOT / "deploy" / dev
        for it in items:
            if not (d / it).exists():
                problems.append(f"{dev}: missing {it}")
        for sh in d.glob("*.sh"):
            r = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            if r.returncode:
                problems.append(f"{dev}: bash syntax error in {sh.name}: {r.stderr.strip()}")
            first = sh.read_text().splitlines()[0] if sh.read_text() else ""
            if not sh.name.startswith("_") and "cd \"$(dirname \"$0\")\"" not in sh.read_text():
                problems.append(f"{dev}: {sh.name} does not cd to its own directory")
            if not sh.name.startswith("_") and not first.startswith("#!"):
                problems.append(f"{dev}: {sh.name} missing shebang")
        for ps in d.glob("*.ps1"):
            if any(ord(ch) > 127 for ch in ps.read_text(encoding="utf-8")):
                problems.append(f"{dev}: {ps.name} contains non-ASCII (breaks Windows PowerShell 5.1)")
    pwsh = shutil.which("pwsh") or shutil.which("powershell.exe")
    if pwsh:
        for ps in (ROOT / "deploy/laptop_windows").glob("*.ps1"):
            path = ps
            if pwsh.endswith(".exe"):
                try:
                    path = subprocess.run(["wslpath", "-w", str(ps)], capture_output=True, text=True).stdout.strip() or ps
                except FileNotFoundError:
                    pass
            cmd = ("$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$null,[ref]$e); "
                   "if ($e) { $e | ForEach-Object { $_.Message }; exit 1 }") % path
            r = subprocess.run([pwsh, "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=60)
            if r.returncode:
                problems.append(f"laptop_windows: PowerShell parse error in {ps.name}: {r.stdout.strip()}")
    else:
        print("note: no PowerShell available; .ps1 syntax not checked")
    for p in problems:
        print("PROBLEM:", p)
    print("deployment contract OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
