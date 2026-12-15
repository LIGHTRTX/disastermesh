"""Laptop BLE central (GATT client) to the Raspberry Pi gateway, via Bleak (WinRT on Windows).

Status: IMPLEMENTED BUT NOT HARDWARE-TESTED. BLE only - there is no Wi-Fi/TCP fallback.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from dmesh_core import constants as C
from dmesh_core.link import fit_to_mtu
from dmesh_core.packet import Packet, encode_control

log = logging.getLogger("dmesh.ble.client")


class GatewayClient:
    def __init__(self, pipeline, cfg: dict, stop: asyncio.Event):
        self.p = pipeline
        self.cfg = cfg["ble"]
        self.stop = stop

    def _match(self, dev, adv):
        want = (self.cfg.get("gateway_address") or "").upper()
        if want:
            return dev.address.upper() == want
        return C.SERVICE_UUID in [u.lower() for u in (adv.service_uuids or [])] and \
            not (dev.name or adv.local_name or "").startswith(C.CAMERA_NAME_PREFIX)

    async def run(self):
        from bleak import BleakClient, BleakScanner

        backoff = list(self.cfg["reconnect_backoff_s"])
        attempt = 0
        kw = {"adapter": self.cfg["adapter"]} if self.cfg.get("adapter") else {}
        link = self.p.link
        while not self.stop.is_set():
            try:
                dev = await BleakScanner.find_device_by_filter(
                    self._match, timeout=float(self.cfg["scan_timeout_s"]), **kw)
                if dev is None:
                    raise TimeoutError("gateway not found (is the Pi advertising? run diagnose on the Pi)")
                gone = asyncio.Event()
                async with BleakClient(dev, disconnected_callback=lambda _c, ev=gone: ev.set(), **kw) as cl:
                    mtu = cl.mtu_size
                    link.update(connected=True, address=dev.address, mtu=mtu)
                    link["connects"] += 1
                    attempt = 0
                    self.p.rx.link_reset()
                    log.info("gateway %s connected, MTU %d", dev.address, mtu)
                    if mtu < C.MIN_MTU:
                        log.error("MTU %d below protocol minimum %d", mtu, C.MIN_MTU)
                    await cl.start_notify(C.DATA_CHAR_UUID, self._on_data)
                    hello = Packet(type=C.PT_CONTROL, payload=encode_control(C.CTRL_HELLO_MTU, mtu))
                    await cl.write_gatt_char(C.CONTROL_CHAR_UUID, hello.encode(), response=True)
                    last_status = 0.0
                    while not self.stop.is_set() and not gone.is_set() and cl.is_connected:
                        sent = False
                        while (raw := self.p.rx.pop_outgoing()) is not None:
                            await cl.write_gatt_char(C.CONTROL_CHAR_UUID, fit_to_mtu(raw, mtu), response=False)
                            sent = True
                        self.p.rx.tick(time.monotonic())
                        if time.monotonic() - last_status > float(self.cfg["status_poll_s"]):
                            last_status = time.monotonic()
                            try:
                                raw = await cl.read_gatt_char(C.STATUS_CHAR_UUID)
                                self.p.gateway_status = dict(json.loads(bytes(raw).decode()),
                                                             read_at=time.time())
                            except Exception as e:
                                log.debug("status read failed: %s", e)
                        if not sent:
                            await asyncio.sleep(0.01)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("gateway link: %s", e)
                self.p.logs.append({"t": time.time(), "event": "ble_error", "detail": str(e)})
            if link["connected"]:
                link["disconnects"] += 1
            link["connected"] = False
            delay = backoff[min(attempt, len(backoff) - 1)]
            attempt += 1
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    def _on_data(self, _c, data: bytearray):
        self.p.link["last_rx"] = time.time()
        self.p.rx.on_bytes(bytes(data), time.monotonic())
