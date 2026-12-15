"""Discrete-time network simulator for camera -> gateway -> laptop over SIMULATED BLE links.

All protocol logic is the production code from dmesh_core; only the radio is modelled.
Link model per direction: serialisation rate (bytes/s), fixed latency, i.i.d. loss,
duplication, reordering (extra random delay), and an up/down state. A sender may only
push a packet when the link is idle (like a BLE notification queue with depth 1), so a
slow link applies back-pressure instead of an unbounded hidden queue.

Throughput figures produced here are SIMULATED, not measured on hardware.
"""
from __future__ import annotations

import heapq
import random
from dataclasses import dataclass, field

from simulation import _paths  # noqa: F401
from dmesh_core.camera_sim import SimCamera
from dmesh_core.gateway import GatewayConfig, GatewayEngine
from dmesh_core.receiver import ReceiverEngine
from dmesh_core.store import StoreForwardQueue


@dataclass
class LinkParams:
    bytes_per_s: float = 20_000.0
    latency_s: float = 0.01
    loss: float = 0.0
    dup: float = 0.0
    reorder: float = 0.0
    reorder_delay_s: float = 0.05


@dataclass
class SimLink:
    name: str
    p: LinkParams
    rng: random.Random
    up: bool = True
    busy_until: float = 0.0
    q: list = field(default_factory=list)
    counter: int = 0
    stats: dict = field(default_factory=lambda: {"sent": 0, "lost": 0, "dup": 0, "delivered": 0,
                                                 "bytes": 0, "dropped_down": 0})

    def idle(self, now):
        return self.up and now >= self.busy_until

    def send(self, raw: bytes, now: float):
        self.stats["sent"] += 1
        self.stats["bytes"] += len(raw)
        self.busy_until = now + len(raw) / self.p.bytes_per_s
        if self.rng.random() < self.p.loss:
            self.stats["lost"] += 1
            return
        copies = 2 if self.rng.random() < self.p.dup else 1
        if copies == 2:
            self.stats["dup"] += 1
        for _ in range(copies):
            t = self.busy_until + self.p.latency_s
            if self.rng.random() < self.p.reorder:
                t += self.rng.random() * self.p.reorder_delay_s
            self.counter += 1
            heapq.heappush(self.q, (t, self.counter, raw))

    def inject(self, raw: bytes, now: float):
        """Deliver arbitrary bytes (used for malformed-packet tests)."""
        self.counter += 1
        heapq.heappush(self.q, (now, self.counter, raw))

    def due(self, now):
        out = []
        while self.q and self.q[0][0] <= now:
            out.append(heapq.heappop(self.q)[2])
        if not self.up:  # radio dropped: anything in the air is gone
            self.stats["dropped_down"] += len(out)
            return []
        self.stats["delivered"] += len(out)
        return out

    def set_up(self, up: bool):
        self.up = up
        if not up:
            self.stats["dropped_down"] += len(self.q)
            self.q.clear()


class Simulation:
    """camera --up--> gateway --down--> laptop, plus reverse control links."""

    def __init__(self, *, seed: int = 1, cam_link: LinkParams | None = None,
                 lap_link: LinkParams | None = None, camera: SimCamera | None = None,
                 store: StoreForwardQueue | None = None, gw_cfg: GatewayConfig | None = None,
                 receiver: ReceiverEngine | None = None, fps: float = 1.0, mtu_up: int = 247,
                 mtu_down: int = 247, dt: float = 0.002):
        rng = random.Random(seed)
        self.t = 0.0
        self.dt = dt
        self.clock = lambda: 1_700_000_000.0 + self.t  # wall clock for store expiry
        cam_link = cam_link or LinkParams()
        lap_link = lap_link or LinkParams()
        self.cam = camera if camera is not None else SimCamera(payload_size=mtu_up - 27)
        self.store = store if store is not None else StoreForwardQueue(clock=self.clock)
        if store is not None:
            store.clock = self.clock
        self.gw = GatewayEngine(self.store, gw_cfg, clock=self.clock)
        self.rx = receiver if receiver is not None else ReceiverEngine(clock=self.clock)
        self.rx.clock = self.clock
        self.up = SimLink("cam->gw", cam_link, rng)
        self.up_ctl = SimLink("gw->cam", LinkParams(cam_link.bytes_per_s, cam_link.latency_s,
                                                    cam_link.loss), rng)
        self.down = SimLink("gw->lap", lap_link, rng)
        self.down_ctl = SimLink("lap->gw", LinkParams(lap_link.bytes_per_s, lap_link.latency_s,
                                                      lap_link.loss), rng)
        self.fps = fps
        self.mtu_down = mtu_down
        self.next_capture = 0.0
        self.capturing = True
        self.next_tick = 0.0
        self.gw.upstream_connection(True)
        self.gw.downstream_connection(True, mtu_down)

    # ---------------------------------------------------------------- control
    def set_camera_link(self, up: bool):
        self.up.set_up(up)
        self.up_ctl.set_up(up)
        self.gw.upstream_connection(up)
        if not up:
            self.cam.sender.reset_link()

    def set_laptop_link(self, up: bool):
        self.down.set_up(up)
        self.down_ctl.set_up(up)
        self.gw.downstream_connection(up, self.mtu_down)
        self.rx.link_reset()

    def step(self):
        t = self.t
        # deliveries
        for raw in self.up.due(t):
            self.gw.on_upstream_bytes(raw, t)
        for raw in self.up_ctl.due(t):
            self.cam.on_control_bytes(raw, t)
        for raw in self.down.due(t):
            self.rx.on_bytes(raw, t)
        for raw in self.down_ctl.due(t):
            self.gw.on_downstream_bytes(raw, t)
        # camera
        if self.capturing and self.fps > 0 and t >= self.next_capture:
            self.cam.capture(t)
            self.next_capture = t + 1.0 / self.fps
        if self.up.idle(t):
            raw = self.cam.next_packet(t)
            if raw:
                self.up.send(raw, t)
        # control traffic
        while self.up_ctl.idle(t):
            raw = self.gw.pop_upstream()
            if raw is None:
                break
            self.up_ctl.send(raw, t)
        if not self.up_ctl.up:
            self.gw.up_out.clear()
        if self.down.idle(t):
            raw = self.gw.next_downstream(t)
            if raw:
                self.down.send(raw, t)
        while self.down_ctl.idle(t):
            raw = self.rx.pop_outgoing()
            if raw is None:
                break
            self.down_ctl.send(raw, t)
        if not self.down_ctl.up:
            self.rx.out.clear()
        if t >= self.next_tick:
            self.cam.tick(t)
            self.gw.tick(t)
            self.rx.tick(t)
            self.next_tick = t + 0.05
        self.t = round(t + self.dt, 9)

    def run(self, seconds: float, until=None):
        end = self.t + seconds
        while self.t < end:
            self.step()
            if until is not None and until(self):
                return True
        return False

    def report(self) -> dict:
        return {"sim_time_s": round(self.t, 3), "classification": "SIMULATED",
                "links": {l.name: dict(l.stats) for l in (self.up, self.up_ctl, self.down,
                                                          self.down_ctl)},
                "camera": {"captured": self.cam.captured, "dropped_captures": self.cam.dropped_captures,
                           "sender": dict(self.cam.sender.stats)},
                "gateway": self.gw.health(), "receiver": self.rx.health()}
