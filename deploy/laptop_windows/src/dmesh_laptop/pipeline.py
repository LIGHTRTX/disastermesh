"""Receiver pipeline: ReceiverEngine -> audit storage -> human detection -> dashboard state."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from dmesh_core import constants as C
from dmesh_core.packet import decode_unit
from dmesh_core.receiver import ReceiverEngine

from . import config as cfgmod
from .vision.detector import make_detector, timed_detect

log = logging.getLogger("dmesh.pipeline")


def png_bytes(img: np.ndarray) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG")
    return buf.getvalue()


class Pipeline:
    def __init__(self, cfg: dict, mode_label: str):
        self.cfg = cfg
        self.mode_label = mode_label  # "BLE" or "SIMULATED"
        latent = None
        if cfg["receiver"]["latent_model"]:
            from dmesh_core.latent import LinearBlockCodec
            latent = LinearBlockCodec.load(cfgmod.resolve(cfg["receiver"]["latent_model"]))
        self.rx = ReceiverEngine(latent_codec=latent, max_frames=int(cfg["receiver"]["max_frames"]),
                                 refine_wait_s=float(cfg["receiver"]["refine_wait_s"]),
                                 on_frame=self._on_frame)
        self.detector = make_detector(cfg["vision"])
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vision")
        self.detections: dict[tuple, dict] = {}
        self.order: deque[tuple] = deque(maxlen=int(cfg["receiver"]["max_frames"]))
        self.link = {"connected": False, "mode": mode_label, "address": None, "mtu": None,
                     "connects": 0, "disconnects": 0, "last_rx": None}
        self.gateway_status: dict = {}
        self.rate = deque(maxlen=120)  # (time, rx_bytes)
        self.data_dir = cfgmod.resolve(cfg["storage"]["dir"]) / time.strftime("session-%Y%m%d-%H%M%S")
        self.save = bool(cfg["storage"]["save_frames"])
        self.loop: asyncio.AbstractEventLoop | None = None
        self.qwen = None
        self.logs: deque[dict] = deque(maxlen=300)

    # ---------------------------------------------------------------- frames
    def _on_frame(self, rec):
        if rec.key not in self.order:
            self.order.append(rec.key)
        if self.save:
            try:
                self._persist(rec)
            except OSError as e:
                log.error("cannot save frame %s: %s", rec.key, e)
        if rec.image is not None and self.loop is not None:
            fut = self.loop.run_in_executor(self.pool, timed_detect, self.detector, rec.image)
            fut.add_done_callback(lambda f, k=rec.key, p=rec.provenance: self._det_done(k, p, f))

    def _det_done(self, key, provenance, fut):
        try:
            d = fut.result()
        except Exception as e:
            d = {"error": str(e), "detections": []}
        d["image_provenance"] = provenance
        self.detections[key] = d
        if self.save:
            try:
                (self._dir(key) / f"detections_{provenance}.json").write_text(json.dumps(d, indent=1))
            except OSError:
                pass

    def _dir(self, key):
        d = self.data_dir / "frames" / "{:02x}-{:02x}-{:02x}-{:05d}".format(*key)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _persist(self, rec):
        d = self._dir(rec.key)
        (d / f"unit_{rec.provenance}.bin").write_bytes(rec.raw_unit)  # exact received bytes
        if rec.content_type == C.CT_JPEG:
            (d / "original.jpg").write_bytes(decode_unit(rec.raw_unit).body)
        if rec.image is not None:
            (d / f"image_{rec.provenance}.png").write_bytes(png_bytes(rec.image))
        (d / f"meta_{rec.provenance}.json").write_text(json.dumps(rec.summary(), indent=1))

    # ---------------------------------------------------------------- state
    def frame_list(self, limit=60):
        out = []
        for key in list(self.order)[-limit:][::-1]:
            rec = self.rx.frames.get(key)
            if rec is None:
                continue
            s = rec.summary()
            det = self.detections.get(key)
            s["detections"] = det
            s["id"] = "-".join(str(k) for k in key)
            out.append(s)
        return out

    def get_image(self, fid: str):
        key = tuple(int(x) for x in fid.split("-"))
        rec = self.rx.frames.get(key)
        if rec is None or rec.image is None:
            return None
        if rec.content_type == C.CT_JPEG:  # serve the exact received JPEG bytes
            return decode_unit(rec.raw_unit).body, "image/jpeg", rec.provenance
        return png_bytes(rec.image), "image/png", rec.provenance

    def throughput(self):
        now = time.time()
        self.rate.append((now, self.rx.stats["rx_bytes"]))
        old = [r for r in self.rate if now - r[0] <= 10]
        if len(old) < 2 or old[-1][0] == old[0][0]:
            return 0.0
        return (old[-1][1] - old[0][1]) / (old[-1][0] - old[0][0])

    def state(self) -> dict:
        h = self.rx.health()
        r = h["reassembly"]
        frag_total = r["fragments"] or 1
        return {
            "mode": self.mode_label,
            "time": time.time(),
            "link": self.link,
            "measured_rx_bytes_per_s": round(self.throughput(), 1),
            "throughput_classification": "SIMULATED" if self.mode_label == "SIMULATED" else "MEASURED (BLE)",
            "receiver": h,
            "packet_stats": {"received": h["stats"]["rx_packets"], "invalid": h["stats"]["invalid"],
                             "duplicates": r["duplicates"], "seq_gaps": h["seq_gaps"],
                             "estimated_loss_ratio": round(h["seq_gaps"] / (frag_total + h["seq_gaps"]), 4),
                             "nacks_sent": r["nacks"], "expired_incomplete": r["expired"]},
            "gateway_status": self.gateway_status,
            "device_status": self.rx.device_status,
            "frames": self.frame_list(),
            "telemetry": list(self.rx.telemetry)[-30:],
            "events": list(self.rx.events)[-40:] + list(self.logs)[-20:],
            "detector": self.detector.info(),
            "qwen": self.qwen.status if self.qwen else {"enabled": False},
        }
