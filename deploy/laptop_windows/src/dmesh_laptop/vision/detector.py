"""Replaceable human-detection backends.

  hog   OpenCV HOG + linear SVM people detector (weights built into OpenCV, CPU only).
        Score is an uncalibrated SVM margin, NOT a probability; reported as such.
        Designed for upright pedestrians ~64x128 px: weak on small, partial, prone or
        occluded people - exactly the disaster case. Treat as a baseline only.
  yolo  Ultralytics YOLO (optional `pip install ultralytics` + user-supplied weights file;
        weights are not shipped in Git). Uses CUDA when available, else CPU.
  none  Detection disabled.

Detections never claim absence: "no detection" means "the detector found nothing above
threshold in this (possibly degraded) image", recorded with the image provenance.
"""
from __future__ import annotations

import logging
import time

import numpy as np

log = logging.getLogger("dmesh.vision")


class Detector:
    name = "none"
    score_kind = "none"

    def detect(self, img: np.ndarray) -> list[dict]:
        return []

    def info(self) -> dict:
        return {"backend": self.name, "score_kind": self.score_kind}


class HogDetector(Detector):
    name = "opencv-hog-svm"
    score_kind = "uncalibrated SVM margin (not a probability)"

    def __init__(self, upscale: int = 2, min_score: float = 0.0):
        import cv2
        self.cv2 = cv2
        self.hog = cv2.HOGDescriptor()
        self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
        self.upscale = upscale
        self.min_score = min_score

    def detect(self, img):
        cv2 = self.cv2
        if img.ndim == 2:
            img = np.stack([img] * 3, axis=-1)
        bgr = img[:, :, ::-1]
        if self.upscale > 1:
            bgr = cv2.resize(bgr, None, fx=self.upscale, fy=self.upscale, interpolation=cv2.INTER_LINEAR)
        rects, weights = self.hog.detectMultiScale(np.ascontiguousarray(bgr), winStride=(8, 8),
                                                   padding=(8, 8), scale=1.05)
        out = []
        for (x, y, w, h), s in zip(rects, np.asarray(weights).reshape(-1)):
            if float(s) < self.min_score:
                continue
            u = self.upscale
            out.append({"label": "person", "box": [x / u, y / u, (x + w) / u, (y + h) / u],
                        "confidence": round(float(s), 4), "score_kind": self.score_kind})
        return out


class YoloDetector(Detector):
    name = "ultralytics-yolo"
    score_kind = "model class confidence"

    def __init__(self, weights: str, device: str, min_conf: float = 0.25):
        from ultralytics import YOLO
        if not weights:
            raise RuntimeError("vision.yolo_weights is empty: download weights and set the path")
        self.model = YOLO(weights)
        self.device = device
        self.min_conf = min_conf

    def detect(self, img):
        res = self.model.predict(img, device=self.device, conf=self.min_conf, verbose=False, classes=[0])
        out = []
        for r in res:
            for b in r.boxes:
                out.append({"label": "person", "box": [float(v) for v in b.xyxy[0].tolist()],
                            "confidence": round(float(b.conf[0]), 4), "score_kind": self.score_kind})
        return out

    def info(self):
        return {**super().info(), "device": self.device}


def make_detector(vcfg: dict) -> Detector:
    if not vcfg.get("enabled", True) or vcfg["backend"] == "none":
        return Detector()
    want = vcfg["backend"]
    if want in ("yolo", "auto") and vcfg.get("yolo_weights"):
        try:
            from .gpu import select_device
            return YoloDetector(vcfg["yolo_weights"], select_device(vcfg["device"]),
                                max(0.01, float(vcfg["min_confidence"])))
        except Exception as e:
            if want == "yolo":
                raise
            log.warning("YOLO unavailable (%s); falling back to HOG", e)
    try:
        return HogDetector(int(vcfg["upscale"]), float(vcfg["min_confidence"]))
    except Exception as e:
        log.warning("OpenCV HOG unavailable (%s); detection disabled", e)
        return Detector()


def timed_detect(det: Detector, img) -> dict:
    t = time.perf_counter()
    dets = det.detect(img) if img is not None else []
    return {"detector": det.info(), "detections": dets,
            "inference_ms": round((time.perf_counter() - t) * 1000, 2),
            "statement": ("detections found" if dets else
                          "no detection above threshold - this does NOT establish that no person is present")}
