"""Required simulation scenarios S01-S20. All results are SIMULATED (no radio hardware).

Each scenario returns {"id", "title", "passed", "checks": [...], "details": {...}}.
A scenario passes only if every named check passes. Run all with:
    python simulation/run_scenarios.py
"""
from __future__ import annotations

import math
import os
import random
import tempfile

import numpy as np

from simulation import _paths  # noqa: F401
from dmesh_core import bitplane
from dmesh_core import constants as C
from dmesh_core.camera_sim import SimCamera, jpeg_unit
from dmesh_core.gateway import GatewayConfig
from dmesh_core.latent import LinearBlockCodec
from dmesh_core.link import (Reassembler, SenderConfig, fragment_unit)
from dmesh_core.metrics import psnr
from dmesh_core.packet import Packet, TelemetryRecord, Unit, crc16_ccitt, decode_packet
from dmesh_core.receiver import (DETERMINISTIC_PARTIAL, DETERMINISTIC_RECONSTRUCTION,
                                 ORIGINAL_RECEIVED, ReceiverEngine)
from dmesh_core.store import StoreConfig, StoreForwardQueue
from dmesh_core.synthetic import scene, sequence
from dmesh_core.temporal import TemporalEncoder
from simulation.network.netsim import LinkParams, Simulation

SCENARIOS = {}


def scenario(sid, title):
    def deco(fn):
        SCENARIOS[sid] = (title, fn)
        return fn
    return deco


class Checks:
    def __init__(self):
        self.items = []

    def __call__(self, name, cond, info=None):
        self.items.append({"check": name, "passed": bool(cond), "info": info})
        return bool(cond)

    @property
    def ok(self):
        return bool(self.items) and all(i["passed"] for i in self.items)


def _exact_frames(sim: Simulation):
    """Count delivered frames whose unit bytes equal what the camera produced."""
    good = bad = 0
    for (_node, _session, _stream, frame), rec in sim.rx.frames.items():
        src = sim.cam.history.get((frame, 0))
        if src is None:
            continue
        if rec.raw_unit == src:
            good += 1
        else:
            bad += 1
    return good, bad


# --------------------------------------------------------------------------------
@scenario("S01", "A JPEG frame is transmitted successfully")
def s01():
    c = Checks()
    sim = Simulation(fps=1.0, seed=1)
    sim.run(5)
    good, bad = _exact_frames(sim)
    c("frames delivered", good >= 3, good)
    c("delivered bytes identical to camera output", bad == 0, bad)
    c("labelled ORIGINAL_RECEIVED", all(r.provenance == ORIGINAL_RECEIVED for r in sim.rx.frames.values()))
    c("camera received hop ACKs", sim.cam.sender.stats["acked"] >= 3, sim.cam.sender.stats["acked"])
    return c, sim.report()


@scenario("S02", "A JPEG is fragmented into BLE-compatible packets")
def s02():
    c = Checks()
    img, _ = scene(0)
    data = jpeg_unit(img, 1).encode()
    for mtu in (64, 185, 247, 512):
        ps = 247 - 27 if mtu == 247 else min(mtu - 27, C.MAX_PAYLOAD)
        pkts = fragment_unit(data, payload_size=ps, node_id=1, session_id=1, stream_id=0,
                             frame_id=1, layer=0, priority=2)
        enc = [p.encode() for p in pkts]
        c(f"mtu {mtu}: fragment count", len(pkts) == math.ceil(len(data) / ps), len(pkts))
        c(f"mtu {mtu}: every packet fits one ATT notification", max(map(len, enc)) <= mtu - 3,
          max(map(len, enc)))
        r = Reassembler()
        ev = None
        for raw in enc:
            ev = r.add(decode_packet(raw), 0.0)
        c(f"mtu {mtu}: reassembled bytes identical", ev.kind == "complete" and ev.obj.data == data)
    return c, {"unit_bytes": len(data)}


@scenario("S03", "Packets arrive out of order")
def s03():
    c = Checks()
    sim = Simulation(fps=1.0, seed=3, cam_link=LinkParams(reorder=0.5, reorder_delay_s=0.08),
                     lap_link=LinkParams(reorder=0.5, reorder_delay_s=0.08))
    sim.run(8)
    good, bad = _exact_frames(sim)
    c("frames delivered despite reordering", good >= 5, good)
    c("no corrupted frames", bad == 0, bad)
    return c, sim.report()


