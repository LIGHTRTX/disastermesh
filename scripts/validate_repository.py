#!/usr/bin/env python3
"""Repository structure + configuration validation. Exit 1 on any problem."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = [
    "README.md", "ARCHITECTURE.md", "DEPLOYMENT.md", "HARDWARE_CONNECTIONS.md", "ENGINEERING_AUDIT.md",
    "TEST_REPORT.md", "RESEARCH_METHODOLOGY.md", "RELEASE_CHECKLIST.md", "KNOWN_LIMITATIONS.md",
    "CONTRIBUTING.md", "CHANGELOG.md", "LICENSE", ".gitignore", ".gitattributes", ".env.example",
    "shared/protocol/mve_ble_v1.json", "shared/protocol/MVE-BLE-1.md", "shared/c/mve_ble.c",
    "shared/python/dmesh_core/packet.py", "shared/test_vectors/mve_ble_v1_vectors.json",
    "simulation/run_scenarios.py", "research/experiments/run_experiments.py",
    ".github/workflows/python-tests.yml", ".github/workflows/firmware-build.yml",
    ".github/workflows/protocol-tests.yml", ".github/workflows/release-validation.yml",
    "scripts/run_all_tests.py", "scripts/package_devices.py",
]
LABELS = ["IMPLEMENTED AND TESTED", "IMPLEMENTED BUT NOT HARDWARE-TESTED", "SIMULATED", "NOT IMPLEMENTED",
          "ADDITIONAL HARDWARE REQUIRED"]
SECRET_PATTERNS = [r"AKIA[0-9A-Z]{16}", r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----", r"ghp_[A-Za-z0-9]{36}",
                   r"sk-[A-Za-z0-9]{32,}", r"xox[bap]-[A-Za-z0-9-]{10,}"]


def tracked_or_candidate_files():
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.split("\n")
        return [ROOT / f for f in out if f]
    except Exception:
        return [p for p in ROOT.rglob("*") if p.is_file() and ".venv" not in p.parts and ".git" not in p.parts]


def main():
    problems = []
    for r in REQUIRED:
        if not (ROOT / r).exists():
            problems.append(f"missing {r}")
    # configuration templates
    sys.path.insert(0, str(ROOT / "deploy/raspberry_pi/src"))
    try:
        from dmesh_gateway import config as pic
        pic.load(ROOT / "deploy/raspberry_pi/config.example.yaml")
    except Exception as e:
        problems.append(f"Pi config template invalid: {e}")
    sys.path.pop(0)
    for m in [k for k in sys.modules if k.startswith(("dmesh_core", "dmesh_gateway"))]:
        del sys.modules[m]
    sys.path.insert(0, str(ROOT / "deploy/laptop_windows/src"))
    try:
        from dmesh_laptop import config as lc
        lc.load(ROOT / "deploy/laptop_windows/config.example.yaml")
    except Exception as e:
        problems.append(f"laptop config template invalid: {e}")
    try:
        cfg = json.loads((ROOT / "deploy/esp32_cam/config.example.json").read_text())
        r = subprocess.run([sys.executable, str(ROOT / "deploy/esp32_cam/tools/gen_config.py"), "--check",
                            str(ROOT / "deploy/esp32_cam/config.example.json")], capture_output=True, text=True)
        if r.returncode:
            problems.append(f"ESP32 config template invalid: {r.stdout}{r.stderr}")
        del cfg
    except Exception as e:
        problems.append(f"ESP32 config template unreadable: {e}")
    # generated / synchronised artefacts
    for cmd in (["tools/protocol_validator/gen_constants.py", "--check"],
                ["tools/protocol_validator/gen_vectors.py", "--check"], ["scripts/sync_shared.py", "--check"]):
        r = subprocess.run([sys.executable, str(ROOT / cmd[0]), *cmd[1:]], capture_output=True, text=True)
        if r.returncode:
            problems.append(f"{cmd[0]} --check failed: {(r.stdout + r.stderr).strip()[-300:]}")
    # secrets / large files
    for f in tracked_or_candidate_files():
        if not f.is_file():
            continue
        if f.stat().st_size > 5 * 1024 * 1024:
            problems.append(f"large file {f.relative_to(ROOT)} ({f.stat().st_size} B)")
        if f.suffix in {".png", ".jpg", ".bin", ".npz", ".zip"}:
            continue
        text = f.read_text(errors="ignore")
        for pat in SECRET_PATTERNS:
            if re.search(pat, text):
                problems.append(f"possible secret in {f.relative_to(ROOT)} ({pat})")
    # status vocabulary present in README
    readme = (ROOT / "README.md").read_text() if (ROOT / "README.md").exists() else ""
    for lab in LABELS:
        if lab not in readme:
            problems.append(f"README status table lacks label '{lab}'")
    for p in problems:
        print("PROBLEM:", p)
    print("repository OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
