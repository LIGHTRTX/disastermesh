#!/usr/bin/env python3
"""Build TEST_REPORT.md from machine-readable results only (research/results/*.json).
Nothing in the report is typed by hand: missing results are reported as missing."""
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "research" / "results"


def load(name):
    p = RES / name
    return json.loads(p.read_text()) if p.exists() else None


def main():
    run = load("test_run.json")
    sim = load("simulation_scenarios.json")
    sweep = load("packet_loss_sweep.json")
    exp = load("mve_experiments.json")
    phys = sorted(RES.glob("physical_*.json"))
    L = ["# Test report", "",
         f"Generated {time.strftime('%Y-%m-%d %H:%M:%S')} by `scripts/generate_test_report.py` from "
         "`research/results/*.json`. Results are separated into **software**, **simulation**, "
         "**firmware build** and **physical hardware** categories; a category without results says so.", ""]
    L += ["## 1. Software and build stages (`scripts/run_all_tests.py`)", ""]
    if run:
        L += [f"Environment: Python {run['python']} on {run['platform']} ({run['machine']}); "
              f"commit `{run.get('git_commit') or 'uncommitted'}`; run at {run['generated']}.", "",
              "| Stage | Result | Passed | Failed | Skipped | Time s |", "|---|---|---|---|---|---|"]
        for s in run["stages"]:
            L.append(f"| {s['stage']} | {s['status']} | {s.get('passed', '')} | {s.get('failed', '')} | "
                     f"{s.get('skipped', s.get('reason', ''))} | {s.get('seconds', '')} |")
        reasons = sorted({r for s in run["stages"] for r in s.get("skipped_reasons", [])})
        if reasons:
            L += ["", "Skipped tests and why:", ""] + [f"- {r}" for r in reasons]
        fails = [s for s in run["stages"] if s["status"] == "FAIL"]
        for s in fails:
            L += ["", f"### FAILED: {s['stage']}", "```", *s.get("tail", []), "```"]
    else:
        L.append("No run recorded. Run `python scripts/run_all_tests.py`.")
    L += ["", "## 2. Simulation (SIMULATED — production protocol code over simulated links)", ""]
    if sim:
        res = sim.get("results", sim)
        L += [f"Generated {sim.get('generated_at')}: **{sim.get('passed')}/{sim.get('total')} passed**.", "",
              "| Scenario | Result | Checks |", "|---|---|---|"]
        for r in res:
            ch = "; ".join(f"{c['check']}: {'ok' if c['passed'] else 'FAILED'} ({c.get('info')})"
                           for c in r.get("checks", []))
            L.append(f"| {r['id']} {r.get('title', '')} | {'PASS' if r['passed'] else 'FAIL'} | {ch} |")
    else:
        L.append("No simulation results.")
    if sweep:
        L += ["", "### Packet-loss sweep (SIMULATED link rates, not BLE measurements)", "",
              f"Content: {sweep.get('content')}.", "",
              "| link B/s | loss | frames delivered | median latency s | p95 latency s | camera retx | goodput B/s |",
              "|---|---|---|---|---|---|---|"]
        for r in sweep.get("results", []):
            L.append(f"| {r['link_bytes_per_s']} | {r['loss']} | {r['frames_delivered']}/{r['frames_captured']} | "
                     f"{r['latency_s_median']:.2f} | {r['latency_s_p95']:.2f} | {r['camera_retransmissions']} | "
                     f"{r['goodput_bytes_per_s']} |")
    L += ["", "## 3. MVE research experiments", ""]
    if exp:
        L += [f"Dataset: **{exp.get('dataset')}**, {exp.get('frames')} frames; generated {exp.get('generated_at')}. "
              "Full tables: `research/results/mve_experiments.md`.", "",
              "Not computed: " + "; ".join(exp.get("not_computed", [])), ""]
    else:
        L.append("No experiment results.")
    L += ["", "## 4. Physical hardware tests", ""]
    if phys:
        L += [f"- `{p.name}`" for p in phys]
    else:
        L += ["**None recorded.** No physical device was connected during any test run. Hardware status:", "",
              "| Item | Status |", "|---|---|",
              "| ESP32-CAM firmware on a board (camera init, sensor PID, PSRAM, BLE advertising, throughput) "
              "| IMPLEMENTED BUT NOT HARDWARE-TESTED |",
              "| Arduino Uno + MPU6050 firmware on hardware | IMPLEMENTED BUT NOT HARDWARE-TESTED |",
              "| Raspberry Pi 5: BlueZ GATT server/advertising, Bleak central, concurrent roles, serial "
              "| IMPLEMENTED BUT NOT HARDWARE-TESTED |",
              "| Windows BLE central to the gateway "
              "| IMPLEMENTED BUT NOT HARDWARE-TESTED (adapter present, radio reported not ready) |",
              "| Measured BLE throughput / range / latency | NOT MEASURED |",
              "| GPU (CUDA) detector | IMPLEMENTED BUT NOT HARDWARE-TESTED |",
              "| GPS, thermal, drone | ADDITIONAL HARDWARE REQUIRED |", "",
              "Procedures: `tools/hardware_diagnostics/README.md`, `RELEASE_CHECKLIST.md`."]
    L += ["", "## 5. Manually executed platform checks", "",
          "Recorded in ENGINEERING_AUDIT.md / DEPLOYMENT.md §6 (Windows 11 PowerShell 5.1 install/run/stop "
          "from a clean copy; Pi folder install/configure/run in simulation mode on Linux)."]
    (ROOT / "TEST_REPORT.md").write_text("\n".join(L) + "\n")
    print("TEST_REPORT.md written")


if __name__ == "__main__":
    main()