@scenario("S04", "Packets are lost")
def s04():
    c = Checks()
    sim = Simulation(fps=0.5, seed=4, cam_link=LinkParams(loss=0.10), lap_link=LinkParams(loss=0.10))
    sim.run(20)
    good, bad = _exact_frames(sim)
    rep = sim.report()
    c("losses occurred", rep["links"]["cam->gw"]["lost"] > 0, rep["links"]["cam->gw"]["lost"])
    c("NACK/retransmission used", sim.cam.sender.stats["retransmitted"] > 0,
      sim.cam.sender.stats["retransmitted"])
    c("frames recovered", good >= 0.8 * (sim.cam.captured - 1), (good, sim.cam.captured))
    c("no corrupted frames", bad == 0, bad)
    return c, rep


@scenario("S05", "Duplicate packets arrive")
def s05():
    c = Checks()
    sim = Simulation(fps=1.0, seed=5, cam_link=LinkParams(dup=0.3), lap_link=LinkParams(dup=0.3))
    sim.run(8)
    good, bad = _exact_frames(sim)
    rep = sim.report()
    c("duplicates were injected", rep["links"]["cam->gw"]["dup"] > 0)
    c("duplicates detected at gateway", rep["gateway"]["rx_duplicate_seq"] > 0,
      rep["gateway"]["rx_duplicate_seq"])
    c("each frame delivered once and intact", bad == 0 and good == len(sim.rx.frames), (good, bad))
    return c, rep


def _disconnect_sim(seed=6):
    sim = Simulation(fps=1.0, seed=seed)
    sim.run(3)
    delivered_before = len(sim.rx.frames)
    sim.set_laptop_link(False)
    acked_before = sim.cam.sender.stats["acked"]
    sim.run(8)
    return sim, delivered_before, acked_before


@scenario("S06", "Laptop disconnects while Pi continues receiving")
def s06():
    c = Checks()
    sim, before, acked_before = _disconnect_sim()
    c("no deliveries while laptop is down", len(sim.rx.frames) == before)
    c("gateway kept receiving and ACKing camera", sim.cam.sender.stats["acked"] - acked_before >= 6,
      sim.cam.sender.stats["acked"] - acked_before)
    c("units buffered in store", len(sim.store) >= 6, len(sim.store))
    return c, sim.report()


@scenario("S07", "Laptop reconnects and receives buffered information")
def s07():
    c = Checks()
    sim, before, _ = _disconnect_sim()
    buffered = len(sim.store)
    order = []
    sim.rx.on_frame = lambda rec: order.append(rec.key[3])
    sim.set_laptop_link(True)
    sim.capturing = False
    sim.run(15)
    good, bad = _exact_frames(sim)
    c("buffer drained", len(sim.store) == 0, len(sim.store))
    c("all buffered units delivered", len(order) >= buffered, (len(order), buffered))
    c("same-priority units delivered oldest first", order == sorted(order), order)
    c("no corruption", bad == 0)
    return c, sim.report()


@scenario("S08", "Refinement arrives after the base frame")
def s08():
    c = Checks()
    cam = SimCamera(mode="bitplane", payload_size=220, base_bits=4,
                    frame_source=lambda i: scene(i, 160, 120)[0])
    seen = []
    rx = ReceiverEngine(on_frame=lambda r: seen.append((r.key[3], r.provenance, r.status)))
    sim = Simulation(fps=0.5, seed=8, camera=cam, receiver=rx,
                     cam_link=LinkParams(bytes_per_s=30000), lap_link=LinkParams(bytes_per_s=30000))
    sim.run(12)
    fid = 1
    states = [s for s in seen if s[0] == fid]
    src = scene(0, 160, 120)[0]
    final = sim.rx.frames.get((cam.node_id, cam.session_id, 0, fid))
    c("base delivered first as DETERMINISTIC_PARTIAL", states and states[0][1] == DETERMINISTIC_PARTIAL, states)
    c("refinement applied afterwards -> ORIGINAL_RECEIVED", final is not None and
      final.provenance == ORIGINAL_RECEIVED, states)
    c("exact reconstruction", final is not None and np.array_equal(final.image, src))
    return c, {"events": seen}


