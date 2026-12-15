"""DisasterMesh laptop receiver.

  python -m dmesh_laptop run [--sim] [--config config.yaml] [--duration N]
  python -m dmesh_laptop diagnose [--config config.yaml]
  python -m dmesh_laptop check-config [--config config.yaml]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.handlers
import os
import platform
import signal
import sys
import time

from . import config as cfgmod

log = logging.getLogger("dmesh.laptop")


def setup_logging(cfg):
    d = cfgmod.resolve(cfg["logging"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(cfg["logging"]["level"])
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(d / "receiver.log", maxBytes=5_000_000, backupCount=5,
                                              encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.handlers[:] = [fh, sh]
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


async def run(cfg, sim: bool, duration: float) -> int:
    import uvicorn

    from .api.server import create_app
    from .pipeline import Pipeline
    from .qwen.ollama import QwenAssistant

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(s, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows: Ctrl+C raises KeyboardInterrupt
            pass
    p = Pipeline(cfg, "SIMULATED" if sim else "BLE")
    p.loop = loop
    if cfg["qwen"]["enabled"]:
        p.qwen = QwenAssistant(cfg["qwen"])
        st = await loop.run_in_executor(None, p.qwen.probe)
        log.info("Qwen: %s", st["reason"] if not st["available"] else f"{st['model']} vision={st['vision']}")
    log.info("detector: %s", p.detector.info())
    if sim:
        from .sim_source import SimSource
        source = SimSource(p, cfg, stop)
        log.warning("SIMULATION MODE: camera and gateway are simulated in-process; no BLE radio used")
    else:
        from .ble.client import GatewayClient
        source = GatewayClient(p, cfg, stop)
    server = uvicorn.Server(uvicorn.Config(create_app(p), host=cfg["api"]["host"], port=int(cfg["api"]["port"]),
                                           log_level="warning", lifespan="off"))
    server.install_signal_handlers = lambda: None
    pidf = cfgmod.resolve("state/receiver.pid")
    pidf.parent.mkdir(parents=True, exist_ok=True)
    pidf.write_text(str(os.getpid()))
    log.info("dashboard: http://%s:%s/", cfg["api"]["host"], cfg["api"]["port"])
    tasks = [asyncio.create_task(source.run()), asyncio.create_task(server.serve())]
    t0 = time.monotonic()
    try:
        while not stop.is_set():
            if duration and time.monotonic() - t0 >= duration:
                break
            if any(t.done() for t in tasks):
                for t in tasks:
                    if t.done() and t.exception():
                        log.error("task failed: %r", t.exception())
                        stop.set()
                        return 1
                break
            await asyncio.sleep(0.2)
    finally:
        stop.set()
        server.should_exit = True
        await asyncio.gather(*tasks, return_exceptions=True)
        p.pool.shutdown(wait=False, cancel_futures=True)
        try:
            pidf.unlink()
        except OSError:
            pass
    log.info("receiver stopped: %d frames, %d telemetry", len(p.rx.frames), len(p.rx.telemetry))
    return 0


def diagnose(cfg) -> int:
    from .qwen.ollama import QwenAssistant
    from .vision import gpu
    from .vision.detector import make_detector, timed_detect
    rep = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version.split()[0],
           "platform": platform.platform(), "machine": platform.machine()}
    ok = True
    print(f"Python {rep['python']} on {rep['platform']}")
    if sys.version_info < (3, 10):
        print("FAIL: Python >= 3.10 required")
        ok = False
    mods = {}
    for m in ("numpy", "PIL", "yaml", "fastapi", "uvicorn", "bleak", "cv2", "scipy", "torch", "ultralytics"):
        try:
            mod = __import__(m)
            mods[m] = getattr(mod, "__version__", "ok")
        except Exception as e:
            mods[m] = None if m in ("torch", "ultralytics") else f"MISSING ({e.__class__.__name__})"
    rep["modules"] = mods
    for k, v in mods.items():
        flag = "OK  " if v and not str(v).startswith("MISSING") else ("opt " if k in ("torch", "ultralytics") else "FAIL")
        if flag == "FAIL" and k not in ("cv2", "scipy"):
            ok = False
        print(f"[{flag}] {k}: {v or 'not installed (optional)'}")
    g = gpu.report()
    rep["gpu"] = g
    smi = g["nvidia_smi"]
    print("[info] NVIDIA:", smi.get("gpus") if smi["available"] else smi["reason"])
    print("[info] PyTorch CUDA:", g["torch"])
    want = cfg["vision"]["device"]
    print("[info] selected vision device:", gpu.select_device(want) if want != "cuda" else "cuda (forced)")
    import numpy as np
    det = make_detector(cfg["vision"])
    r = timed_detect(det, np.zeros((240, 320, 3), np.uint8))
    rep["detector"] = r
    print(f"[info] detector {det.info()['backend']}: test inference {r['inference_ms']} ms on CPU-sized frame")
    q = QwenAssistant(cfg["qwen"]).probe() if cfg["qwen"]["enabled"] else {"reason": "disabled"}
    rep["qwen"] = q
    print("[info] Qwen/Ollama:", q.get("model") or q.get("reason"), "(optional)")
    try:
        import bleak  # noqa: F401
        from bleak import BleakScanner

        async def scan():
            return await BleakScanner.discover(timeout=5.0, return_adv=True)
        from dmesh_core import constants as C
        devs = asyncio.run(scan())
        gws = [d.address for d, a in devs.values() if C.SERVICE_UUID in [u.lower() for u in a.service_uuids]]
        rep["ble"] = {"devices_seen": len(devs), "mve_ble_devices": gws}
        print(f"[{'OK  ' if True else ''}] BLE adapter usable: {len(devs)} devices seen; MVE-BLE devices: {gws or 'none'}")
    except Exception as e:
        rep["ble"] = {"error": str(e)}
        print(f"[WARN] BLE scan failed: {e} (no adapter / Bluetooth off / unsupported in this environment)")
    out = cfgmod.resolve("state/diagnostics.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=1, default=str))
    print("report:", out)
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="dmesh_laptop")
    ap.add_argument("command", choices=["run", "diagnose", "check-config"])
    ap.add_argument("--config", default=str(cfgmod.DEPLOY_DIR / "config.yaml"))
    ap.add_argument("--sim", action="store_true")
    ap.add_argument("--duration", type=float, default=0)
    a = ap.parse_args(argv)
    path = a.config if os.path.exists(a.config) else None
    if path is None:
        tmpl = cfgmod.DEPLOY_DIR / "config.example.yaml"
        if a.command == "run" and not a.sim:
            print(f"config not found: {a.config} (run configure.ps1)", file=sys.stderr)
            return 2
        path = str(tmpl)
    try:
        cfg = cfgmod.load(path)
    except cfgmod.ConfigError as e:
        print(f"CONFIG ERROR: {e}", file=sys.stderr)
        return 2
    if a.command == "check-config":
        print(f"config OK ({path})")
        return 0
    setup_logging(cfg)
    if a.command == "diagnose":
        return diagnose(cfg)
    sim = a.sim or cfg["mode"] == "sim"
    try:
        return asyncio.run(run(cfg, sim, a.duration))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
