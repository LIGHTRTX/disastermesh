"""Temporal prediction with block motion compensation, residual coding and keyframes.

Closed loop: the encoder predicts from its own *decoder-side* reconstruction, so encoder
and decoder never drift apart while units are delivered intact.

TEMPORAL_KEY   body: deflate(uint8 (frame // q))                     param_a = q
TEMPORAL_DELTA body: u32 ref_recon_crc32 | u8 block | u8 search | u8 q | u8 channels |
                     u16 n_bx | u16 n_by | deflate(mode[n] u8 | mv[n,2] int8 |
                     residual int16[coded blocks * block*block*channels])
                     unit.ref_frame_id = frame id of the reference reconstruction.

Reference safety: the decoder keeps reconstructions keyed by (node, session, stream,
frame). A delta whose reference is missing or whose CRC does not match the stored
reconstruction raises ReferenceError -> receiver must request a new keyframe and must
not display a guessed frame.
"""
from __future__ import annotations

import struct
import zlib
from collections import OrderedDict

import numpy as np

from . import constants as C
from .packet import ProtocolError, Unit, crc32, safe_inflate

_DHDR = struct.Struct("<IBBBBHH")


class ReferenceError(ProtocolError):
    def __init__(self, msg):
        super().__init__("REFERENCE_MISSING", msg)


def _as3(img):
    return img[:, :, None] if img.ndim == 2 else img


