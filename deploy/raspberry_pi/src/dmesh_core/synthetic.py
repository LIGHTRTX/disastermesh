"""Deterministic SYNTHETIC test imagery. Not real camera data; label results accordingly.

Scenes: textured rubble-like background with gradient + noise and moving upright
"figure" rectangles with head circles (crude human-shaped placeholders, ground truth
boxes returned). Useful for codec/transport tests; NOT a valid human-detection dataset.
"""
from __future__ import annotations

import numpy as np

DATASET_LABEL = "SYNTHETIC (procedurally generated, not camera data)"


def scene(frame_index: int, width: int = 320, height: int = 240, seed: int = 7,
          n_figures: int = 2):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    base = np.stack([80 + 60 * np.sin(xx / 23.0 + 0.3), 70 + 50 * np.cos(yy / 17.0),
                     60 + 40 * np.sin((xx + yy) / 31.0)], axis=-1)
    blocks = rng.integers(0, 60, size=(height // 16 + 1, width // 16 + 1, 3))
    base += np.kron(blocks, np.ones((16, 16, 1)))[:height, :width]
    noise = np.random.default_rng(seed * 1000 + frame_index).normal(0, 4, size=base.shape)
    img = np.clip(base + noise, 0, 255)
    boxes = []
    for i in range(n_figures):
        fw, fh = 18 + 4 * i, 50 + 8 * i
        x0 = int((40 + 90 * i + 3 * frame_index) % (width - fw - 1))
        y0 = int(height - fh - 20 - 10 * i)
        color = np.array([200 - 40 * i, 150, 120 + 30 * i], dtype=np.float64)
        img[y0 + fw // 2:y0 + fh, x0:x0 + fw] = color
        cy, cx, r = y0 + fw // 2 - 2, x0 + fw // 2, fw // 2 - 1
        m = (yy - cy) ** 2 + (xx - cx) ** 2 <= r * r
        img[m] = color * 0.9
        boxes.append([x0, cy - r, x0 + fw, y0 + fh])
    return img.astype(np.uint8), boxes


def sequence(n: int, **kw):
    return [scene(i, **kw) for i in range(n)]
