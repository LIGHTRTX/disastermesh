"""End-to-end: each deploy folder works on its own, copied out of the repository."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import pytest


def _copy(root, name, tmp_path):
    dst = tmp_path / name
    shutil.copytree(root / "deploy" / name, dst,
                    ignore=shutil.ignore_patterns(".venv", ".pio", "state", "logs", "data", "config.yaml", "__pycache__"))
    return dst


@pytest.mark.slow
def test_pi_gateway_sim_standalone(root, tmp_path):
    d = _copy(root, "raspberry_pi", tmp_path)
    env = dict(os.environ, PYTHONPATH=str(d / "src"))
    r = subprocess.run([sys.executable, "-m", "dmesh_gateway", "sim", "--duration", "5", "--fps", "2",
                        "--config", str(d / "config.example.yaml")], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "virtual laptop received" in r.stdout
    h = json.loads((d / "state/health.json").read_text())
    assert h["mode"] == "SIMULATED" and h["store"]["stored"] > 0


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.mark.slow
def test_laptop_receiver_sim_standalone(root, tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("uvicorn")
    d = _copy(root, "laptop_windows", tmp_path)
    port = _free_port()
    cfg = d / "config.yaml"
    cfg.write_text((d / "config.example.yaml").read_text().replace("port: 8765", f"port: {port}")
                   .replace("mode: ble", "mode: sim")
                   .replace("enabled: true           # optional", "enabled: false           # optional"))
    env = dict(os.environ, PYTHONPATH=str(d / "src"))
    p = subprocess.Popen([sys.executable, "-m", "dmesh_laptop", "run", "--duration", "15", "--config", str(cfg)],
                         cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        state = None
        for _ in range(60):
            time.sleep(0.5)
            try:
                state = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2))
                if len(state["frames"]) >= 3:
                    break
            except OSError:
                continue
        assert state and state["mode"] == "SIMULATED" and len(state["frames"]) >= 3, state
        fid = state["frames"][0]["id"]
        resp = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/frames/{fid}/image", timeout=5)
        assert resp.headers["X-Provenance"] in ("ORIGINAL_RECEIVED", "DETERMINISTIC_PARTIAL",
                                                "DETERMINISTIC_RECONSTRUCTION")
        html = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
        assert "DisasterMesh" in html
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
    saved = list((d / "data").glob("session-*/frames/*/unit_*.bin"))
    assert saved, "received units must be stored byte-exact for audit"


def test_no_wifi_fallback_anywhere(root):
    """The visual path must be BLE-only: no sockets/HTTP transports for frames in device code."""
    banned = ["WiFi.begin", "esp_wifi_start", "WiFiClient", "socket.socket(", "esp_http_client"]
    for path in list((root / "deploy").rglob("*.cpp")) + list((root / "deploy/esp32_cam/firmware").rglob("*.h")) \
            + list((root / "deploy/raspberry_pi/src").rglob("*.py")):
        text = path.read_text(errors="ignore")
        for b in banned:
            assert b not in text, f"{b} found in {path}"
