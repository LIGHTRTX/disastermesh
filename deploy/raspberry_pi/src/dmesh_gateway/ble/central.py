"""BLE central (GATT client) role: Pi -> ESP32-CAM, using Bleak on BlueZ.

Status: IMPLEMENTED BUT NOT HARDWARE-TESTED.

Receives DATA/STATUS notifications from the camera and writes ACK/NACK/KEYFRAME_REQUEST/
CONTROL packets (write-without-response) to the camera's control characteristic.
Reconnects forever with back-off; never falls back to any other transport.
"""
from __future__ import annotations

import asyncio
import logging
import time

from dmesh_core import constants as C
from dmesh_core.link import fit_to_mtu

log = logging.getLogger("dmesh.ble.central")


class CameraLink:
    def __init__(self, engine, cfg: dict, stop: asyncio.Event):
        self.engine = engine
        self.cfg = cfg["ble"]
        self.stop = stop
        self.connected = False
        self.mtu = 23
        self.address = None
        self.stats = {"connects": 0, "disconnects": 0, "notifications": 0, "writes": 0,
                      "write_errors": 0}

    def _match(self, device, adv) -> bool:
        want = (self.cfg.get("camera_address") or "").upper()
        if want:
            return device.address.upper() == want
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        name = device.name or adv.local_name or ""
        return C.SERVICE_UUID in uuids and name.startswith(self.cfg["camera_name_prefix"])

    async def run(self):
        from bleak import BleakClient, BleakScanner

        backoff = list(self.cfg["reconnect_backoff_s"])
        attempt = 0
        adapter = self.cfg["adapter_upstream"]
        while not self.stop.is_set():
            try:
                log.info("scanning for camera on %s", adapter)
                dev = await BleakScanner.find_device_by_filter(
                    self._match, timeout=float(self.cfg["scan_timeout_s"]), adapter=adapter)
                if dev is None:
                    raise TimeoutError("camera not found")
                disconnected = asyncio.Event()
                async with BleakClient(dev, adapter=adapter,
                                       disconnected_callback=lambda _c, ev=disconnected: ev.set()) as client:
                    backend = getattr(client, "_backend", None)
                    if backend is not None and hasattr(backend, "_acquire_mtu"):
                        try:
                            await backend._acquire_mtu()
                        except Exception as e:  # older BlueZ: MTU stays at default
                            log.warning("could not acquire MTU: %s", e)
                    self.mtu = client.mtu_size
                    self.address = dev.address
                    if self.mtu < C.MIN_MTU:
                        log.error("camera link MTU %d < %d: protocol cannot run. Check BlueZ/"
                                  "firmware MTU negotiation.", self.mtu, C.MIN_MTU)
                    await client.start_notify(C.DATA_CHAR_UUID, self._on_notify)
                    self.connected = True
                    self.stats["connects"] += 1
                    attempt = 0
                    self.engine.upstream_connection(True)
                    log.info("camera %s connected, MTU %d", dev.address, self.mtu)
                    while not self.stop.is_set() and not disconnected.is_set() and client.is_connected:
                        raw = self.engine.pop_upstream()
                        if raw is None:
                            await asyncio.sleep(0.01)
                            continue
                        try:
                            await client.write_gatt_char(C.CONTROL_CHAR_UUID, fit_to_mtu(raw, self.mtu),
                                                         response=False)
                            self.stats["writes"] += 1
                        except Exception as e:
                            self.stats["write_errors"] += 1
                            log.warning("control write failed: %s", e)
                            await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("camera link: %s", e)
            if self.connected:
                self.stats["disconnects"] += 1
                log.warning("camera disconnected")
            self.connected = False
            self.engine.upstream_connection(False)
            delay = backoff[min(attempt, len(backoff) - 1)]
            attempt += 1
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    def _on_notify(self, _char, data: bytearray):
        self.stats["notifications"] += 1
        self.engine.on_upstream_bytes(bytes(data), time.monotonic())
