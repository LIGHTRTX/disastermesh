#!/usr/bin/env python3
"""Run all simulation scenarios S01-S20 and record results (SIMULATED classification).

    python simulation/run_scenarios.py [--only S04,S07] [--out research/results/simulation_scenarios.json]
Exit status is non-zero if any scenario fails.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simulation.scenarios.scenarios import SCENARIOS, run  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default=str(ROOT / "research" / "results" / "simulation_scenarios.json"))
    a = ap.parse_args()
    ids = [s.strip() for s in a.only.split(",") if s.strip()] or sorted(SCENARIOS)
    results = []
    for sid in ids:
        t0 = time.perf_counter()
        r = run(sid)
        r["wall_time_s"] = round(time.perf_counter() - t0, 3)
        results.append(r)
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"[{mark}] {sid} {r['title']} ({r['wall_time_s']}s)")
        if not r["passed"]:
            for ch in r.get("checks", []):
                if not ch["passed"]:
                    print(f"       check failed: {ch['check']} -> {ch['info']}")
            if "error" in r:
                print("       " + r["traceback"].replace("\n", "\n       "))
    out = {"classification": "SIMULATED", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "python": platform.python_version(), "platform": platform.platform(),
           "passed": sum(r["passed"] for r in results), "total": len(results), "results": results}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(f"{out['passed']}/{out['total']} scenarios passed -> {a.out}")
    return 0 if out["passed"] == out["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
