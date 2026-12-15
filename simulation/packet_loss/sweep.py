#!/usr/bin/env python3
"""SIMULATED packet-loss / link-rate sweep: delivery ratio, latency, retransmissions.

    python simulation/packet_loss/sweep.py
Writes research/results/packet_loss_sweep.json. All values are SIMULATED.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from simulation.network.netsim import LinkParams, Simulation  # noqa: E402


def run(loss, rate, seconds=30, fps=0.5, seed=1):
    lat = []
    sim = Simulation(seed=seed, fps=fps, cam_link=LinkParams(bytes_per_s=rate, loss=loss),
                     lap_link=LinkParams(bytes_per_s=rate, loss=loss))
    sim.rx.on_frame = lambda rec: lat.append(rec.received_at - (1_700_000_000.0 + rec.timestamp_ms / 1000.0))
    sim.run(seconds)
    captured = sim.cam.captured
    sim.capturing = False
    sim.run(20)  # drain
    delivered = len(sim.rx.frames)
    r = sim.report()
    return {"loss": loss, "link_bytes_per_s": rate, "frames_captured": captured, "frames_delivered": delivered,
            "frame_delivery_ratio": delivered / captured if captured else None,
            "packet_delivery_ratio_cam_link": r["links"]["cam->gw"]["delivered"] / max(1, r["links"]["cam->gw"]["sent"]),
            "camera_retransmissions": r["camera"]["sender"]["retransmitted"],
            "camera_dropped": {k: v for k, v in r["camera"]["sender"].items() if k.startswith("dropped")},
            "capture_skips_backpressure": r["camera"]["dropped_captures"],
            "latency_s_median": float(np.median(lat)) if lat else None,
            "latency_s_p95": float(np.percentile(lat, 95)) if lat else None,
            "goodput_bytes_per_s": sum(len(f.raw_unit) for f in sim.rx.frames.values()) / (seconds + 20)}


def main():
    rows = []
    for rate in (5000, 20000):
        for loss in (0.0, 0.05, 0.10, 0.20, 0.30):
            t = time.perf_counter()
            rows.append(run(loss, rate))
            print(f"rate {rate} B/s loss {loss:.2f}: delivery {rows[-1]['frame_delivery_ratio']:.2f} "
                  f"median latency {rows[-1]['latency_s_median']} s ({time.perf_counter() - t:.1f}s)")
    out = ROOT / "research" / "results" / "packet_loss_sweep.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"classification": "SIMULATED", "content": "JPEG q12 320x240 synthetic, 0.5 fps",
                               "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "results": rows}, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    main()
