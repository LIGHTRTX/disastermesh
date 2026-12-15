"""DisasterMesh Raspberry Pi gateway entry point.

  python -m dmesh_gateway run       --config config.yaml   # real BLE + serial
  python -m dmesh_gateway sim       --config config.yaml   # SIMULATED camera + laptop, no radio
  python -m dmesh_gateway diagnose  --config config.yaml [--full]
  python -m dmesh_gateway check-config --config config.yaml
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import logging.handlers
import os
import random
import signal
import sys
import time

from dmesh_core.gateway import GatewayConfig, GatewayEngine
from dmesh_core.link import SenderConfig
from dmesh_core.store import StoreConfig, StoreForwardQueue

from . import config as cfgmod
from .monitoring import health

log = logging.getLogger("dmesh.gateway.main")


def setup_logging(cfg):
    d = cfgmod.resolve(cfg["logging"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(cfg["logging"]["level"])
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(d / "gateway.log", maxBytes=5_000_000, backupCount=5)
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.handlers[:] = [fh, sh]


def make_engine(cfg, db=True):
    st = cfg["store"]
    store_cfg = StoreConfig(max_items=int(st["max_items"]), max_bytes=int(st["max_bytes"]),
                            ttl_s_by_priority=cfgmod.ttl_by_priority(cfg),
                            max_telemetry_items=int(st["max_telemetry_items"]))
    path = None
    if db:
        p = cfgmod.resolve(st["path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        path = str(p)
    store = StoreForwardQueue(store_cfg, db_path=path)
    n = cfg["node"]
    session = n["session_id"] or random.randint(1, 255)
    eng = GatewayEngine(store, GatewayConfig(node_id=n["gateway_node_id"], session_id=session,
                                             telemetry_node_id=n["telemetry_node_id"]))
    if store.stats["restored"]:
        log.info("restored %d buffered items from %s", store.stats["restored"], path)
    return eng


async def _housekeeping(engine, cfg, stop, extra_fn):
    hpath = cfgmod.resolve(cfg["health"]["file"])
    last_h = 0.0
    while not stop.is_set():
        engine.tick(time.monotonic())
        if time.monotonic() - last_h >= float(cfg["health"]["interval_s"]):
            h = health.write(hpath, engine, extra_fn())
            last_h = time.monotonic()
            log.debug("health %s buffered=%s", h["state"], h["store"]["items"])
        await asyncio.sleep(0.05)


def _install_signals(stop):
    loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(s, stop.set)
        except NotImplementedError:
            pass


async def run_hardware(cfg):
    from .ble.central import CameraLink
    from .ble.peripheral import LaptopLink
    from .sensors.arduino_serial import ArduinoReader

    stop = asyncio.Event()
    _install_signals(stop)
    engine = make_engine(cfg)
    cam = CameraLink(engine, cfg, stop)
    lap = LaptopLink(engine, cfg, stop)
    await lap.register()
    reader = None
    if cfg["serial"]["enabled"]:
        reader = ArduinoReader(engine, cfg, asyncio.get_running_loop(), stop)
        reader.start()

    def extra():
        return {"mode": "hardware", "camera_link": dict(cam.stats, mtu=cam.mtu, address=cam.address),
                "laptop_link": lap.stats, "arduino": reader.snapshot() if reader else "disabled"}

    tasks = [asyncio.create_task(cam.run()), asyncio.create_task(lap.pump()),
             asyncio.create_task(_housekeeping(engine, cfg, stop, extra))]
    await stop.wait()
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await lap.close()
    engine.store.close()
    log.info("gateway stopped cleanly")


async def run_sim(cfg, duration: float, fps: float):
    """SIMULATED end-to-end loop in real time: SimCamera -> GatewayEngine -> virtual laptop.
    Uses production protocol code; the radio links are in-memory. Not a hardware test."""
    from dmesh_core.camera_sim import SimCamera
    from dmesh_core.packet import TelemetryRecord
    from dmesh_core.receiver import ReceiverEngine

    stop = asyncio.Event()
    _install_signals(stop)
    engine = make_engine(cfg, db=False)
    cam = SimCamera(payload_size=220, sender_cfg=SenderConfig())
    rx = ReceiverEngine()
    engine.upstream_connection(True)
    engine.downstream_connection(True, 247)
    log.warning("SIMULATION MODE: no BLE radio is used; camera and laptop are simulated")

    def extra():
        return {"mode": "SIMULATED", "virtual_laptop_frames": len(rx.frames),
                "virtual_laptop_telemetry": len(rx.telemetry)}

    hk = asyncio.create_task(_housekeeping(engine, cfg, stop, extra))
    t0 = time.monotonic()
    next_cap = next_tel = t0
    i = 0
    while not stop.is_set() and (duration <= 0 or time.monotonic() - t0 < duration):
        now = time.monotonic()
        if now >= next_cap:
            cam.capture(now)
            next_cap = now + 1.0 / fps
        if now >= next_tel:
            engine.ingest_telemetry(TelemetryRecord(1, 0, i, int(now * 1000), (0, 0, 1000), (0, 0, 0), 2500))
            i += 1
            next_tel = now + 0.2
        for _ in range(20):
            raw = cam.next_packet(now)
            if raw is None:
                break
            engine.on_upstream_bytes(raw, now)
        while (raw := engine.pop_upstream()) is not None:
            cam.on_control_bytes(raw, now)
        for _ in range(20):
            raw = engine.next_downstream(now)
            if raw is None:
                break
            rx.on_bytes(raw, now)
        while (raw := rx.pop_outgoing()) is not None:
            engine.on_downstream_bytes(raw, now)
        cam.tick(now)
        rx.tick(now)
        await asyncio.sleep(0.01)
    stop.set()
    await hk
    print(f"SIMULATED run finished: camera captured {cam.captured}, gateway stored "
          f"{engine.stats['units_stored']}, virtual laptop received {len(rx.frames)} frames and "
          f"{len(rx.telemetry)} telemetry records")
    return 0 if len(rx.frames) > 0 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="dmesh_gateway")
    ap.add_argument("command", choices=["run", "sim", "diagnose", "check-config"])
    ap.add_argument("--config", default=str(cfgmod.DEPLOY_DIR / "config.yaml"))
    ap.add_argument("--duration", type=float, default=0, help="sim: seconds (0 = until stopped)")
    ap.add_argument("--fps", type=float, default=1.0)
    ap.add_argument("--full", action="store_true", help="diagnose: hold real connections")
    ap.add_argument("--hold", type=int, default=60)
    a = ap.parse_args(argv)
    cfg_path = a.config if os.path.exists(a.config) else None
    if cfg_path is None and a.command in ("run", "diagnose"):
        print(f"config not found: {a.config} (run ./configure.sh)", file=sys.stderr)
        return 2
    try:
        cfg = cfgmod.load(cfg_path)
    except cfgmod.ConfigError as e:
        print(f"CONFIG ERROR: {e}", file=sys.stderr)
        return 2
    if a.command == "check-config":
        print(f"config OK ({cfg_path or 'defaults'})")
        return 0
    setup_logging(cfg)
    if a.command == "diagnose":
        from .ble import diagnostics
        return diagnostics.main(cfg, cfgmod.resolve("state/ble_diagnostics.json"), a.full, a.hold)
    if a.command == "sim":
        return asyncio.run(run_sim(cfg, a.duration, a.fps))
    asyncio.run(run_hardware(cfg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