@scenario("S09", "Refinement arrives with the wrong frame ID")
def s09():
    c = Checks()
    a, _ = scene(0, 64, 48)
    b, _ = scene(5, 64, 48, seed=99)
    rx = ReceiverEngine()
    node, sess = 0x10, 9

    def send(unit, frame, layer, now):
        for p in fragment_unit(unit.encode(), payload_size=200, node_id=node, session_id=sess,
                               stream_id=0, frame_id=frame, layer=layer, priority=2):
            p.seq = send.seq
            send.seq += 1
            rx.on_bytes(p.encode(), now)
    send.seq = 0
    ba, bb = bitplane.encode_base(a, 1), bitplane.encode_base(b, 2)
    send(ba, 1, 0, 0.0)
    send(bb, 2, 0, 0.1)
    ra = bitplane.encode_refine(a, 1, ba)
    send(ra, 2, 1, 0.2)  # refinement for frame 1 sent with frame id 2
    rec2 = rx.frames[(node, sess, 0, 2)]
    c("mismatched refinement rejected", rx.stats["refine_rejected"] >= 1, rx.stats)
    c("frame 2 untouched (still partial)", rec2.provenance == DETERMINISTIC_PARTIAL)
    # same frame id but built against a different base (CRC association)
    rb_wrong = bitplane.encode_refine(b, 1, bb)
    rb_wrong.ref_frame_id = 1
    send(rb_wrong, 1, 1, 0.3)
    c("refinement for a different base (CRC) rejected", rx.stats["refine_rejected"] >= 2)
    c("frame 1 still partial", rx.frames[(node, sess, 0, 1)].provenance == DETERMINISTIC_PARTIAL)
    send(ra, 1, 1, 0.4)
    c("correct refinement still accepted", rx.frames[(node, sess, 0, 1)].provenance == ORIGINAL_RECEIVED
      and np.array_equal(rx.frames[(node, sess, 0, 1)].image, a))
    return c, rx.stats


def _feed_units(rx, units, node=0x10, sess=3, start_seq=0, now=0.0):
    seq = start_seq
    for frame, unit in units:
        for p in fragment_unit(unit.encode() if isinstance(unit, Unit) else unit, payload_size=200,
                               node_id=node, session_id=sess, stream_id=0, frame_id=frame,
                               layer=0, priority=2):
            p.seq = seq & 0xFFFF
            seq += 1
            rx.on_bytes(p.encode(), now)
    return seq


@scenario("S10", "A temporal reference frame is lost")
def s10():
    c = Checks()
    frames = [f for f, _ in sequence(6, width=96, height=64)]
    enc = TemporalEncoder(gop=50, q=2)
    units = [(i + 1, enc.encode(f, i + 1)[0]) for i, f in enumerate(frames)]
    rx = ReceiverEngine()
    seq = _feed_units(rx, units[:2])
    seq = _feed_units(rx, units[3:4], start_seq=seq)  # frame 3 (ref of 4) lost
    rec = rx.frames[(0x10, 3, 0, 4)]
    out = [decode_packet(rx.pop_outgoing()) for _ in range(len(rx.out))]
    c("delta with missing reference not displayed", rec.image is None and rec.status == "reference_missing")
    c("keyframe requested", any(p.type == C.PT_KEYFRAME_REQUEST for p in out))
    enc.request_keyframe()
    k_unit, _ = enc.encode(frames[4], 5)
    d_unit, _ = enc.encode(frames[5], 6)
    _feed_units(rx, [(5, k_unit), (6, d_unit)], start_seq=seq)
    c("recovered with new keyframe", rx.frames[(0x10, 3, 0, 6)].image is not None)
    c("recovered frame matches encoder reconstruction (no drift)",
      psnr(rx.frames[(0x10, 3, 0, 6)].image, frames[5]) > 35, psnr(rx.frames[(0x10, 3, 0, 6)].image, frames[5]))
    # end-to-end path: keyframe request travels laptop -> gateway -> camera
    cam = SimCamera(mode="temporal", frame_source=lambda i: frames[i % 6])
    sim = Simulation(fps=2, seed=10, camera=cam)
    sim.run(3)
    sim.rx.temporal.refs.clear()  # simulate loss of decoder state
    sim.run(4)
    c("camera received relayed keyframe request",
      any(k == "keyframe_request" for k, _ in cam.control_log), cam.control_log)
    last = list(sim.rx.frames.values())[-1]
    c("stream decodes again after recovery", last.image is not None, last.status)
    return c, {"rx": rx.stats}