def _dequant_key(qv: np.ndarray, q: int) -> np.ndarray:
    if q == 1:
        return qv.astype(np.uint8)
    return np.clip(qv.astype(np.int32) * q + q // 2, 0, 255).astype(np.uint8)


def _pad(img, b):
    h, w = img.shape[:2]
    ph, pw = (-h) % b, (-w) % b
    return np.pad(img, ((0, ph), (0, pw), (0, 0)), mode="edge") if (ph or pw) else img


def _to_blocks(img, b):
    H, W, c = img.shape
    return img.reshape(H // b, b, W // b, b, c).transpose(0, 2, 1, 3, 4)  # by,bx,b,b,c


def _from_blocks(blk):
    by, bx, b, _, c = blk.shape
    return blk.transpose(0, 2, 1, 3, 4).reshape(by * b, bx * b, c)


def _shifted(ref_p, dy, dx, s):
    H, W = ref_p.shape[0] - 2 * s, ref_p.shape[1] - 2 * s
    return ref_p[s + dy:s + dy + H, s + dx:s + dx + W]


def _predict(ref, mv, b, s):
    """Build motion-compensated prediction from per-block motion vectors."""
    ref_p = np.pad(ref, ((s, s), (s, s), (0, 0)), mode="edge")
    out = np.empty_like(_to_blocks(ref, b))
    for dy in range(-s, s + 1):
        for dx in range(-s, s + 1):
            sel = (mv[..., 0] == dy) & (mv[..., 1] == dx)
            if sel.any():
                out[sel] = _to_blocks(_shifted(ref_p, dy, dx, s), b)[sel]
    return out


class TemporalEncoder:
    def __init__(self, gop: int = 10, q: int = 4, block: int = 8, search: int = 2,
                 skip_threshold: int = 6):
        if q < 1 or q > 64:
            raise ValueError("q must be 1..64")
        self.gop, self.q, self.block, self.search, self.skip = gop, q, block, search, skip_threshold
        self.ref: np.ndarray | None = None
        self.ref_id: int | None = None
        self.since_key = 0
        self.force_key = True

    def request_keyframe(self):
        self.force_key = True

    def encode(self, frame: np.ndarray, frame_id: int) -> tuple[Unit, np.ndarray]:
        """Return (unit, encoder-side reconstruction). Reconstruction is padded-cropped."""
        f = _as3(frame)
        h, w, c = f.shape
        if self.force_key or self.ref is None or self.since_key >= self.gop or self.ref.shape != f.shape:
            qv = (f // self.q).astype(np.uint8)
            recon = _dequant_key(qv, self.q)
            unit = Unit(C.CT_TEMPORAL_KEY, zlib.compress(qv.tobytes(), 9), ref_frame_id=frame_id,
                        width=w, height=h, param_a=self.q, param_b=c, unit_flags=C.UNIT_FLAG_KEYFRAME)
            self.since_key, self.force_key = 1, False
        else:
            b, s, q = self.block, self.search, self.q
            fp, rp = _pad(f, b).astype(np.int16), _pad(self.ref, b).astype(np.int16)
            cur = _to_blocks(fp, b)
            ref_pp = np.pad(rp, ((s, s), (s, s), (0, 0)), mode="edge")
            best = np.full(cur.shape[:2], np.iinfo(np.int64).max, dtype=np.int64)
            mv = np.zeros(cur.shape[:2] + (2,), dtype=np.int8)
            for dy in range(-s, s + 1):
                for dx in range(-s, s + 1):
                    cand = _to_blocks(_shifted(ref_pp, dy, dx, s), b)
                    sad = np.abs(cur - cand).sum(axis=(2, 3, 4)).astype(np.int64)
                    # prefer zero motion on ties (stable, cheaper to code)
                    if dy or dx:
                        sad = sad + 1
                    better = sad < best
                    best[better] = sad[better]
                    mv[better] = (dy, dx)
            pred = _predict(rp, mv, b, s)
            resid = cur - pred
            rq = np.round(resid / q).astype(np.int16)
            maxabs = np.abs(resid).max(axis=(2, 3, 4))
            mode = (maxabs >= self.skip).astype(np.uint8)
            rq[mode == 0] = 0
            recon_blk = np.clip(pred + rq * q, 0, 255)
            recon = _from_blocks(recon_blk).astype(np.uint8)[:h, :w]
            n_by, n_bx = mode.shape
            payload = mode.tobytes() + mv.tobytes() + rq[mode == 1].astype("<i2").tobytes()
            body = _DHDR.pack(crc32(self.ref.tobytes()), b, s, q, c, n_bx, n_by) + \
                zlib.compress(payload, 9)
            unit = Unit(C.CT_TEMPORAL_DELTA, body, ref_frame_id=self.ref_id, width=w, height=h,
                        param_a=q, param_b=c)
            self.since_key += 1
        self.ref, self.ref_id = recon, frame_id
        return unit, (recon if frame.ndim == 3 else recon[:, :, 0])


class TemporalDecoder:
    def __init__(self, max_refs: int = 8):
        self.refs: OrderedDict[tuple, np.ndarray] = OrderedDict()
        self.max_refs = max_refs
        self.stats = {"keyframes": 0, "deltas": 0, "reference_errors": 0}

    def invalidate(self, stream_key: tuple):
        for k in [k for k in self.refs if k[:3] == stream_key]:
            del self.refs[k]

    def _store(self, key, recon):
        self.refs[key] = recon
        while len(self.refs) > self.max_refs:
            self.refs.popitem(last=False)

    def decode(self, unit: Unit, key: tuple) -> np.ndarray:
        """key = (node, session, stream, frame_id) of this unit."""
        w, h, c = unit.width, unit.height, unit.param_b
        if c not in (1, 3) or not w or not h:
            raise ProtocolError("TEMPORAL_PARAMS", f"{w}x{h}x{c}")
        if unit.content_type == C.CT_TEMPORAL_KEY:
            q = unit.param_a
            if not 1 <= q <= 64:
                raise ProtocolError("TEMPORAL_PARAMS", f"q={q}")
            raw = safe_inflate(unit.body, w * h * c)
            if len(raw) != w * h * c:
                raise ProtocolError("TEMPORAL_LENGTH", f"{len(raw)}")
            recon = _dequant_key(np.frombuffer(raw, np.uint8).reshape(h, w, c), q)
            self.invalidate(key[:3])
            self.stats["keyframes"] += 1
        elif unit.content_type == C.CT_TEMPORAL_DELTA:
            if len(unit.body) < _DHDR.size:
                raise ProtocolError("TEMPORAL_LENGTH", "short delta")
            ref_crc, b, s, q, cc, n_bx, n_by = _DHDR.unpack_from(unit.body, 0)
            rkey = key[:3] + (unit.ref_frame_id,)
            ref = self.refs.get(rkey)
            if ref is None:
                self.stats["reference_errors"] += 1
                raise ReferenceError(f"reference frame {unit.ref_frame_id} not available")
            if crc32(ref.tobytes()) != ref_crc:
                self.stats["reference_errors"] += 1
                self.invalidate(key[:3])
                raise ReferenceError(f"reference frame {unit.ref_frame_id} CRC mismatch")
            if b not in (4, 8, 16) or s > 8 or not 1 <= q <= 64 or cc != c or ref.shape != (h, w, c):
                raise ProtocolError("TEMPORAL_PARAMS", "bad delta header")
            H, W = h + (-h) % b, w + (-w) % b
            if (n_by, n_bx) != (H // b, W // b):
                raise ProtocolError("TEMPORAL_GEOMETRY", "block grid mismatch")
            n = n_by * n_bx
            raw = safe_inflate(unit.body[_DHDR.size:], n * 3 + n * b * b * c * 2)
            if len(raw) < n * 3:
                raise ProtocolError("TEMPORAL_LENGTH", "delta too short")
            mode = np.frombuffer(raw[:n], np.uint8).reshape(n_by, n_bx)
            mv = np.frombuffer(raw[n:3 * n], np.int8).reshape(n_by, n_bx, 2)
            if mode.max(initial=0) > 1 or np.abs(mv).max(initial=0) > s:
                raise ProtocolError("TEMPORAL_PARAMS", "bad mode/mv")
            ncoded = int(mode.sum())
            rbytes = raw[3 * n:]
            if len(rbytes) != ncoded * b * b * c * 2:
                raise ProtocolError("TEMPORAL_LENGTH", "residual size mismatch")
            rp = _pad(ref, b).astype(np.int16)
            pred = _predict(rp, mv, b, s)
            rq = np.zeros_like(pred)
            rq[mode == 1] = np.frombuffer(rbytes, "<i2").reshape(ncoded, b, b, c)
            recon = _from_blocks(np.clip(pred + rq * q, 0, 255)).astype(np.uint8)[:h, :w]
            self.stats["deltas"] += 1
        else:
            raise ProtocolError("WRONG_CONTENT", str(unit.content_type))
        self._store(key, recon)
        return recon
