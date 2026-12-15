"""Image quality metrics (numpy/scipy only)."""
from __future__ import annotations

import numpy as np


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    mse = np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2)
    return float("inf") if mse == 0 else float(10 * np.log10(255.0 ** 2 / mse))


def _luma(x: np.ndarray) -> np.ndarray:
    x = x.astype(np.float64)
    if x.ndim == 3 and x.shape[2] == 3:
        return 0.299 * x[..., 0] + 0.587 * x[..., 1] + 0.114 * x[..., 2]
    return x[..., 0] if x.ndim == 3 else x


def ssim(a: np.ndarray, b: np.ndarray, sigma: float = 1.5) -> float:
    """SSIM (Wang et al. 2004) on luma with an 11x11-equivalent Gaussian window."""
    from scipy.ndimage import gaussian_filter

    x, y = _luma(a), _luma(b)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    mx, my = gaussian_filter(x, sigma), gaussian_filter(y, sigma)
    sxx = gaussian_filter(x * x, sigma) - mx * mx
    syy = gaussian_filter(y * y, sigma) - my * my
    sxy = gaussian_filter(x * y, sigma) - mx * my
    m = ((2 * mx * my + c1) * (2 * sxy + c2)) / ((mx ** 2 + my ** 2 + c1) * (sxx + syy + c2))
    return float(m.mean())


def bits_per_pixel(nbytes: int, width: int, height: int) -> float:
    return nbytes * 8.0 / (width * height)


def iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    iw, ih = max(0, min(ax2, bx2) - max(ax1, bx1)), max(0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def detection_metrics(preds: list[list[dict]], truths: list[list[list[float]]],
                      iou_thr: float = 0.5, conf_thr: float = 0.0) -> dict:
    """Greedy one-to-one matching per image. preds[i] = [{"box":[x1,y1,x2,y2],"confidence":c}]."""
    tp = fp = fn = 0
    for p_img, t_img in zip(preds, truths):
        ps = sorted((p for p in p_img if p["confidence"] >= conf_thr),
                    key=lambda p: -p["confidence"])
        used = set()
        for p in ps:
            best, bi = 0.0, -1
            for j, t in enumerate(t_img):
                if j in used:
                    continue
                v = iou(p["box"], t)
                if v > best:
                    best, bi = v, j
            if best >= iou_thr:
                tp += 1
                used.add(bi)
            else:
                fp += 1
        fn += len(t_img) - len(used)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall,
            "false_negative_rate": (fn / (tp + fn)) if tp + fn else None,
            "false_positives_per_image": fp / max(1, len(preds))}
