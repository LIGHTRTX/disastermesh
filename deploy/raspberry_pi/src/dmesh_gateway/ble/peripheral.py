"""BLE peripheral (GATT server) role: laptop -> Pi, implemented on BlueZ D-Bus (dbus-next).

Status: IMPLEMENTED BUT NOT HARDWARE-TESTED.

Bleak is a GATT *client* library and cannot host a GATT server, so this module registers
a GATT application and an LE advertisement directly with BlueZ over the system D-Bus:

  /org/dmesh/gw                    org.freedesktop.DBus.ObjectManager
  /org/dmesh/gw/service0           org.bluez.GattService1     (MVE-BLE/1 service UUID)
  /org/dmesh/gw/service0/char0     DATA     notify            gateway -> laptop packets
  /org/dmesh/gw/service0/char1     CONTROL  write, write-without-response  laptop -> gateway
  /org/dmesh/gw/service0/char2     STATUS   read              JSON health summary (truncated to MTU)
  /org/dmesh/gw/adv0               org.bluez.LEAdvertisement1 (service UUID only; the 128-bit
                                   UUID + a name would exceed 31 bytes of legacy adv data)

The laptop is "connected" from StartNotify on DATA until StopNotify (BlueZ calls
StopNotify when the central disconnects).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from dmesh_core import constants as C

log = logging.getLogger("dmesh.ble.peripheral")

APP = "/org/dmesh/gw"
SVC = APP + "/service0"
ADV = APP + "/adv0"


def build(engine, cfg, on_notify_state):
    """Create the D-Bus interface objects. Imported lazily so tests run without dbus-next."""
    from dbus_next import PropertyAccess, Variant
    from dbus_next.service import ServiceInterface, dbus_property, method

    class Characteristic(ServiceInterface):
        def __init__(self, path, uuid, flags):
            super().__init__("org.bluez.GattCharacteristic1")
            self.path, self._uuid, self._flags = path, uuid, flags
            self._value = b""
            self.notifying = False

        @dbus_property(access=PropertyAccess.READ)
        def UUID(self) -> "s":  # noqa: N802,F821
            return self._uuid

        @dbus_property(access=PropertyAccess.READ)
        def Service(self) -> "o":  # noqa: N802,F821
            return SVC

        @dbus_property(access=PropertyAccess.READ)
        def Flags(self) -> "as":  # noqa: N802,F722
            return self._flags

        @dbus_property(access=PropertyAccess.READ)
        def Value(self) -> "ay":  # noqa: N802,F821
            return self._value

        @method()
        def ReadValue(self, options: "a{sv}") -> "ay":  # noqa: N802,F722,F821
            if self._uuid == C.STATUS_CHAR_UUID:
                h = engine.health()
                summary = {"up": h["upstream_connected"], "down": h["downstream_connected"],
                           "buffered": h["store"]["items"], "invalid": h["rx_invalid"]}
                return json.dumps(summary, separators=(",", ":")).encode()[:180]
            return self._value

        @method()
        def WriteValue(self, value: "ay", options: "a{sv}"):  # noqa: N802,F722,F821
            if self._uuid != C.CONTROL_CHAR_UUID:
                return
            mtu = options.get("mtu")
            if mtu is not None:
                engine.set_downstream_mtu(int(mtu.value))
            engine.on_downstream_bytes(bytes(value), time.monotonic())

        @method()
        def StartNotify(self):  # noqa: N802
            if self.notifying:
                return
            self.notifying = True
            on_notify_state(True)

        @method()
        def StopNotify(self):  # noqa: N802
            if not self.notifying:
                return
            self.notifying = False
            on_notify_state(False)

        def notify(self, value: bytes):
            self._value = value
            self.emit_properties_changed({"Value": value})

        def props(self):
            return {"org.bluez.GattCharacteristic1": {
                "UUID": Variant("s", self._uuid), "Service": Variant("o", SVC),
                "Flags": Variant("as", self._flags)}}

    class Service(ServiceInterface):
        def __init__(self, chars):
            super().__init__("org.bluez.GattService1")
            self.chars = chars

        @dbus_property(access=PropertyAccess.READ)
        def UUID(self) -> "s":  # noqa: N802,F821
            return C.SERVICE_UUID

        @dbus_property(access=PropertyAccess.READ)
        def Primary(self) -> "b":  # noqa: N802,F821
            return True

        def props(self):
            return {"org.bluez.GattService1": {"UUID": Variant("s", C.SERVICE_UUID),
                                               "Primary": Variant("b", True)}}

    class Application(ServiceInterface):
        def __init__(self, service):
            super().__init__("org.freedesktop.DBus.ObjectManager")
            self.service = service

        @method()
        def GetManagedObjects(self) -> "a{oa{sa{sv}}}":  # noqa: N802,F722
            objs = {SVC: self.service.props()}
            for ch in self.service.chars:
                objs[ch.path] = ch.props()
            return objs

    class Advertisement(ServiceInterface):
        def __init__(self):
            super().__init__("org.bluez.LEAdvertisement1")

        @dbus_property(access=PropertyAccess.READ)
        def Type(self) -> "s":  # noqa: N802,F821
            return "peripheral"

        @dbus_property(access=PropertyAccess.READ)
        def ServiceUUIDs(self) -> "as":  # noqa: N802,F722
            return [C.SERVICE_UUID]

        @method()
        def Release(self):  # noqa: N802
            log.info("advertisement released by BlueZ")

    data = Characteristic(SVC + "/char0", C.DATA_CHAR_UUID, ["notify"])
    ctrl = Characteristic(SVC + "/char1", C.CONTROL_CHAR_UUID, ["write", "write-without-response"])
    status = Characteristic(SVC + "/char2", C.STATUS_CHAR_UUID, ["read"])
    svc = Service([data, ctrl, status])
    return Application(svc), svc, [data, ctrl, status], Advertisement()


class LaptopLink:
    def __init__(self, engine, cfg: dict, stop: asyncio.Event):
        self.engine = engine
        self.cfg = cfg["ble"]
        self.stop = stop
        self.bus = None
        self.data_char = None
        self.notifying = asyncio.Event()
        self.interval = int(self.cfg["downstream_packet_interval_ms"]) / 1000.0
        self.stats = {"notifications": 0, "sessions": 0}

    def _state(self, on: bool):
        if on:
            self.stats["sessions"] += 1
            self.engine.downstream_connection(True, int(self.cfg["assumed_downstream_mtu"]))
            self.notifying.set()
            log.info("laptop subscribed (assumed MTU %s until HELLO)", self.cfg["assumed_downstream_mtu"])
        else:
            self.engine.downstream_connection(False)
            self.notifying.clear()
            log.warning("laptop unsubscribed/disconnected; buffering continues")

    async def register(self):
        from dbus_next import BusType, Variant
        from dbus_next.aio import MessageBus

        adapter_path = "/org/bluez/" + self.cfg["adapter_downstream"]
        self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        app, svc, chars, adv = build(self.engine, {"ble": self.cfg}, self._state)
        self.data_char = chars[0]
        self.bus.export(APP, app)
        self.bus.export(SVC, svc)
        for ch in chars:
            self.bus.export(ch.path, ch)
        self.bus.export(ADV, adv)
        intro = await self.bus.introspect("org.bluez", adapter_path)
        obj = self.bus.get_proxy_object("org.bluez", adapter_path, intro)
        props = obj.get_interface("org.freedesktop.DBus.Properties")
        await props.call_set("org.bluez.Adapter1", "Powered", Variant("b", True))
        await obj.get_interface("org.bluez.GattManager1").call_register_application(APP, {})
        await obj.get_interface("org.bluez.LEAdvertisingManager1").call_register_advertisement(ADV, {})
        log.info("GATT service and advertisement registered on %s", adapter_path)

    async def pump(self):
        """Forward buffered units while the laptop is subscribed."""
        while not self.stop.is_set():
            if not self.notifying.is_set():
                try:
                    await asyncio.wait_for(self.notifying.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
            raw = self.engine.next_downstream(time.monotonic())
            if raw is None:
                await asyncio.sleep(0.01)
                continue
            self.data_char.notify(raw)
            self.stats["notifications"] += 1
            await asyncio.sleep(self.interval)

    async def close(self):
        if self.bus:
            self.bus.disconnect()
