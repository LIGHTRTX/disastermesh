#!/usr/bin/env python3
"""PHYSICAL TEST: measure real BLE application throughput from an MVE-BLE/1 node.

Connects (as central) to a camera or gateway, subscribes to DATA notifications and ACKs every
completed unit, exactly like the production receiver. Reports measured bytes/s, packets/s,
validity and MTU. Do not run while the gateway/receiver holds the same connection.

    python tools/hardware_diagnostics/ble_throughput_probe.py --seconds 60 [--address AA:BB:..] [--adapter hci0]
Writes research/results/physical_ble_throughput_<timestamp>.json
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared" / "python"))
from dmesh_core import constants as C  # noqa: E402
from dmesh_core.link import fit_to_mtu  # noqa: E402
from dmesh_core.receiver import ReceiverEngine  # noqa: E402


async def main(a):
    from bleak import BleakClient, BleakScanner
    kw = {"adapter": a.adapter} if a.adapter else {}
    if a.address:
        dev = await BleakScanner.find_device_by_address(a.address, timeout=15, **kw)
    else:
        dev = await BleakScanner.find_device_by_filter(
            lambda d, ad: C.SERVICE_UUID in [u.lower() for u in ad.service_uuids], timeout=15, **kw)
    if dev is None:
        print("no MVE-BLE device found", file=sys.stderr)
        return 1
    rx = ReceiverEngine()
    rx.on_frame = lambda rec: None
    stamps = []

    def on(_c, data):
        stamps.append((time.monotonic(), len(data)))
        rx.on_bytes(bytes(data), time.monotonic())

    async with BleakClient(dev, **kw) as cl:
        backend = getattr(cl, "_backend", None)
        if backend is not None and hasattr(backend, "_acquire_mtu"):
            try:
                await backend._acquire_mtu()
            except Exception:
                pass
        mtu = cl.mtu_size
        await cl.start_notify(C.DATA_CHAR_UUID, on)
        t0 = time.monotonic()
        while time.monotonic() - t0 < a.seconds:
            while (raw := rx.pop_outgoing()) is not None:
                await cl.write_gatt_char(C.CONTROL_CHAR_UUID, fit_to_mtu(raw, mtu), response=False)
            rx.tick(time.monotonic())
            await asyncio.sleep(0.01)
    if len(stamps) < 2:
        print("no notifications received", file=sys.stderr)
        return 1
    span = stamps[-1][0] - stamps[0][0]
    total = sum(n for _, n in stamps)
    res = {"classification": "PHYSICAL HARDWARE TEST", "device": dev.address, "name": dev.name, "mtu": mtu,
           "seconds": round(span, 2), "notifications": len(stamps), "bytes": total,
           "measured_bytes_per_s": round(total / span, 1) if span else None,
           "packets_per_s": round(len(stamps) / span, 1) if span else None,
           "units_completed": rx.stats["units"], "invalid_packets": rx.stats["invalid"],
           "seq_gaps": rx.seq.gaps, "nacks_sent": rx.reasm.stats["nacks"]}
    out = ROOT / "research" / "results" / f"physical_ble_throughput_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--address", default="")
    ap.add_argument("--adapter", default="")
    sys.exit(asyncio.run(main(ap.parse_args())))
