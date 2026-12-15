"""Learned multiplicative block transform (MVE-latent), Z = A·(X - mu).

The transform A is *learned* from training images by PCA (the optimal linear
encoder/decoder pair under MSE). For an 8x8 RGB block X has 192 values and Z has
k (e.g. 24/32/48) values. Decoder: X_hat = A^T·Z + mu.

This is a linear learned codec. A non-linear neural encoder/decoder f_theta/g_phi is
NOT implemented in this repository (PyTorch is optional and not required); the
model-file format and unit format below are designed so a later neural codec can use
a different content type without changing the transport.

Body layout (little-endian):
  u32 model_id | u8 block | u8 channels | u16 k | u32 n_blocks |
  f32 scales[k] | deflate(int8 latents[n_blocks * k])
Latents are quantised per component: q = round(z / scale), scale = max|z| / 127.
Every byte that is transmitted is counted by the experiment harness (no free metadata).
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

from . import constants as C
from .packet import MAX_INFLATE, ProtocolError, Unit, crc32, safe_inflate

_HDR = struct.Struct("<IBBHI")


def _blocks(img: np.ndarray, b: int):
    if img.ndim == 2:
        img = img[:, :, None]
    h, w, c = img.shape
    ph, pw = (-h) % b, (-w) % b
    if ph or pw:
        img = np.pad(img, ((0, ph), (0, pw), (0, 0)), mode="edge")
    H, W = img.shape[:2]
    x = img.reshape(H // b, b, W // b, b, c).transpose(0, 2, 1, 3, 4).reshape(-1, b * b * c)
    return x.astype(np.float32), (h, w, c, H, W)


def _unblocks(x: np.ndarray, geom, b: int):
    h, w, c, H, W = geom
    img = x.reshape(H // b, W // b, b, b, c).transpose(0, 2, 1, 3, 4).reshape(H, W, c)
    return img[:h, :w]


class LinearBlockCodec:
    def __init__(self, mean: np.ndarray, basis: np.ndarray, block: int = 8, channels: int = 3):
        self.mean = mean.astype(np.float32)
        self.basis = basis.astype(np.float32)  # shape (D, K_max), orthonormal columns
        self.block = block
        self.channels = channels
        self.model_id = crc32(self.mean.tobytes() + self.basis.tobytes() + bytes([block, channels]))

    @property
    def max_k(self) -> int:
        return self.basis.shape[1]

    @classmethod
    def fit(cls, images, k_max: int = 64, block: int = 8, max_blocks: int = 50000,
            seed: int = 0) -> "LinearBlockCodec":
        xs = [_blocks(im, block)[0] for im in images]
        x = np.concatenate(xs, axis=0)
        rng = np.random.default_rng(seed)
        if len(x) > max_blocks:
            x = x[rng.choice(len(x), max_blocks, replace=False)]
        mean = x.mean(axis=0)
        _, _, vt = np.linalg.svd(x - mean, full_matrices=False)
        channels = images[0].shape[2] if images[0].ndim == 3 else 1
        return cls(mean, vt[:k_max].T, block, channels)

    def save(self, path: str | Path):
        np.savez(path, mean=self.mean, basis=self.basis, block=self.block, channels=self.channels)

    @classmethod
    def load(cls, path: str | Path) -> "LinearBlockCodec":
        d = np.load(path)
        return cls(d["mean"], d["basis"], int(d["block"]), int(d["channels"]))

    # ------------------------------------------------------------------
    def encode(self, img: np.ndarray, frame_id: int, k: int) -> Unit:
        if not 1 <= k <= self.max_k:
            raise ValueError(f"k must be 1..{self.max_k}")
        x, geom = _blocks(img, self.block)
        if geom[2] != self.channels:
            raise ValueError("channel count differs from model")
        z = (x - self.mean) @ self.basis[:, :k]
        scales = np.maximum(np.abs(z).max(axis=0) / 127.0, 1e-6).astype(np.float32)
        q = np.clip(np.round(z / scales), -127, 127).astype(np.int8)
        body = (_HDR.pack(self.model_id, self.block, self.channels, k, len(q)) + scales.tobytes()
                + zlib.compress(q.tobytes(), 9))
        h, w = geom[0], geom[1]
        return Unit(C.CT_MVE_LATENT, body, ref_frame_id=frame_id, width=w, height=h,
                    param_a=self.block, param_b=self.channels)

    def decode(self, unit: Unit, keep_components: int | None = None) -> np.ndarray:
        """Deterministic reconstruction. `keep_components` simulates/handles truncated latents."""
        if unit.content_type != C.CT_MVE_LATENT:
            raise ProtocolError("WRONG_CONTENT", str(unit.content_type))
        if len(unit.body) < _HDR.size:
            raise ProtocolError("LATENT_TOO_SHORT", "")
        mid, b, c, k, n = _HDR.unpack_from(unit.body, 0)
        if mid != self.model_id:
            raise ProtocolError("LATENT_MODEL_MISMATCH", f"unit model {mid:#x}, loaded {self.model_id:#x}")
        if b != self.block or c != self.channels or not 1 <= k <= self.max_k:
            raise ProtocolError("LATENT_PARAMS", f"b={b} c={c} k={k}")
        off = _HDR.size + 4 * k
        if len(unit.body) < off:
            raise ProtocolError("LATENT_TOO_SHORT", "")
        scales = np.frombuffer(unit.body[_HDR.size:off], dtype=np.float32)
        if n * k > MAX_INFLATE:
            raise ProtocolError("LATENT_TOO_LARGE", str(n * k))
        raw = safe_inflate(unit.body[off:], n * k)
        if len(raw) != n * k:
            raise ProtocolError("LATENT_LENGTH", f"{len(raw)} != {n * k}")
        h, w = unit.height, unit.width
        H, W = h + (-h) % b, w + (-w) % b
        if n != (H // b) * (W // b):
            raise ProtocolError("LATENT_GEOMETRY", "block count does not match dimensions")
        z = np.frombuffer(raw, dtype=np.int8).reshape(n, k).astype(np.float32) * scales
        if keep_components is not None:
            z[:, keep_components:] = 0.0
        x = z @ self.basis[:, :k].T + self.mean
        img = _unblocks(np.clip(np.round(x), 0, 255).astype(np.uint8), (h, w, c, H, W), b)
        return img if c > 1 else img[:, :, 0]
