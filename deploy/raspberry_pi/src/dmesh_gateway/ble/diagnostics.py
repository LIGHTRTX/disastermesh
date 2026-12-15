"""Raspberry Pi BLE capability diagnostics.

Tests, in order, and reports each as PASS / FAIL / SKIP with evidence:
  1. adapter availability          (/sys/class/bluetooth, btmgmt info)
  2. BlueZ status                   (systemctl is-active bluetooth, bluetoothd -v)
  3. central scanning               (Bleak scan on the upstream adapter)
  4. peripheral advertising         (LEAdvertisingManager1.RegisterAdvertisement)
  5. GATT service registration      (GattManager1.RegisterApplication)
  6. concurrent central+peripheral  (scan while advertising + GATT registered)
  7. connection stability (--full)  (hold camera + laptop connections, count drops)

Step 6 only proves the controller can scan while advertising. Whether it can hold a
central connection and a peripheral connection at the same time is proven only by
--full with both real devices present. If it fails, configure a second USB BLE adapter
(ble.adapter_downstream: hci1). This tool never enables Wi-Fi as a workaround.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
from pathlib import Path


def _run(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


class Report:
    def __init__(self):
        self.items = []

    def add(self, name, status, evidence=""):
        self.items.append({"test": name, "status": status, "evidence": str(evidence)[:2000]})
        print(f"[{status:4}] {name}: {str(evidence).splitlines()[0] if evidence else ''}")

    @property
    def failed(self):
        return any(i["status"] == "FAIL" for i in self.items)


def check_adapters(rep: Report, cfg):
    adapters = sorted(p.name for p in Path("/sys/class/bluetooth").glob("hci*")) \
        if Path("/sys/class/bluetooth").exists() else []
    rep.add("adapter availability", "PASS" if adapters else "FAIL", adapters or "no hci adapters")
    for role in ("adapter_upstream", "adapter_downstream"):
        a = cfg["ble"][role]
        rep.add(f"configured {role} present", "PASS" if a in adapters else "FAIL", a)
    if shutil.which("btmgmt"):
        code, out = _run(["btmgmt", "info"])
        le = "le" in out and "advertising" in out
        rep.add("controller supports LE + advertising", "PASS" if code == 0 and le else "FAIL", out)
    else:
        rep.add("controller supports LE + advertising", "SKIP", "btmgmt not installed (bluez package)")
    return adapters


def check_bluez(rep: Report):
    code, out = _run(["systemctl", "is-active", "bluetooth"])
    rep.add("bluetooth service active", "PASS" if out.strip() == "active" else "FAIL", out)
    code, ver = _run(["bluetoothd", "-v"])
    rep.add("bluetoothd version", "PASS" if code == 0 else "FAIL", ver)
    return ver


async def check_scan(rep: Report, adapter, seconds=5.0, label="central scanning"):
    try:
        from bleak import BleakScanner
        devs = await BleakScanner.discover(timeout=seconds, adapter=adapter, return_adv=True)
        from dmesh_core import constants as C
        cams = [d.address for d, a in devs.values() if C.SERVICE_UUID in [u.lower() for u in a.service_uuids]]
        rep.add(label, "PASS", f"{len(devs)} devices seen; MVE-BLE devices: {cams}")
        return True
    except Exception as e:
        rep.add(label, "FAIL", repr(e))
        return False


class _DummyEngine:
    def health(self):
        return {"upstream_connected": False, "downstream_connected": False, "store": {"items": 0},
                "rx_invalid": 0}

    def on_downstream_bytes(self, raw, now):
        pass

    def set_downstream_mtu(self, mtu):
        pass

    def downstream_connection(self, *a, **k):
        pass

    def next_downstream(self, now):
        return None


async def check_peripheral(rep: Report, cfg):
    from .peripheral import LaptopLink
    link = LaptopLink(_DummyEngine(), cfg, asyncio.Event())
    try:
        await link.register()
        rep.add("GATT service registration", "PASS", "RegisterApplication OK")
        rep.add("peripheral advertising", "PASS", "RegisterAdvertisement OK")
        return link
    except Exception as e:
        rep.add("GATT service registration / advertising", "FAIL", repr(e))
        await link.close()
        return None


async def diagnose(cfg, full=False, hold_s=60):
    rep = Report()
    check_adapters(rep, cfg)
    ver = check_bluez(rep)
    await check_scan(rep, cfg["ble"]["adapter_upstream"])
    link = await check_peripheral(rep, cfg)
    if link:
        ok = await check_scan(rep, cfg["ble"]["adapter_upstream"], 5.0,
                              "concurrent scan while advertising + GATT server")
        if not ok and cfg["ble"]["adapter_upstream"] == cfg["ble"]["adapter_downstream"]:
            rep.add("recommendation", "INFO",
                    "Single controller could not scan while advertising. Add a second BLE adapter "
                    "and set ble.adapter_downstream: hci1.")
        await link.close()
    else:
        rep.add("concurrent scan while advertising + GATT server", "SKIP", "peripheral role failed")
    if full:
        await full_test(rep, cfg, hold_s)
    else:
        rep.add("concurrent central+peripheral CONNECTIONS", "SKIP",
                "run with --full while camera and laptop are present to prove simultaneous roles")
    return rep, ver


async def full_test(rep: Report, cfg, hold_s):
    """Hold both real connections using the production gateway code for hold_s seconds."""
    from dmesh_core.gateway import GatewayEngine
    from dmesh_core.store import StoreForwardQueue
    from .central import CameraLink
    from .peripheral import LaptopLink
    stop = asyncio.Event()
    eng = GatewayEngine(StoreForwardQueue())
    cam, lap = CameraLink(eng, cfg, stop), LaptopLink(eng, cfg, stop)
    await lap.register()
    tasks = [asyncio.create_task(cam.run()), asyncio.create_task(lap.pump())]
    t0, both = time.time(), 0.0
    while time.time() - t0 < hold_s:
        await asyncio.sleep(1)
        if cam.connected and lap.notifying.is_set():
            both += 1
    stop.set()
    for t in tasks:
        t.cancel()
    await lap.close()
    st = "PASS" if both >= hold_s * 0.9 else "FAIL"
    rep.add("concurrent central+peripheral CONNECTIONS", st,
            f"both connected {both:.0f}/{hold_s}s; camera connects={cam.stats['connects']} "
            f"disconnects={cam.stats['disconnects']}; laptop sessions={lap.stats['sessions']}; "
            f"units stored={eng.stats['units_stored']}")


def main(cfg, out_path, full=False, hold_s=60):
    rep, ver = asyncio.run(diagnose(cfg, full, hold_s))
    out = {"classification": "PHYSICAL HARDWARE TEST", "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "bluez": ver, "results": rep.items}
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(out, indent=1))
    print(f"report written to {out_path}")
    return 1 if rep.failed else 0
