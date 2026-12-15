"""Laptop receiver configuration (YAML), with validation. Relative paths resolve against
deploy/laptop_windows so the app behaves the same from any working directory."""
from __future__ import annotations

import copy
import ipaddress
from pathlib import Path
from urllib.parse import urlparse

DEPLOY_DIR = Path(__file__).resolve().parents[2]

DEFAULTS = {
    "mode": "ble",
    "ble": {"gateway_address": "", "adapter": "", "scan_timeout_s": 10.0,
            "reconnect_backoff_s": [1, 2, 5, 10], "status_poll_s": 5.0},
    "receiver": {"max_frames": 300, "refine_wait_s": 30.0, "latent_model": ""},
    "storage": {"dir": "data", "save_frames": True},
    "vision": {"enabled": True, "backend": "auto", "yolo_weights": "", "device": "auto",
               "min_confidence": 0.0, "upscale": 2},
    "qwen": {"enabled": True, "host": "http://127.0.0.1:11434", "model": "", "timeout_s": 60.0,
             "allow_remote_host": False},
    "api": {"host": "127.0.0.1", "port": 8765},
    "logging": {"dir": "logs", "level": "INFO"},
    "sim": {"fps": 1.0, "camera_mode": "jpeg", "link_bytes_per_s": 20000, "loss": 0.02},
}


class ConfigError(ValueError):
    pass


def _merge(base, over, path=""):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k not in base:
            raise ConfigError(f"unknown config key {path}{k}")
        if isinstance(base[k], dict):
            if not isinstance(v, dict):
                raise ConfigError(f"{path}{k} must be a mapping")
            out[k] = _merge(base[k], v, f"{path}{k}.")
        else:
            out[k] = v
    return out


def _is_loopback(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate(c: dict) -> dict:
    def need(cond, msg):
        if not cond:
            raise ConfigError(msg)
    need(c["mode"] in ("ble", "sim"), "mode must be 'ble' or 'sim'")
    need(float(c["ble"]["scan_timeout_s"]) > 0, "ble.scan_timeout_s > 0")
    need(isinstance(c["ble"]["reconnect_backoff_s"], list) and c["ble"]["reconnect_backoff_s"],
         "ble.reconnect_backoff_s list")
    need(10 <= int(c["receiver"]["max_frames"]) <= 100000, "receiver.max_frames 10..100000")
    need(c["vision"]["backend"] in ("auto", "hog", "yolo", "none"), "vision.backend auto|hog|yolo|none")
    need(c["vision"]["device"] in ("auto", "cpu", "cuda"), "vision.device auto|cpu|cuda")
    need(1 <= int(c["vision"]["upscale"]) <= 4, "vision.upscale 1..4")
    need(_is_loopback(c["qwen"]["host"]) or c["qwen"]["allow_remote_host"],
         "qwen.host must be loopback (local-only operation) unless qwen.allow_remote_host is true")
    need(1 <= int(c["api"]["port"]) <= 65535, "api.port 1..65535")
    need(c["api"]["host"] in ("127.0.0.1", "localhost", "::1"),
         "api.host must be a loopback address: the dashboard has no authentication and must not "
         "be exposed on a network")
    need(c["logging"]["level"] in ("DEBUG", "INFO", "WARNING", "ERROR"), "logging.level")
    need(c["sim"]["camera_mode"] in ("jpeg", "bitplane", "temporal"), "sim.camera_mode jpeg|bitplane|temporal")
    need(0 <= float(c["sim"]["loss"]) < 0.5, "sim.loss 0..0.5")
    need(float(c["sim"]["fps"]) > 0, "sim.fps > 0")
    return c


def resolve(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else DEPLOY_DIR / q


def load(path=None) -> dict:
    import yaml
    data = {}
    if path:
        p = Path(path)
        if not p.exists():
            raise ConfigError(f"config not found: {p}")
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ConfigError("config root must be a mapping")
    return validate(_merge(DEFAULTS, data))