@scenario("S11", "BLE throughput drops below the input bitrate")
def s11():
    c = Checks()
    cam = SimCamera(sender_cfg=SenderConfig(max_objects=6, max_bytes=200_000))
    sim = Simulation(fps=4.0, seed=11, camera=cam, cam_link=LinkParams(bytes_per_s=3000))
    peak = 0
    for _ in range(20):
        sim.run(1)
        peak = max(peak, len(cam.sender.objects))
    c("camera skipped captures (adaptive frame rate)", cam.dropped_captures > 0, cam.dropped_captures)
    c("camera queue bounded", peak <= 6, peak)
    c("frames still delivered", len(sim.rx.frames) >= 1, len(sim.rx.frames))
    return c, sim.report()


@scenario("S12", "Gateway queue reaches its configured limit")
def s12():
    c = Checks()
    store = StoreForwardQueue(StoreConfig(max_items=5, max_bytes=10 ** 7))
    sim = Simulation(fps=2.0, seed=12, store=store)
    sim.set_laptop_link(False)
    sim.run(10)
    c("store never exceeds limit", len(store) <= 5, len(store))
    c("overflow handled by eviction", store.stats["evicted"] > 0, store.stats)
    stored_ids = [e["key"][3] for e in sim.gw.events if e["event"] == "unit_stored"]
    kept = sorted(k[3] for k in store.items)
    c("oldest evicted first; most recent 5 retained", kept == sorted(stored_ids[-5:]),
      (kept, stored_ids[-5:]))
    # priority: a CRITICAL item survives a flood of LOW items
    s2 = StoreForwardQueue(StoreConfig(max_items=3))
    s2.put((1, 1, 0, 1, 0), "unit", C.PRIO_CRITICAL, b"x")
    for i in range(10):
        s2.put((1, 1, 0, 100 + i, 0), "unit", C.PRIO_LOW, b"y")
    c("critical item never evicted by low-priority flood", (1, 1, 0, 1, 0) in s2)
    return c, store.snapshot()


@scenario("S13", "System restarts after a simulated crash")
def s13():
    c = Checks()
    with tempfile.TemporaryDirectory() as d:
        db = os.path.join(d, "gw.sqlite")
        store = StoreForwardQueue(db_path=db)
        sim = Simulation(fps=1.0, seed=13, store=store)
        sim.set_laptop_link(False)
        sim.run(6)
        n = len(store)
        keys = set(store.items)
        store.close()  # "crash": process state is gone
        # Restart with a clock continuing from the crash time (Simulation owns the clock).
        store2 = StoreForwardQueue(db_path=db, clock=lambda: sim.clock())
        c("buffered units restored from disk", set(store2.items) == keys and n > 0, n)
        sim2 = Simulation(fps=0.0, seed=14, store=store2)
        sim2.run(10)
        delivered = {k[:4] for k in sim2.rx.frames}
        c("restored units delivered after restart", {k[:4] for k in keys} <= delivered,
          (len(delivered), n))
        c("store empty after delivery", len(store2) == 0)
        store2.close()
    return c, {"restored": n}


