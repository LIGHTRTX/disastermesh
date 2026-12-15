#!/usr/bin/env python3
"""Run every validation that this machine can run and write TEST_REPORT.md.

    python scripts/run_all_tests.py [--quick] [--no-firmware] [--no-report]

Stages: repository + config validation, unit, integration, protocol/cross-language (C compiler),
simulation, regression, end-to-end (independent deploy folders), device-folder tests,
static analysis (ruff), deployment-script checks, firmware builds (PlatformIO, if installed).
A stage whose tool is missing is reported SKIPPED (never PASS). Physical hardware tests are
never run here. Exit code 1 if any stage FAILED.
"""
import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "research" / "results" / "test_run.json"


def find_tool(name):
    for d in (ROOT / ".venv/bin", ROOT / ".venv/Scripts", Path(sys.executable).parent):
        for cand in (d / name, d / f"{name}.exe"):
            if cand.exists():
                return str(cand)
    return shutil.which(name)


def run(cmd, cwd=ROOT, timeout=1800, env=None):
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout + p.stderr), time.time() - t
    except subprocess.TimeoutExpired as e:
        return 124, f"TIMEOUT after {timeout}s\n{e.stdout or ''}", time.time() - t


def pytest_stage(name, paths, extra=()):
    junit = ROOT / "research" / "results" / f".junit_{name}.xml"
    code, out, dt = run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
                         f"--junitxml={junit}", *extra, *paths])
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    if junit.exists():
        xml = junit.read_text()
        m = re.search(r'<testsuite [^>]*errors="(\d+)" failures="(\d+)" skipped="(\d+)" tests="(\d+)"', xml)
        if m:
            e, f, s, n = map(int, m.groups())
            counts = {"passed": n - e - f - s, "failed": f, "skipped": s, "errors": e}
        junit.unlink()
    skipped_reasons = re.findall(r"SKIPPED \[\d+\] (.+)", out)
    status = "PASS" if code == 0 else ("NO TESTS" if code == 5 else "FAIL")
    return {"stage": name, "status": status, "seconds": round(dt, 1), **counts,
            "skipped_reasons": [_scrub(r) for r in skipped_reasons],
            "tail": [_scrub(t) for t in (out.strip().splitlines()[-25:] if status != "PASS" else out.strip().splitlines()[-1:])]}


def _rel(c):
    """Record commands without local absolute paths (no usernames in committed results)."""
    c = str(c)
    if c == sys.executable:
        return "python"
    return c.replace(str(ROOT) + os.sep, "").replace(str(ROOT), ".")


def _scrub(line):
    return line.replace(str(ROOT), ".").replace(str(Path.home()), "~")


def cmd_stage(name, cmd, cwd=ROOT, skip_reason=None, timeout=1800):
    if skip_reason:
        return {"stage": name, "status": "SKIPPED", "reason": skip_reason}
    code, out, dt = run(cmd, cwd=cwd, timeout=timeout)
    return {"stage": name, "status": "PASS" if code == 0 else "FAIL", "seconds": round(dt, 1),
            "command": " ".join(_rel(c) for c in cmd), "tail": [_scrub(t) for t in out.strip().splitlines()[-25:]]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="skip slow end-to-end tests and firmware builds")
    ap.add_argument("--no-firmware", action="store_true")
    ap.add_argument("--no-report", action="store_true")
    a = ap.parse_args()
    stages = []

    def add(s):
        stages.append(s)
        extra = f" ({s.get('passed', 0)} passed, {s.get('failed', 0)} failed, {s.get('skipped', 0)} skipped)" \
            if "passed" in s else (f" ({s['reason']})" if s.get("reason") else "")
        print(f"[{s['status']:>7}] {s['stage']}{extra}", flush=True)
        if s["status"] == "FAIL":
            print("    " + "\n    ".join(s.get("tail", [])), flush=True)

    add(cmd_stage("repository + configuration validation", [sys.executable, "scripts/validate_repository.py"]))
    add(pytest_stage("unit", ["tests/unit"]))
    add(pytest_stage("integration", ["tests/integration"]))
    add(pytest_stage("protocol + cross-language (Python vectors, C harness, firmware host test)",
                     ["tests/cross_language"]))
    add(pytest_stage("simulation scenarios S01-S20 (SIMULATED)", ["tests/simulation"]))
    add(pytest_stage("regression", ["tests/regression"]))
    add(pytest_stage("end-to-end (deploy folders copied and run standalone)", ["tests/end_to_end"],
                     ["-m", "not slow"] if a.quick else []))
    add(pytest_stage("Raspberry Pi folder tests", ["deploy/raspberry_pi/tests"]))
    add(pytest_stage("laptop folder tests", ["deploy/laptop_windows/tests"]))
    add(pytest_stage("Arduino folder host tests", ["deploy/arduino_uno/tests"]))
    ruff = find_tool("ruff")
    add(cmd_stage("static analysis (ruff)", [ruff, "check", "."] if ruff else [], skip_reason=None if ruff else
                  "ruff not installed"))
    add(cmd_stage("deployment contract + script syntax", [sys.executable, "tools/deployment_validator/validate_deploy.py"]))
    pio = find_tool("pio")
    for dev, envs in (("esp32_cam", ["esp32cam_aithinker"]), ("arduino_uno", ["uno"])):
        reason = "PlatformIO not installed" if not pio else ("--quick/--no-firmware" if a.quick or a.no_firmware else None)
        if not reason:
            gen = ROOT / "deploy/esp32_cam/tools/gen_config.py"
            if dev == "esp32_cam":
                run([sys.executable, str(gen)], cwd=ROOT / "deploy" / dev)
        add(cmd_stage(f"firmware build: {dev} ({', '.join(envs)})",
                      [pio or "pio", "run", *sum((["-e", e] for e in envs), [])], cwd=ROOT / "deploy" / dev,
                      skip_reason=reason, timeout=3600))
    code, out, _ = run([sys.executable, "simulation/run_scenarios.py"])
    summary = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version.split()[0],
               "platform": platform.platform(), "machine": platform.machine(),
               "git_commit": run(["git", "rev-parse", "--short", "HEAD"])[1].strip() if shutil.which("git") else "",
               "stages": stages, "hardware_tests": "NOT RUN (no physical hardware attached to this test run)"}
    RESULTS.write_text(json.dumps(summary, indent=1))
    if not a.no_report:
        subprocess.run([sys.executable, str(ROOT / "scripts/generate_test_report.py")], check=False)
    failed = [s["stage"] for s in stages if s["status"] == "FAIL"]
    print(f"\n{len(stages)} stages: {sum(s['status'] == 'PASS' for s in stages)} pass, "
          f"{sum(s['status'] == 'SKIPPED' for s in stages)} skipped, {len(failed)} fail")
    return 1 if failed else 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    sys.exit(main())
