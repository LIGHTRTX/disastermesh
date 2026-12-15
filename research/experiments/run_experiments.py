#!/usr/bin/env python3
"""MVE experiments E1-E7 (reproducible, deterministic seeds).

    python research/experiments/run_experiments.py [--images DIR] [--frames N]

Dataset: by default a SYNTHETIC procedurally generated 320x240 sequence (dmesh_core.synthetic).
With --images DIR, real camera frames (*.jpg/*.png, sorted) are used and the dataset is
labelled CAMERA. Results: research/results/mve_experiments.json and .md.

Every byte that would be transmitted is counted (unit header + body). Transmission times use
a SIMULATED link rate (--sim-rate, bytes/s); no physical BLE throughput is claimed here.
Not computed (and reported as such): LPIPS (needs PyTorch + weights), detection recall/FNR
(needs a labelled human dataset). Instead, detector *agreement* between original and
reconstructed frames is reported when OpenCV is available - a relative measure only.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
import tracemalloc
import zlib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "shared" / "python"))
sys.path.insert(0, str(ROOT / "deploy" / "laptop_windows" / "src"))

from dmesh_core import bitplane  # noqa: E402
from dmesh_core.camera_sim import jpeg_unit  # noqa: E402
from dmesh_core.latent import LinearBlockCodec  # noqa: E402
from dmesh_core.metrics import bits_per_pixel, iou, psnr, ssim  # noqa: E402
from dmesh_core.receiver import decode_jpeg  # noqa: E402
from dmesh_core.synthetic import DATASET_LABEL, sequence  # noqa: E402
from dmesh_core.temporal import TemporalDecoder, TemporalEncoder  # noqa: E402


def load_dataset(args):
    if args.images:
        from PIL import Image
        files = sorted([p for p in Path(args.images).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")])
        if not files:
            raise SystemExit(f"no images in {args.images}")
        imgs = [np.asarray(Image.open(f).convert("RGB")) for f in files[: args.frames]]
        return imgs, f"CAMERA ({args.images}, {len(imgs)} frames)"
    return [f for f, _ in sequence(args.frames)], DATASET_LABEL


def timed(fn, *a, **k):
    t = time.perf_counter()
    r = fn(*a, **k)
    return r, (time.perf_counter() - t) * 1000


def summarize(rows, keys):
    out = {}
    for k in keys:
        vals = [r[k] for r in rows if r.get(k) is not None]
        if not vals:
            out[k] = None
            continue
        finite = [v for v in vals if np.isfinite(v)]
        out[k] = round(float(np.mean(finite)), 4) if finite else "inf"
    return out


class Agreement:
    """HOG detections on original vs reconstruction (agreement, not recall)."""

    def __init__(self):
        try:
            from dmesh_laptop.vision.detector import HogDetector
            self.det = HogDetector(upscale=2)
        except Exception as e:
            self.det = None
            self.reason = str(e)

    def __call__(self, orig, recon):
        if self.det is None:
            return None
        a, b = self.det.detect(orig), self.det.detect(recon)
        if not a:
            return None
        matched = sum(1 for x in a if any(iou(x["box"], y["box"]) >= 0.5 for y in b))
        return matched / len(a)


def metric_row(orig, recon, nbytes, enc_ms, dec_ms, agree, rate):
    h, w = orig.shape[:2]
    return {"bytes": nbytes, "bpp": bits_per_pixel(nbytes, w, h),
            "compression_ratio": orig.size / nbytes, "psnr_db": psnr(orig, recon),
            "ssim": ssim(orig, recon), "encode_ms": enc_ms, "decode_ms": dec_ms,
            "sim_tx_s": nbytes / rate, "detector_agreement": agree(orig, recon)}


KEYS = ["bytes", "bpp", "compression_ratio", "psnr_db", "ssim", "encode_ms", "decode_ms", "sim_tx_s",
        "detector_agreement"]


def e1(imgs, agree, rate):
    res = {}
    for q in (40, 20, 12, 6):  # esp32-camera scale (lower = better)
        rows = []
        for i, im in enumerate(imgs):
            u, te = timed(jpeg_unit, im, i, q)
            data = u.encode()
            rec, td = timed(decode_jpeg, u.body)
            rows.append(metric_row(im, rec, len(data), te, td, agree, rate))
        res[f"jpeg_q{q}"] = summarize(rows, KEYS)
    return res


def e_msb(imgs, bits, agree, rate):
    res = {}
    for fill in ("zero", "mid"):
        for deflate in (False, True):
            rows = []
            for i, im in enumerate(imgs):
                u, te = timed(bitplane.encode_base, im, i, bits, deflate)
                rec, td = timed(bitplane.decode_base, u, fill)
                rows.append(metric_row(im, rec, len(u.encode()), te, td, agree, rate))
            res[f"{bits}msb_{fill}fill{'_deflate' if deflate else ''}"] = summarize(rows, KEYS)
    return res


def e4(imgs, agree, rate):
    out = {}
    for bits in (4, 6):
        rows, exact = [], True
        for i, im in enumerate(imgs):
            b, te1 = timed(bitplane.encode_base, im, i, bits, True)
            r, te2 = timed(bitplane.encode_refine, im, i, b, True)
            base_img = bitplane.decode_base(b, "mid")
            full, td = timed(bitplane.apply_refine, b, r)
            exact &= bool(np.array_equal(full, im))
            nb, nr = len(b.encode()), len(r.encode())
            row = metric_row(im, base_img, nb, te1, 0, agree, rate)
            row.update(refine_bytes=nr, total_bytes=nb + nr, time_to_first_image_s=nb / rate,
                       time_to_exact_image_s=(nb + nr) / rate, refine_encode_ms=te2, exact_decode_ms=td,
                       raw_rgb_bytes=im.size, total_vs_raw=(nb + nr) / im.size)
            rows.append(row)
        out[f"base{bits}_then_lsb{8 - bits}"] = {
            **summarize(rows, KEYS + ["refine_bytes", "total_bytes", "time_to_first_image_s",
                                      "time_to_exact_image_s", "total_vs_raw"]),
            "exact_reconstruction_all_frames": exact,
            "note": "psnr/ssim refer to the base-only (mid-fill) image; after refinement the image is bit-exact"}
    return out


def e5(imgs, agree, rate):
    half = max(1, len(imgs) // 2)
    train, test = imgs[:half], imgs[half:] or imgs
    codec, tfit = timed(LinearBlockCodec.fit, train, 64)
    res = {"training": {"frames": len(train), "fit_ms": tfit, "block": 8, "input_dims": 192,
                        "model_file_bytes_float32": int(codec.basis.nbytes + codec.mean.nbytes),
                        "note": "basis must be pre-shared with the decoder; it is not transmitted per frame"}}
    for k in (24, 32, 48):
        rows = []
        for i, im in enumerate(test):
            u, te = timed(codec.encode, im, i, k)
            rec, td = timed(codec.decode, u)
            rows.append(metric_row(im, rec, len(u.encode()), te, td, agree, rate))
        res[f"latent_k{k}"] = summarize(rows, KEYS)
    return res


def e6(imgs, agree, rate):
    res = {}
    for q in (2, 4, 8):
        enc, dec = TemporalEncoder(gop=10, q=q), TemporalDecoder()
        rows, kbytes, dbytes, psnr_series = [], [], [], []
        for i, im in enumerate(imgs):
            (u, _), te = timed(enc.encode, im, i + 1)
            rec, td = timed(dec.decode, u, (1, 1, 0, i + 1))
            n = len(u.encode())
            (kbytes if u.content_type == 5 else dbytes).append(n)
            row = metric_row(im, rec, n, te, td, agree, rate)
            psnr_series.append(row["psnr_db"])
            rows.append(row)
        res[f"temporal_q{q}_gop10"] = {**summarize(rows, KEYS),
                                       "mean_keyframe_bytes": float(np.mean(kbytes)) if kbytes else None,
                                       "mean_delta_bytes": float(np.mean(dbytes)) if dbytes else None,
                                       "psnr_first_vs_last_gop_db": [psnr_series[0], psnr_series[-1]],
                                       "drift_check": "closed-loop; decoder recon == encoder recon"}
    return res


def e7(imgs, agree, rate):
    """Progressive composition: latent k=24 coarse layer, then deflated quantised residual."""
    half = max(1, len(imgs) // 2)
    codec = LinearBlockCodec.fit(imgs[:half], 64)
    test = imgs[half:] or imgs
    res = {}
    for q in (4, 8):
        rows = []
        for i, im in enumerate(test):
            t0 = time.perf_counter()
            u = codec.encode(im, i, 24)
            coarse = codec.decode(u)
            resid = np.round((im.astype(np.int16) - coarse.astype(np.int16)) / q).astype(np.int8)
            rbytes = zlib.compress(resid.tobytes(), 9)
            te = (time.perf_counter() - t0) * 1000
            t1 = time.perf_counter()
            fine = np.clip(coarse.astype(np.int16) + np.frombuffer(zlib.decompress(rbytes), np.int8)
                           .reshape(im.shape).astype(np.int16) * q, 0, 255).astype(np.uint8)
            td = (time.perf_counter() - t1) * 1000
            nb_c = len(u.encode())
            row = metric_row(im, fine, nb_c + 16 + len(rbytes), te, td, agree, rate)
            row.update(coarse_bytes=nb_c, coarse_psnr_db=psnr(im, coarse), coarse_sim_tx_s=nb_c / rate)
            rows.append(row)
        res[f"latent24_plus_residual_q{q}"] = {**summarize(rows, KEYS + ["coarse_bytes", "coarse_psnr_db",
                                                                         "coarse_sim_tx_s"]),
                                               "status": "EXPERIMENTAL composition; not yet a wire content type"}
    return res


def to_md(r):
    lines = ["# MVE experiment results\n", f"- Dataset: **{r['dataset']}**",
             f"- Frames: {r['frames']} at {r['resolution']}", f"- Simulated link rate for tx times: "
             f"{r['sim_rate_bytes_per_s']} B/s (SIMULATED, not a BLE measurement)",
             f"- Environment: {r['environment']}", f"- Generated: {r['generated_at']}", "",
             "Not computed: " + "; ".join(r["not_computed"]), ""]
    for eid, block in r["experiments"].items():
        lines.append(f"## {eid}: {block['title']}\n")
        lines.append("| variant | bytes | bpp | ratio | PSNR dB | SSIM | enc ms | dec ms | sim tx s | det. agreement |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for name, m in block["results"].items():
            if not isinstance(m, dict) or "bytes" not in m:
                continue
            f = lambda v, d=2: "-" if v is None else (v if isinstance(v, str) else f"{v:.{d}f}")  # noqa: E731
            lines.append(f"| {name} | {f(m['bytes'], 0)} | {f(m['bpp'], 3)} | {f(m['compression_ratio'], 1)} | "
                         f"{f(m['psnr_db'])} | {f(m['ssim'], 4)} | {f(m['encode_ms'])} | {f(m['decode_ms'])} | "
                         f"{f(m['sim_tx_s'], 3)} | {f(m['detector_agreement'])} |")
        lines.append("")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", default="")
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--sim-rate", type=float, default=10000.0)
    ap.add_argument("--out", default=str(ROOT / "research" / "results" / "mve_experiments"))
    args = ap.parse_args()
    imgs, label = load_dataset(args)
    agree = Agreement()
    tracemalloc.start()
    exps = {}
    spec = [("E1", "JPEG baseline", lambda: e1(imgs, agree, args.sim_rate)),
            ("E2", "Six-MSB representation", lambda: e_msb(imgs, 6, agree, args.sim_rate)),
            ("E3", "Four-MSB representation", lambda: e_msb(imgs, 4, agree, args.sim_rate)),
            ("E4", "MSB base followed by delayed LSB refinement", lambda: e4(imgs, agree, args.sim_rate)),
            ("E5", "Learned multiplicative (linear PCA) latent encoding", lambda: e5(imgs, agree, args.sim_rate)),
            ("E6", "Temporal prediction + residual coding", lambda: e6(imgs, agree, args.sim_rate)),
            ("E7", "Combined progressive MVE (latent + residual)", lambda: e7(imgs, agree, args.sim_rate))]
    for eid, title, fn in spec:
        t = time.perf_counter()
        exps[eid] = {"title": title, "results": fn(), "wall_s": round(time.perf_counter() - t, 2)}
        print(f"{eid} {title}: done in {exps[eid]['wall_s']} s")
    _, peak = tracemalloc.get_traced_memory()
    res = {"dataset": label, "frames": len(imgs), "resolution": f"{imgs[0].shape[1]}x{imgs[0].shape[0]}",
           "sim_rate_bytes_per_s": args.sim_rate, "classification": "SOFTWARE EXPERIMENT (codec only)",
           "environment": f"Python {platform.python_version()} numpy {np.__version__} on {platform.platform()} (CPU)",
           "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "peak_python_memory_mib": round(peak / 2 ** 20, 1),
           "gpu_usage": "none - all codecs run on CPU (numpy)",
           "not_computed": ["LPIPS (requires PyTorch + LPIPS weights)",
                            "human-detection recall / false-negative rate (requires a labelled human dataset)",
                            "physical BLE throughput (requires hardware; see TEST_REPORT.md)"],
           "detector_agreement_note": ("fraction of HOG detections on the original that are re-found (IoU>=0.5) "
                                       "on the reconstruction; on SYNTHETIC data the 'people' are crude shapes, so "
                                       "this only indicates whether compression changes detector output")
           if agree.det else f"not computed: {getattr(agree, 'reason', '')}",
           "experiments": exps}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    def _json_default(o):
        return None if isinstance(o, float) and not np.isfinite(o) else str(o)
    out.with_suffix(".json").write_text(json.dumps(res, indent=1, default=_json_default) + "\n")
    out.with_suffix(".md").write_text(to_md(res))
    print("wrote", out.with_suffix(".json"), "and", out.with_suffix(".md"))


if __name__ == "__main__":
    main()
