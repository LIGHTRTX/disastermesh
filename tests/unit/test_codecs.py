import numpy as np
import pytest

from dmesh_core import bitplane
from dmesh_core import constants as C
from dmesh_core.latent import LinearBlockCodec
from dmesh_core.metrics import detection_metrics, iou, psnr, ssim
from dmesh_core.packet import ProtocolError, Unit
from dmesh_core.synthetic import scene, sequence
from dmesh_core.temporal import ReferenceError, TemporalDecoder, TemporalEncoder

RNG = np.random.default_rng(0)


@pytest.mark.parametrize("nbits", range(1, 9))
def test_pack_unpack_roundtrip(nbits):
    for n in (0, 1, 7, 8, 9, 1001):
        v = RNG.integers(0, 1 << nbits, size=n, dtype=np.uint16).astype(np.uint8)
        packed = bitplane.pack_bits(v, nbits)
        assert len(packed) == (n * nbits + 7) // 8  # tightly packed, not one byte per bit
        assert np.array_equal(bitplane.unpack_bits(packed, nbits, n), v)


def test_pack_rejects_overflowing_values():
    with pytest.raises(ValueError):
        bitplane.pack_bits(np.array([16], np.uint8), 4)


@pytest.mark.parametrize("k", [1, 3, 4, 6, 7])
@pytest.mark.parametrize("deflate", [False, True])
def test_exact_reconstruction(k, deflate):
    img = RNG.integers(0, 256, size=(13, 17, 3), dtype=np.uint8)  # odd sizes on purpose
    b = bitplane.encode_base(img, 5, k, deflate)
    r = bitplane.encode_refine(img, 5, b, deflate)
    assert np.array_equal(bitplane.apply_refine(b, r), img)
    base_only = bitplane.decode_base(b, "zero")
    assert np.array_equal(base_only, (img >> (8 - k)) << (8 - k))
    assert (base_only <= img).all()


def test_grayscale_bitplane():
    img = RNG.integers(0, 256, size=(8, 8), dtype=np.uint8)
    b = bitplane.encode_base(img, 1, 4)
    assert np.array_equal(bitplane.apply_refine(b, bitplane.encode_refine(img, 1, b))[:, :, 0], img)


def test_refine_rejections():
    a = RNG.integers(0, 256, size=(8, 8, 3), dtype=np.uint8)
    b = RNG.integers(0, 256, size=(8, 8, 3), dtype=np.uint8)
    ba, bb = bitplane.encode_base(a, 1), bitplane.encode_base(b, 1)
    ra = bitplane.encode_refine(a, 1, ba)
    with pytest.raises(ProtocolError) as e:
        bitplane.apply_refine(bb, ra)
    assert e.value.code == "REFINE_BASE_CRC_MISMATCH"
    ra2 = bitplane.encode_refine(a, 2, ba)
    with pytest.raises(ProtocolError):
        bitplane.apply_refine(ba, ra2)
    bad = Unit(C.CT_BITPLANE_BASE, ba.body[:-1], ref_frame_id=1, width=8, height=8, param_a=4, param_b=3)
    with pytest.raises(ProtocolError):
        bitplane.decode_base(bad)


def test_latent_codec():
    frames = [f for f, _ in sequence(6, width=64, height=48)]
    codec = LinearBlockCodec.fit(frames[:4], k_max=48)
    u = codec.encode(frames[5], 1, 32)
    rec = codec.decode(u)
    assert rec.shape == frames[5].shape and psnr(frames[5], rec) > 25
    assert psnr(frames[5], codec.decode(u, keep_components=4)) < psnr(frames[5], rec)
    other = LinearBlockCodec.fit([frames[0][::-1]], k_max=48)
    with pytest.raises(ProtocolError):
        other.decode(u)


def test_latent_save_load(tmp_path):
    frames = [f for f, _ in sequence(2, width=32, height=32)]
    c = LinearBlockCodec.fit(frames, k_max=24)
    c.save(tmp_path / "m.npz")
    c2 = LinearBlockCodec.load(tmp_path / "m.npz")
    assert c2.model_id == c.model_id


def test_temporal_closed_loop_no_drift():
    frames = [f for f, _ in sequence(15, width=70, height=50)]  # non-multiple of 8
    enc, dec = TemporalEncoder(gop=6, q=4), TemporalDecoder()
    for i, f in enumerate(frames):
        u, recon_enc = enc.encode(f, i + 1)
        recon_dec = dec.decode(u, (1, 1, 0, i + 1))
        assert np.array_equal(recon_enc, recon_dec)
        assert psnr(f, recon_dec) > 30


def test_temporal_lossless_q1():
    frames = [f for f, _ in sequence(3, width=32, height=32)]
    enc, dec = TemporalEncoder(q=1, skip_threshold=1), TemporalDecoder()
    for i, f in enumerate(frames):
        u, _ = enc.encode(f, i + 1)
        assert np.array_equal(dec.decode(u, (1, 1, 0, i + 1)), f)


def test_temporal_reference_errors():
    frames = [f for f, _ in sequence(3, width=32, height=32)]
    enc, dec = TemporalEncoder(), TemporalDecoder()
    k, _ = enc.encode(frames[0], 1)
    d, _ = enc.encode(frames[1], 2)
    with pytest.raises(ReferenceError):
        dec.decode(d, (1, 1, 0, 2))
    dec.decode(k, (1, 1, 0, 1))
    dec.refs[(1, 1, 0, 1)] = dec.refs[(1, 1, 0, 1)].copy()
    dec.refs[(1, 1, 0, 1)][0, 0, 0] ^= 1  # corrupt stored reference
    with pytest.raises(ReferenceError):
        dec.decode(d, (1, 1, 0, 2))


def test_metrics():
    img, _ = scene(0, 64, 48)
    assert psnr(img, img) == float("inf")
    assert abs(ssim(img, img) - 1.0) < 1e-9
    assert iou([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(1 / 3)
    m = detection_metrics([[{"box": [0, 0, 10, 10], "confidence": 0.9}, {"box": [50, 50, 60, 60], "confidence": 0.8}]],
                          [[[0, 0, 10, 10], [20, 20, 30, 30]]])
    assert (m["tp"], m["fp"], m["fn"]) == (1, 1, 1) and m["recall"] == 0.5
