"""Gateway + receiver engines wired directly (no simulator timing)."""
from dmesh_core import constants as C
from dmesh_core import synthetic
from dmesh_core.camera_sim import SimCamera
from dmesh_core.gateway import GatewayEngine
from dmesh_core.packet import Packet, TelemetryRecord, encode_control
from dmesh_core.receiver import ReceiverEngine
from dmesh_core.store import StoreForwardQueue


def pump(cam, gw, rx, now, rounds=2000):
    for _ in range(rounds):
        moved = False
        if (raw := cam.next_packet(now)) is not None:
            gw.on_upstream_bytes(raw, now)
            moved = True
        while (raw := gw.pop_upstream()) is not None:
            cam.on_control_bytes(raw, now)
        if (raw := gw.next_downstream(now)) is not None:
            rx.on_bytes(raw, now)
            moved = True
        while (raw := rx.pop_outgoing()) is not None:
            gw.on_downstream_bytes(raw, now)
        if not moved:
            break


def setup(mode="jpeg"):
    cam = SimCamera(mode=mode, session_id=9, frame_source=lambda i: synthetic.scene(i, 64, 48)[0])
    gw = GatewayEngine(StoreForwardQueue())
    rx = ReceiverEngine()
    gw.upstream_connection(True)
    gw.downstream_connection(True, 247)
    return cam, gw, rx


def test_end_to_end_and_hop_acks():
    cam, gw, rx = setup()
    for i in range(3):
        cam.capture(float(i))
    pump(cam, gw, rx, 1.0)
    assert len(rx.frames) == 3 and not cam.sender.objects and len(gw.store) == 0
    for (_n, _s, _st, f), rec in rx.frames.items():
        assert rec.raw_unit == cam.history[(f, 0)]


def test_hello_mtu_refragments_downstream():
    cam, gw, rx = setup()
    hello = Packet(type=C.PT_CONTROL, payload=encode_control(C.CTRL_HELLO_MTU, 64))
    gw.on_downstream_bytes(hello.encode(), 0)
    assert gw.down_payload == 37
    cam.capture(0.0)
    sizes = []
    for _ in range(500):
        if (raw := cam.next_packet(0)) is not None:
            gw.on_upstream_bytes(raw, 0)
        if (raw := gw.next_downstream(0)) is not None:
            sizes.append(len(raw))
            rx.on_bytes(raw, 0)
        while (raw := rx.pop_outgoing()) is not None:
            gw.on_downstream_bytes(raw, 0)
    assert max(sizes) <= 61 and len(rx.frames) == 1


def test_keyframe_request_and_control_relayed_to_camera():
    cam, gw, rx = setup("temporal")
    kf = Packet(type=C.PT_KEYFRAME_REQUEST, node_id=cam.node_id, session_id=9, frame_id=3)
    ctl = Packet(type=C.PT_CONTROL, node_id=cam.node_id, session_id=9, payload=encode_control(C.CTRL_SET_JPEG_QUALITY, 20), seq=1)
    gw.on_downstream_bytes(kf.encode(), 0)
    gw.on_downstream_bytes(ctl.encode(), 0)
    while (raw := gw.pop_upstream()) is not None:
        cam.on_control_bytes(raw, 0)
    assert [k for k, _ in cam.control_log] == ["keyframe_request", "control"]


def test_telemetry_acked_and_removed():
    cam, gw, rx = setup()
    gw.ingest_telemetry(TelemetryRecord(1, 0, 1, 100, (0, 0, 1000), (0, 0, 0), 2500))
    pump(cam, gw, rx, 0)
    assert len(rx.telemetry) == 1 and len(gw.store) == 0


def test_buffer_survives_downstream_disconnect():
    cam, gw, rx = setup()
    gw.downstream_connection(False)
    cam.capture(0.0)
    pump(cam, gw, rx, 0)
    assert len(gw.store) == 1 and not cam.sender.objects  # stored and ACKed upstream
    gw.downstream_connection(True, 185)
    pump(cam, gw, rx, 1)
    assert len(rx.frames) == 1 and len(gw.store) == 0


def test_invalid_upstream_does_not_disturb():
    cam, gw, rx = setup()
    gw.on_upstream_bytes(b"\x00" * 30, 0)
    gw.on_upstream_bytes(b"", 0)
    assert gw.stats["rx_invalid"] == 2
    cam.capture(0.0)
    pump(cam, gw, rx, 0)
    assert len(rx.frames) == 1