@scenario("S14", "Decoder receives incomplete visual information")
def s14():
    c = Checks()
    frames = [f for f, _ in sequence(8, width=96, height=64)]
    codec = LinearBlockCodec.fit(frames[:6], k_max=48)
    u = codec.encode(frames[7], 1, k=32)
    full = codec.decode(u)
    part = codec.decode(u, keep_components=8)
    p_full, p_part = psnr(frames[7], full), psnr(frames[7], part)
    c("truncated latent decodes deterministically", part.shape == frames[7].shape)
    c("incomplete latents yield lower fidelity", p_part < p_full, (p_part, p_full))
    rx = ReceiverEngine(latent_codec=codec)
    _feed_units(rx, [(1, u)])
    rec = rx.frames[(0x10, 3, 0, 1)]
    c("learned decode labelled DETERMINISTIC_RECONSTRUCTION, never ORIGINAL",
      rec.provenance == DETERMINISTIC_RECONSTRUCTION)
    base = bitplane.encode_base(frames[0], 2, base_bits=3)
    _feed_units(rx, [(2, base)], start_seq=100)
    c("MSB-only frame labelled DETERMINISTIC_PARTIAL", rx.frames[(0x10, 3, 0, 2)].provenance ==
      DETERMINISTIC_PARTIAL)
    rx2 = ReceiverEngine()  # no model loaded -> must refuse rather than guess
    _feed_units(rx2, [(1, u)])
    c("receiver without model refuses latent unit", (0x10, 3, 0, 1) not in rx2.frames,
      rx2.stats["invalid_reasons"])
    return c, {"psnr_full_k32": p_full, "psnr_k8_only": p_part,
               "note": "learned LINEAR (PCA) decoder; no neural decoder implemented"}


@scenario("S15", "Arduino telemetry arrives during image transmission")
def s15():
    c = Checks()
    sim = Simulation(fps=1.0, seed=15)
    n = 0
    for i in range(80):
        sim.run(0.1)
        sim.gw.ingest_telemetry(TelemetryRecord(1, 0, i, i * 100, (0, 0, 1000), (1, 2, 3), 2500),
                                int(sim.t * 1000))
        n += 1
    sim.run(3)
    c("all telemetry delivered", len(sim.rx.telemetry) == n, (len(sim.rx.telemetry), n))
    c("images delivered concurrently", len(sim.rx.frames) >= 6, len(sim.rx.frames))
    c("telemetry not reported as position", all("not a position" in t["note"] for t in sim.rx.telemetry))
    return c, sim.report()


@scenario("S16", "ESP32-CAM disconnects and reconnects")
def s16():
    c = Checks()
    sim = Simulation(fps=1.0, seed=16, cam_link=LinkParams(bytes_per_s=8000))
    sim.run(2.3)  # mid-transfer
    sim.set_camera_link(False)
    sim.run(3)
    sim.set_camera_link(True)
    sim.run(10)
    good, bad = _exact_frames(sim)
    c("transfer resumes after reconnect", good >= 5, good)
    c("no corrupted frames", bad == 0, bad)
    old_session = sim.cam.session_id
    sim.cam.reboot()
    sim.set_camera_link(False)
    sim.set_camera_link(True)
    sim.run(5)
    sessions = {k[1] for k in sim.rx.frames}
    c("reboot gets a new session id; frames from both sessions kept apart",
      old_session in sessions and sim.cam.session_id in sessions, sessions)
    return c, sim.report()


@scenario("S17", "A malformed packet is received")
def s17():
    c = Checks()
    sim = Simulation(fps=1.0, seed=17)
    rnd = random.Random(17)
    for _ in range(50):
        sim.up.inject(bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 300))), sim.t)
        sim.down.inject(bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 300))), sim.t)
    good_pkt = bytearray(Packet(type=C.PT_DATA, node_id=0x10, frag_count=2, payload=b"z" * 30).encode())
    good_pkt[25] ^= 0xFF  # corrupt payload -> CRC failure
    sim.up.inject(bytes(good_pkt), sim.t)
    # length field lies (claims huge payload)
    lie = bytearray(Packet(type=C.PT_DATA, payload=b"abc").encode())
    lie[20:22] = (60000).to_bytes(2, "little")
    sim.up.inject(bytes(lie), sim.t)
    sim.run(6)
    good, bad = _exact_frames(sim)
    c("gateway rejected malformed packets", sim.gw.stats["rx_invalid"] >= 50, sim.gw.stats["invalid_reasons"])
    c("receiver rejected malformed packets", sim.rx.stats["invalid"] >= 50)
    c("normal traffic unaffected", good >= 4 and bad == 0, (good, bad))
    return c, {"gateway_invalid": sim.gw.stats["invalid_reasons"],
               "receiver_invalid": sim.rx.stats["invalid_reasons"]}


