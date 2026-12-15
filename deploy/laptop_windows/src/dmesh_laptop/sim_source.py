"""SIMULATED camera + gateway feeding the real receiver pipeline in real time.

Production protocol code (SimCamera/ReliableSender, GatewayEngine, ReceiverEngine);
radio links are in-memory with a configurable byte rate and loss. Every number this
produces is SIMULATED and is labelled so in the dashboard.
"""
from __future__ import annotations

import asyncio
import random
import time

from dmesh_core.camera_sim import SimCamera
from dmesh_core.gateway import GatewayEngine
from dmesh_core.packet import TelemetryRecord
from dmesh_core.store import StoreForwardQueue


class SimSource:
    def __init__(self, pipeline, cfg: dict, stop: asyncio.Event):
        s = cfg["sim"]
        self.p = pipeline
        self.stop = stop
        self.fps = float(s["fps"])
        self.rate = float(s["link_bytes_per_s"])
        self.loss = float(s["loss"])
        self.rng = random.Random(1)
        self.cam = SimCamera(mode=s["camera_mode"], payload_size=220)
        self.gw = GatewayEngine(StoreForwardQueue())
        self.gw.upstream_connection(True)
        self.gw.downstream_connection(True, 247)

    def _lossy(self, raw):
        return None if self.rng.random() < self.loss else raw

    async def run(self):
        p = self.p
        p.link.update(connected=True, address="SIMULATED", mtu=247)
        t0 = time.monotonic()
        next_cap = t0
        tel = 0
        budget_up = budget_down = 0.0
        last = t0
        while not self.stop.is_set():
            now = time.monotonic()
            dt, last = now - last, now
            budget_up = min(budget_up + dt * self.rate, 4 * 250)
            budget_down = min(budget_down + dt * self.rate, 4 * 250)
            if now >= next_cap:
                self.cam.capture(now)
                next_cap = now + 1.0 / self.fps
                ax = int(1000 + 30 * self.rng.uniform(-1, 1))
                self.gw.ingest_telemetry(TelemetryRecord(1, 0, tel, int((now - t0) * 1000),
                                                         (int(self.rng.uniform(-20, 20)), 5, ax),
                                                         (int(self.rng.uniform(-50, 50)), 0, 3), 2600))
                tel += 1
            while budget_up > 0:
                raw = self.cam.next_packet(now)
                if raw is None:
                    break
                budget_up -= len(raw)
                if self._lossy(raw):
                    self.gw.on_upstream_bytes(raw, now)
            while (raw := self.gw.pop_upstream()) is not None:
                self.cam.on_control_bytes(raw, now)
            while budget_down > 0:
                raw = self.gw.next_downstream(now)
                if raw is None:
                    break
                budget_down -= len(raw)
                if self._lossy(raw):
                    p.link["last_rx"] = time.time()
                    p.rx.on_bytes(raw, now)
            while (raw := p.rx.pop_outgoing()) is not None:
                self.gw.on_downstream_bytes(raw, now)
            self.cam.tick(now)
            self.gw.tick(now)
            p.rx.tick(now)
            h = self.gw.health()
            p.gateway_status = {"up": True, "down": True, "buffered": h["store"]["items"],
                                "invalid": h["rx_invalid"], "classification": "SIMULATED"}
            await asyncio.sleep(0.01)
