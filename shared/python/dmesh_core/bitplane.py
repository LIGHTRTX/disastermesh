"""Progressive bit-plane coding (MVE baseline).

Base layer   : the top `k` bits of every 8-bit sample, tightly packed (MSB-first).
Refinement   : the low `8-k` bits, tightly packed, prefixed by the CRC-32 of the base
               unit body it refines, so a refinement can never be applied to the wrong base.
Exact rule   : pixel == (base << (8-k)) | refinement

Bitstream order is samples in row-major HWC order; within the stream bits are written
MSB-first and the final byte is zero-padded. shared/c/mve_bitplane.c implements the same
packing and the cross-language vectors check that both produce identical bytes.
"""
from __future__ import annotations

import struct
import zlib

import numpy as np

from . import constants as C
from .packet import ProtocolError, Unit, crc32, safe_inflate


def pack_bits(values: np.ndarray, nbits: int) -> bytes:
    if not 1 <= nbits <= 8:
        raise ValueError("nbits must be 1..8")
    v = np.ascontiguousarray(values, dtype=np.uint8).reshape(-1, 1)
    if nbits < 8 and v.size and int(v.max()) >> nbits:
        raise ValueError(f"value does not fit in {nbits} bits")
    bits = np.unpackbits(v, axis=1)[:, 8 - nbits:]
    return np.packbits(bits.reshape(-1)).tobytes()


def unpack_bits(data: bytes, nbits: int, count: int) -> np.ndarray:
    need = (count * nbits + 7) // 8
    if len(data) != need:
        raise ProtocolError("BITSTREAM_LENGTH", f"expected {need} bytes, got {len(data)}")
    bits = np.unpackbits(np.frombuffer(data, dtype=np.uint8))[: count * nbits].reshape(count, nbits)
    full = np.zeros((count, 8), dtype=np.uint8)
    full[:, 8 - nbits:] = bits
    return np.packbits(full, axis=1).reshape(-1)


def _shape(img: np.ndarray):
    if img.dtype != np.uint8:
        raise ValueError("expected uint8 image")
    if img.ndim == 2:
        img = img[:, :, None]
    h, w, c = img.shape
    if c not in (1, 3):
        raise ValueError("expected 1 or 3 channels")
    return img, h, w, c


def encode_base(img: np.ndarray, frame_id: int, base_bits: int = 4, deflate: bool = False) -> Unit:
    img, h, w, c = _shape(img)
    body = pack_bits(img >> (8 - base_bits), base_bits)
    flags = 0
    if deflate:
        body, flags = zlib.compress(body, 9), C.UNIT_FLAG_DEFLATE
    return Unit(C.CT_BITPLANE_BASE, body, ref_frame_id=frame_id, width=w, height=h,
                param_a=base_bits, param_b=c, unit_flags=flags)


def encode_refine(img: np.ndarray, frame_id: int, base_unit: Unit, deflate: bool = False) -> Unit:
    img, h, w, c = _shape(img)
    k = base_unit.param_a
    if (base_unit.width, base_unit.height, base_unit.param_b) != (w, h, c):
        raise ValueError("refinement geometry differs from base")
    body = pack_bits(img & ((1 << (8 - k)) - 1), 8 - k)
    flags = 0
    if deflate:
        body, flags = zlib.compress(body, 9), C.UNIT_FLAG_DEFLATE
    return Unit(C.CT_BITPLANE_REFINE, struct.pack("<I", crc32(base_unit.body)) + body,
                ref_frame_id=frame_id, width=w, height=h, param_a=k, param_b=c, unit_flags=flags)


def _payload(unit: Unit, raw: bytes) -> bytes:
    if unit.unit_flags & C.UNIT_FLAG_DEFLATE:
        return safe_inflate(raw, unit.width * unit.height * max(unit.param_b, 1) + 16)
    return raw


def _check_geom(unit: Unit):
    if not (1 <= unit.param_a <= 7) or unit.param_b not in (1, 3) or not unit.width or not unit.height:
        raise ProtocolError("BAD_BITPLANE_PARAMS", f"k={unit.param_a} c={unit.param_b}")


def decode_base(unit: Unit, fill: str = "zero") -> np.ndarray:
    """Reconstruct from the base layer only.

    fill="zero": pixel = base << (8-k)            (exact lower bound)
    fill="mid" : pixel = base << (8-k) | half-step (deterministic midpoint estimate)
    """
    _check_geom(unit)
    k, w, h, c = unit.param_a, unit.width, unit.height, unit.param_b
    msb = unpack_bits(_payload(unit, unit.body), k, w * h * c).reshape(h, w, c)
    out = (msb.astype(np.uint16) << (8 - k))
    if fill == "mid":
        out |= 1 << (7 - k)
    return out.astype(np.uint8)


def base_msb(unit: Unit) -> np.ndarray:
    _check_geom(unit)
    return unpack_bits(_payload(unit, unit.body), unit.param_a,
                       unit.width * unit.height * unit.param_b).reshape(unit.height, unit.width,
                                                                        unit.param_b)


def apply_refine(base_unit: Unit, refine_unit: Unit) -> np.ndarray:
    """Exact reconstruction. Raises ProtocolError if the refinement is not for this base."""
    if refine_unit.content_type != C.CT_BITPLANE_REFINE or base_unit.content_type != C.CT_BITPLANE_BASE:
        raise ProtocolError("WRONG_CONTENT", "need BASE + REFINE")
    if refine_unit.ref_frame_id != base_unit.ref_frame_id:
        raise ProtocolError("REFINE_FRAME_MISMATCH",
                            f"refine for {refine_unit.ref_frame_id}, base is {base_unit.ref_frame_id}")
    if (refine_unit.width, refine_unit.height, refine_unit.param_a, refine_unit.param_b) != \
            (base_unit.width, base_unit.height, base_unit.param_a, base_unit.param_b):
        raise ProtocolError("REFINE_GEOMETRY_MISMATCH", "geometry/bit depth differs")
    if len(refine_unit.body) < 4:
        raise ProtocolError("REFINE_TOO_SHORT", "")
    (base_crc,) = struct.unpack_from("<I", refine_unit.body, 0)
    if base_crc != crc32(base_unit.body):
        raise ProtocolError("REFINE_BASE_CRC_MISMATCH", "refinement belongs to a different base")
    k, w, h, c = base_unit.param_a, base_unit.width, base_unit.height, base_unit.param_b
    msb = base_msb(base_unit)
    lsb = unpack_bits(_payload(refine_unit, refine_unit.body[4:]), 8 - k, w * h * c).reshape(h, w, c)
    return ((msb.astype(np.uint16) << (8 - k)) | lsb).astype(np.uint8)


def truncate_msb(img: np.ndarray, bits: int) -> np.ndarray:
    """Keep only the top `bits` bits (used by E2/E3 experiments)."""
    return ((img >> (8 - bits)) << (8 - bits)).astype(np.uint8)
