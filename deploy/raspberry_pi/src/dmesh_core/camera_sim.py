"""SIMULATED ESP32-CAM node: produces the same units/packets the firmware produces.

Uses the real codecs and ReliableSender so simulation exercises production code. The
firmware (deploy/esp32_cam) implements JPEG and BITPLANE modes; TEMPORAL and LATENT modes
here are laptop-side research codecs carried over the same transport.
"""
from __future__ import annotations

import io
import random

import numpy as np

from . import bitplane
from . import constants as C
from .link import ReliableSender, SenderConfig, fragment_unit
from .packet import Packet, ProtocolError, StatusRecord, Unit, decode_packet
from .synthetic import scene
from .temporal import TemporalEncoder


def jpeg_unit(img: np.ndarray, frame_id: int, quality: int = 12) -> Unit:
    """`quality` follows esp32-camera convention: 0..63, lower = better.
    Mapped to PIL quality (1..95) approximately; documented as approximate."""
    from PIL import Image

    pil_q = int(max(5, min(95, 100 - quality * 1.5)))
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="JPEG", quality=pil_q)
    h, w = img.shape[:2]
    return Unit(C.CT_JPEG, buf.getvalue(), ref_frame_id=frame_id, width=w, height=h,
                param_a=quality)


class SimCamera:
    def __init__(self, node_id: int = 0x10, stream_id: int = 0, mode: str = "jpeg",
                 payload_size: int = 220, jpeg_quality: int = 12, base_bits: int = 4,
                 sender_cfg: SenderConfig | None = None, session_id: int | None = None,
                 width: int = 320, height: int = 240, seed: int = 7, frame_source=None):
        self.node_id, self.stream_id, self.mode = node_id, stream_id, mode
        self.session_id = session_id if session_id is not None else random.randint(1, 255)
        self.payload_size, self.jpeg_quality, self.base_bits = payload_size, jpeg_quality, base_bits
        self.sender = ReliableSender(sender_cfg or SenderConfig())
        self.frame_id = 0
        self.width, self.height, self.seed = width, height, seed
        self.temporal = TemporalEncoder()
        self.frame_source = frame_source or (lambda i: scene(i, width, height, seed)[0])
        self.captured = 0
        self.dropped_captures = 0
        self.control_log: list = []
        self.history: dict = {}  # (frame_id, layer) -> encoded unit bytes (last 64), for audits/tests

    def _submit(self, unit: Unit, layer: int, priority: int, now: float, keyframe=False) -> bool:
        data = unit.encode()
        self.history[(self.frame_id, layer)] = data
        while len(self.history) > 64:
            self.history.pop(next(iter(self.history)))
        pkts = fragment_unit(data, payload_size=self.payload_size, node_id=self.node_id,
                             session_id=self.session_id, stream_id=self.stream_id,
                             frame_id=self.frame_id, layer=layer, priority=priority,
                             keyframe=keyframe, timestamp_ms=int(now * 1000) & 0xFFFFFFFF)
        return self.sender.submit(pkts, priority=priority, now=now)

    def capture(self, now: float) -> int | None:
        """Capture and queue one frame. Adaptive: skips capture when the queue is backed up."""
        if len(self.sender.objects) >= self.sender.cfg.max_objects - 1:
            self.dropped_captures += 1
            return None
        self.frame_id = (self.frame_id + 1) & 0xFFFF
        img = self.frame_source(self.captured)
        self.captured += 1
        if self.mode == "jpeg":
            self._submit(jpeg_unit(img, self.frame_id, self.jpeg_quality), C.LAYER_FULL,
                         C.PRIO_HIGH, now, keyframe=True)
        elif self.mode == "bitplane":
            bu = bitplane.encode_base(img, self.frame_id, self.base_bits)
            ru = bitplane.encode_refine(img, self.frame_id, bu)
            self._submit(bu, C.LAYER_BASE, C.PRIO_HIGH, now, keyframe=True)
            self._submit(ru, C.LAYER_REFINE_1, C.PRIO_LOW, now)
        elif self.mode == "temporal":
            u, _ = self.temporal.encode(img, self.frame_id)
            key = u.content_type == C.CT_TEMPORAL_KEY
            self._submit(u, C.LAYER_FULL, C.PRIO_HIGH if key else C.PRIO_NORMAL, now, keyframe=key)
        else:
            raise ValueError(self.mode)
        return self.frame_id

    def status_packet(self, now: float) -> bytes:
        st = StatusRecord(uptime_s=int(now), queue_objects=len(self.sender.objects),
                          jpeg_quality=self.jpeg_quality, mode=0 if self.mode == "jpeg" else 1,
                          frame_interval_ms=0)
        p = Packet(type=C.PT_STATUS, node_id=self.node_id, session_id=self.session_id,
                   stream_id=self.stream_id, payload=st.encode(), flags=C.PRIO_LOW)
        p.seq = self.sender.seq
        self.sender.seq = (self.sender.seq + 1) & 0xFFFF
        return p.encode()

    def next_packet(self, now: float) -> bytes | None:
        return self.sender.next_packet(now)

    def on_control_bytes(self, raw: bytes, now: float) -> None:
        try:
            pkt = decode_packet(raw)
        except ProtocolError:
            return
        if pkt.node_id != self.node_id:
            return
        if pkt.type in (C.PT_ACK, C.PT_NACK):
            self.sender.on_control(pkt, now)
        elif pkt.type == C.PT_KEYFRAME_REQUEST:
            self.control_log.append(("keyframe_request", pkt.frame_id))
            self.temporal.request_keyframe()
        elif pkt.type == C.PT_CONTROL:
            self.control_log.append(("control", pkt.payload))

    def tick(self, now: float):
        self.sender.tick(now)

    def reboot(self):
        """Simulate power loss: RAM state gone, new session id."""
        self.sender = ReliableSender(self.sender.cfg)
        self.session_id = (self.session_id % 255) + 1
        self.temporal = TemporalEncoder()
