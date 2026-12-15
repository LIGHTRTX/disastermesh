#!/usr/bin/env python3
"""Optional: zip each deploy/<device> folder into dist/<device>.zip (no venvs, state, configs, builds).
The folders in Git remain the primary deliverable; the archives are a convenience."""
import fnmatch
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEVICES = ["esp32_cam", "raspberry_pi", "laptop_windows", "arduino_uno"]
EXCLUDE_DIRS = {".venv", ".pio", "state", "logs", "data", "__pycache__", ".pytest_cache"}
EXCLUDE_FILES = ["config.yaml", "config.json", "dm_config_generated.h", "board_custom.h", "*.pid", "*.pyc",
                 "*.pt", "*.onnx", "*.npz", "*.sqlite"]


def files(dev):
    base = ROOT / "deploy" / dev
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base)
        if p.is_dir() or EXCLUDE_DIRS & set(rel.parts):
            continue
        if any(fnmatch.fnmatch(p.name, pat) for pat in EXCLUDE_FILES):
            continue
        yield p, rel


def main():
    sys.path.insert(0, str(ROOT / "scripts"))
    import subprocess
    if subprocess.run([sys.executable, str(ROOT / "scripts/sync_shared.py"), "--check"]).returncode:
        print("shared copies out of date: run scripts/sync_shared.py first", file=sys.stderr)
        return 1
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    manifest = {}
    for dev in DEVICES:
        z = out / f"disastermesh-{dev}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            n = 0
            for p, rel in files(dev):
                info = zipfile.ZipInfo(f"{dev}/{rel.as_posix()}", date_time=(2026, 1, 1, 0, 0, 0))
                info.external_attr = (0o755 if p.suffix == ".sh" else 0o644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, p.read_bytes())
                n += 1
        manifest[z.name] = {"files": n, "bytes": z.stat().st_size,
                            "sha256": hashlib.sha256(z.read_bytes()).hexdigest()}
        print(f"{z.relative_to(ROOT)}: {n} files, {z.stat().st_size} bytes")
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