@scenario("S18", "An invalid protocol version is received")
def s18():
    c = Checks()
    sim = Simulation(fps=0.0, seed=18)
    p = bytearray(Packet(type=C.PT_DATA, payload=b"x").encode())
    p[1] = 2
    p[-2:] = crc16_ccitt(bytes(p[:-2])).to_bytes(2, "little")
    sim.up.inject(bytes(p), 0.0)
    sim.down.inject(bytes(p), 0.0)
    sim.run(0.1)
    c("gateway reports BAD_VERSION", sim.gw.stats["invalid_reasons"].get("BAD_VERSION") == 1)
    c("receiver reports BAD_VERSION", sim.rx.stats["invalid_reasons"].get("BAD_VERSION") == 1)
    c("nothing reassembled", sim.gw.reasm.stats["fragments"] == 0)
    return c, {}


@scenario("S19", "A frame expires before completion")
def s19():
    c = Checks()
    from dmesh_core.link import ReassemblerConfig
    gw_cfg = GatewayConfig(reassembly=ReassemblerConfig(expiry_s=2.0))
    sim = Simulation(fps=0.0, seed=19, gw_cfg=gw_cfg, cam_link=LinkParams(bytes_per_s=4000))
    sim.cam.capture(0.0)
    sim.run(0.5)  # partially delivered
    partial_before = len(sim.gw.reasm.partials)
    sim.set_camera_link(False)
    sim.run(4)
    expired = [e for e in sim.gw.events if e["event"] == "partial_expired"]
    c("partial existed", partial_before == 1)
    c("partial expired and was discarded", len(expired) == 1 and not sim.gw.reasm.partials)
    c("nothing incomplete forwarded", len(sim.rx.frames) == 0)
    # store-level expiry of complete-but-undelivered units
    t = [1000.0]
    st = StoreForwardQueue(StoreConfig(ttl_s_by_priority={2: 5.0}), clock=lambda: t[0])
    st.put((1, 1, 0, 1, 0), "unit", 2, b"x")
    t[0] += 6
    c("undelivered buffered unit expires per TTL", st.expire() == [(1, 1, 0, 1, 0)])
    return c, {"events": expired}


@scenario("S20", "Receiver recovers after a corrupted keyframe")
def s20():
    c = Checks()
    frames = [f for f, _ in sequence(5, width=96, height=64)]
    enc = TemporalEncoder(gop=50, q=2)
    k_unit, _ = enc.encode(frames[0], 1)
    d_unit, _ = enc.encode(frames[1], 2)
    raw = bytearray(k_unit.encode())
    raw[40] ^= 0xFF  # corrupt the body; packet CRCs will be recomputed so transport accepts it
    rx = ReceiverEngine()
    seq = _feed_units(rx, [(1, bytes(raw))])
    out = [decode_packet(rx.pop_outgoing()) for _ in range(len(rx.out))]
    c("corrupted keyframe rejected by unit CRC", rx.stats["invalid_reasons"].get("UNIT_BAD_CRC") == 1)
    c("corrupted keyframe not ACKed (sender will retransmit)", not any(p.type == C.PT_ACK for p in out))
    seq = _feed_units(rx, [(2, d_unit)], start_seq=seq)
    c("dependent delta not displayed", rx.frames[(0x10, 3, 0, 2)].image is None)
    enc.request_keyframe()
    k2, _ = enc.encode(frames[2], 3)
    d2, _ = enc.encode(frames[3], 4)
    _feed_units(rx, [(3, k2), (4, d2)], start_seq=seq)
    c("recovered after fresh keyframe", rx.frames[(0x10, 3, 0, 4)].image is not None and
      psnr(rx.frames[(0x10, 3, 0, 4)].image, frames[3]) > 35)
    return c, rx.stats


def run(sid):
    title, fn = SCENARIOS[sid]
    try:
        checks, details = fn()
        return {"id": sid, "title": title, "classification": "SIMULATED", "passed": checks.ok,
                "checks": checks.items, "details": _jsonable(details)}
    except Exception as e:  # a crash is a failure, recorded, never hidden
        import traceback
        return {"id": sid, "title": title, "classification": "SIMULATED", "passed": False,
                "checks": [], "error": f"{type(e).__name__}: {e}",
                "traceback": traceback.format_exc()}


def _jsonable(x):
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_jsonable(v) for v in x]
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        return None if not math.isfinite(float(x)) else float(x)
    return x
