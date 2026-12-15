#!/usr/bin/env python3
"""Copy canonical shared code into each self-contained device folder, or verify copies.

Why copies instead of imports/symlinks: every deploy/<device> folder must work on its
own after a clone (and on Windows, where symlinks are unreliable). Drift is prevented
by `--check`, which runs in tests and CI and fails on any byte difference.

    python scripts/sync_shared.py          # update copies
    python scripts/sync_shared.py --check  # exit 1 if any copy differs
"""
from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "shared" / "python" / "dmesh_core"
CDIR = ROOT / "shared" / "c"

MAPPINGS = [
    # (source dir, files or None for all *.py, destination dir)
    (PY, None, ROOT / "deploy" / "raspberry_pi" / "src" / "dmesh_core"),
    (PY, None, ROOT / "deploy" / "laptop_windows" / "src" / "dmesh_core"),
    (CDIR, ["mve_ble.h", "mve_ble.c", "mve_ble_constants.h", "mve_bitplane.h", "mve_bitplane.c"],
     ROOT / "deploy" / "esp32_cam" / "firmware" / "lib" / "mve_ble"),
    (CDIR, ["dm_telemetry.h", "dm_telemetry.c"],
     ROOT / "deploy" / "arduino_uno" / "lib" / "dm_telemetry"),
    (ROOT / "shared" / "protocol", ["mve_ble_v1.json"], ROOT / "deploy" / "raspberry_pi" / "protocol"),
    (ROOT / "shared" / "protocol", ["mve_ble_v1.json"], ROOT / "deploy" / "laptop_windows" / "protocol"),
]


def files_for(src: Path, names):
    if names is None:
        return sorted(p.name for p in src.glob("*.py"))
    return names


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    problems = []
    for src, names, dst in MAPPINGS:
        wanted = files_for(src, names)
        if a.check:
            for n in wanted:
                d = dst / n
                if not d.exists():
                    problems.append(f"missing {d.relative_to(ROOT)}")
                elif not filecmp.cmp(src / n, d, shallow=False):
                    problems.append(f"differs {d.relative_to(ROOT)}")
            if names is None and dst.exists():
                extra = {p.name for p in dst.glob("*.py")} - set(wanted)
                problems += [f"stale extra {dst.relative_to(ROOT)}/{e}" for e in sorted(extra)]
        else:
            dst.mkdir(parents=True, exist_ok=True)
            if names is None:
                for p in dst.glob("*.py"):
                    if p.name not in wanted:
                        p.unlink()
            for n in wanted:
                shutil.copy2(src / n, dst / n)
            (dst / "SYNCED_FROM_SHARED.txt").write_text(
                f"Files here are copies of {src.relative_to(ROOT).as_posix()}/ made by "
                "scripts/sync_shared.py.\nEdit the canonical source, then re-run the script. "
                "Tests fail if these copies drift.\n", newline="\n")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        print("run: python scripts/sync_shared.py", file=sys.stderr)
        return 1
    print("shared copies " + ("verified" if a.check else "synchronised"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
