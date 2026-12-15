"""Raspberry Pi gateway application tests (run from repo root or this folder: pytest tests)."""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "src"))

from dmesh_core.telemetry import format_sample  # noqa: E402
from dmesh_gateway import config  # noqa: E402
from dmesh_gateway.__main__ import make_engine  # noqa: E402
from dmesh_gateway.monitoring import health  # noqa: E402


def test_template_valid():
    cfg = config.load(HERE / "config.example.yaml")
    assert cfg["ble"]["adapter_upstream"] == "hci0"
    assert config.ttl_by_priority(cfg)[3] == 3600.0


@pytest.mark.parametrize("bad", [{"ble": {"adapter_downstream": "wlan0"}}, {"store": {"max_items": 0}},
                                 {"nope": 1}, {"serial": {"baud": 12345}}, {"logging": {"level": "LOUD"}}])
def test_invalid_configs(bad):
    with pytest.raises(config.ConfigError):
        config.validate(config._merge(config.DEFAULTS, bad))


def test_paths_resolve_to_deploy_dir():
    assert config.resolve("state/x") == HERE / "state/x"


def test_arduino_reader_feeds_engine():
    import asyncio

    from dmesh_gateway.sensors.arduino_serial import ArduinoReader
    cfg = config.load(None)
    eng = make_engine(cfg, db=False)
    loop = asyncio.new_event_loop()
    r = ArduinoReader(eng, cfg, loop, asyncio.Event())
    lines = (format_sample(1, 10, (0, 0, 1000), (1, 2, 3), 2500, 0) + "garbage\n$DMT,1,bad*0000\n").encode()
    r.handle_lines(r.asm.feed(lines))
    loop.run_until_complete(asyncio.sleep(0))
    loop.close()
    assert eng.stats["telemetry_in"] == 1 and r.asm.stats["errors"] == 1 and r.asm.stats["debug"] == 1


def test_health_states():
    cfg = config.load(None)
    eng = make_engine(cfg, db=False)
    assert health.classify(eng.health()) == health.ISOLATED
    eng.upstream_connection(True)
    assert health.classify(eng.health()) == health.BUFFERING
    eng.downstream_connection(True, 247)
    assert health.classify(eng.health()) == health.OK


def test_bluez_gatt_objects():
    """Exercise the GATT handlers BlueZ would call (dbus-next's @method wrapper drops return values,
    so the original functions are reached through __wrapped__). Real BlueZ is a hardware test."""
    pytest.importorskip("dbus_next")
    import json

    from dmesh_core import constants as C
    from dmesh_core.packet import Packet
    from dbus_next import Variant
    from dmesh_gateway.ble import peripheral
    cfg = config.load(None)
    eng = make_engine(cfg, db=False)
    states = []
    app, svc, (data, ctrl, status), adv = peripheral.build(eng, cfg, states.append)
    objs = type(app).GetManagedObjects.__wrapped__(app)
    assert set(objs) == {peripheral.SVC, data.path, ctrl.path, status.path}
    uuids = {o["org.bluez.GattCharacteristic1"]["UUID"].value: o["org.bluez.GattCharacteristic1"]["Flags"].value
             for p, o in objs.items() if p != peripheral.SVC}
    assert uuids == {C.DATA_CHAR_UUID: ["notify"], C.CONTROL_CHAR_UUID: ["write", "write-without-response"],
                     C.STATUS_CHAR_UUID: ["read"]}
    for iface in (data, ctrl, status, svc, app, adv):
        iface.introspect()  # signatures must be valid D-Bus types
    start = type(data).StartNotify.__wrapped__
    start(data)
    start(data)
    assert states == [True]
    hello = Packet(type=C.PT_CONTROL, payload=bytes([C.CTRL_HELLO_MTU]) + (100).to_bytes(2, "little"))
    type(ctrl).WriteValue.__wrapped__(ctrl, hello.encode(), {"mtu": Variant("q", 185)})
    assert eng.down_payload == 100 - 27  # HELLO from the central wins over BlueZ's option
    st = json.loads(type(status).ReadValue.__wrapped__(status, {}))
    assert st == {"up": False, "down": False, "buffered": 0, "invalid": 0}
