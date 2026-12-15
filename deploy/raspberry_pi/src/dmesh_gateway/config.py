"""Gateway configuration: load YAML, apply defaults, validate, resolve paths.

Relative paths are resolved against the deployment directory (deploy/raspberry_pi),
never the current working directory, so the gateway behaves the same however started.
"""
from __future__ import annotations

import copy
from pathlib import Path

DEPLOY_DIR = Path(__file__).resolve().parents[2]

DEFAULTS = {
    "node": {"gateway_node_id": 32, "session_id": 0, "telemetry_node_id": 48},
    "ble": {
        "adapter_upstream": "hci0",
        "adapter_downstream": "hci0",
        "camera_address": "",
        "camera_name_prefix": "DMESH-CAM",
        "gateway_name": "DMESH-GW-01",
        "scan_timeout_s": 10.0,
        "reconnect_backoff_s": [1, 2, 5, 10],
        "downstream_packet_interval_ms": 8,
        "assumed_downstream_mtu": 185,
    },
    "serial": {"enabled": True, "port": "auto", "baud": 115200},
    "store": {"path": "state/gateway.sqlite", "max_items": 256, "max_bytes": 8388608,
              "ttl_s": {"low": 60, "normal": 300, "high": 900, "critical": 3600},
              "max_telemetry_items": 64},
    "logging": {"dir": "logs", "level": "INFO"},
    "health": {"file": "state/health.json", "interval_s": 2.0},
}

LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}


class ConfigError(ValueError):
    pass


def _merge(base: dict, over: dict, path="") -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k not in base:
            raise ConfigError(f"unknown config key {path}{k}")
        if isinstance(base[k], dict) and k != "ttl_s":
            if not isinstance(v, dict):
                raise ConfigError(f"{path}{k} must be a mapping")
            out[k] = _merge(base[k], v, f"{path}{k}.")
        else:
            out[k] = v
    return out


def validate(cfg: dict) -> dict:
    def need(cond, msg):
        if not cond:
            raise ConfigError(msg)

    n = cfg["node"]
    for k in ("gateway_node_id", "telemetry_node_id"):
        need(isinstance(n[k], int) and 1 <= n[k] <= 254, f"node.{k} must be 1..254")
    need(isinstance(n["session_id"], int) and 0 <= n["session_id"] <= 255, "node.session_id 0..255 (0=random)")
    b = cfg["ble"]
    for k in ("adapter_upstream", "adapter_downstream"):
        need(isinstance(b[k], str) and b[k].startswith("hci"), f"ble.{k} must look like hciN")
    need(float(b["scan_timeout_s"]) > 0, "ble.scan_timeout_s > 0")
    need(isinstance(b["reconnect_backoff_s"], list) and b["reconnect_backoff_s"], "ble.reconnect_backoff_s list")
    need(0 <= int(b["downstream_packet_interval_ms"]) <= 1000, "ble.downstream_packet_interval_ms 0..1000")
    need(64 <= int(b["assumed_downstream_mtu"]) <= 517, "ble.assumed_downstream_mtu 64..517")
    s = cfg["serial"]
    need(isinstance(s["enabled"], bool), "serial.enabled bool")
    need(int(s["baud"]) in (9600, 19200, 38400, 57600, 115200), "serial.baud unsupported")
    st = cfg["store"]
    need(1 <= int(st["max_items"]) <= 100000, "store.max_items 1..100000")
    need(1024 <= int(st["max_bytes"]) <= 1 << 31, "store.max_bytes 1KiB..2GiB")
    need(set(st["ttl_s"]) == {"low", "normal", "high", "critical"}, "store.ttl_s needs low/normal/high/critical")
    need(all(float(v) > 0 for v in st["ttl_s"].values()), "store.ttl_s values > 0")
    need(cfg["logging"]["level"] in LEVELS, f"logging.level one of {sorted(LEVELS)}")
    need(float(cfg["health"]["interval_s"]) > 0, "health.interval_s > 0")
    return cfg


def resolve(p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else (DEPLOY_DIR / q)


def load(path: str | Path | None) -> dict:
    import yaml

    data = {}
    if path:
        p = Path(path)
        if not p.exists():
            raise ConfigError(f"config file not found: {p}")
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ConfigError("config root must be a mapping")
    return validate(_merge(DEFAULTS, data))


def ttl_by_priority(cfg: dict) -> dict:
    t = cfg["store"]["ttl_s"]
    return {0: float(t["low"]), 1: float(t["normal"]), 2: float(t["high"]), 3: float(t["critical"])}
