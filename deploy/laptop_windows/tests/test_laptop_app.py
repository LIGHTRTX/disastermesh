"""Laptop receiver tests: config, guardrails, detector selection, API."""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "src"))

from dmesh_laptop import config  # noqa: E402
from dmesh_laptop.qwen.ollama import LABEL, QwenAssistant, check_output, pick_model  # noqa: E402


def test_template_valid():
    assert config.load(HERE / "config.example.yaml")["api"]["host"] == "127.0.0.1"


@pytest.mark.parametrize("bad", [{"api": {"host": "0.0.0.0"}}, {"qwen": {"host": "http://10.0.0.5:11434"}},
                                 {"vision": {"backend": "magic"}}, {"mode": "wifi"}, {"sim": {"loss": 0.9}}])
def test_invalid_configs(bad):
    with pytest.raises(config.ConfigError):
        config.validate(config._merge(config.DEFAULTS, bad))


def test_guardrails():
    facts = {"detections": [{"confidence": 0.82, "score_kind": "x"}], "frame": {"frame_id": 12}}
    assert check_output("One person detected with score 0.82 in frame 12.", facts) == []
    assert any("coordinates" in v for v in check_output("Person at latitude 12.97", facts))
    assert any("number not present" in v for v in check_output("Confidence 97%", facts))
    assert any("identify" in v for v in check_output("The person is called John", facts))


class FakeClient:
    def __init__(self, reply, models):
        self.reply, self._models = reply, models

    def available(self):
        return True, "0.0-test"

    def models(self):
        return self._models

    def chat(self, model, user, image_png=None):
        self.sent_image = image_png
        return self.reply


def test_qwen_optional_and_guarded():
    cfg = config.load(None)["qwen"]
    q = QwenAssistant(cfg, FakeClient("x", [{"name": "llama3", "capabilities": [], "is_qwen": False}]))
    assert not q.probe()["available"]
    assert q.summarize({"a": 1})["available"] is False
    fc = FakeClient("Detector found one person, score 0.5. GPS 12.3, 45.6",
                    [{"name": "qwen2.5:3b", "capabilities": ["completion"], "is_qwen": True}])
    q = QwenAssistant(cfg, fc)
    st = q.probe()
    assert st["available"] and not st["vision"]
    out = q.summarize({"detections": [{"confidence": 0.5}]}, image_png=b"png")
    assert out["label"] == LABEL and not out["accepted"] and out["text"] is None
    assert fc.sent_image is None  # text-only model never receives the image
    assert pick_model([{"name": "qwen2.5vl", "is_qwen": True}], "") is not None


def test_detector_selection():
    from dmesh_laptop.vision.detector import Detector, make_detector, timed_detect
    import numpy as np
    d = make_detector({"enabled": False, "backend": "auto"})
    assert type(d) is Detector
    r = timed_detect(d, np.zeros((8, 8, 3), np.uint8))
    assert "does NOT establish" in r["statement"]
    cv2 = pytest.importorskip("cv2")
    if hasattr(cv2, "HOGDescriptor"):
        h = make_detector({"enabled": True, "backend": "hog", "upscale": 2, "min_confidence": 0, "device": "cpu",
                           "yolo_weights": ""})
        assert h.name == "opencv-hog-svm"


def test_api_with_testclient():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from dmesh_core.camera_sim import SimCamera
    from dmesh_core.gateway import GatewayEngine
    from dmesh_core.store import StoreForwardQueue
    from dmesh_laptop.api.server import create_app
    from dmesh_laptop.pipeline import Pipeline
    cfg = config.load(None)
    cfg["storage"]["save_frames"] = False
    cfg["vision"]["enabled"] = False
    p = Pipeline(cfg, "SIMULATED")
    cam, gw = SimCamera(), GatewayEngine(StoreForwardQueue())
    gw.upstream_connection(True)
    gw.downstream_connection(True, 247)
    cam.capture(0.0)
    for _ in range(400):
        if (r := cam.next_packet(0)) is not None:
            gw.on_upstream_bytes(r, 0)
        while (r := gw.pop_upstream()) is not None:
            cam.on_control_bytes(r, 0)
        if (r := gw.next_downstream(0)) is not None:
            p.rx.on_bytes(r, 0)
        while (r := p.rx.pop_outgoing()) is not None:
            gw.on_downstream_bytes(r, 0)
    c = TestClient(create_app(p))
    s = c.get("/api/state").json()
    assert s["mode"] == "SIMULATED" and len(s["frames"]) == 1
    fid = s["frames"][0]["id"]
    img = c.get(f"/api/frames/{fid}/image")
    assert img.status_code == 200 and img.headers["x-provenance"] == "ORIGINAL_RECEIVED"
    assert img.content == cam.history[(1, 0)][16:]  # exact received JPEG bytes
    assert c.get("/api/frames/abc/image").status_code == 400
    assert c.get("/static/../../config.py").status_code == 404
    assert c.post(f"/api/frames/{fid}/qwen").status_code == 503
    assert "DisasterMesh" in c.get("/").text
