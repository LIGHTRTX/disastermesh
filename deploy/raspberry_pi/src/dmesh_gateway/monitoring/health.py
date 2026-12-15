"""Explicit health state for the gateway, written atomically to a JSON file."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

# Explicit system health states (documented in ARCHITECTURE.md)
OK = "OK"                      # camera + laptop connected, store below 80 %
DEGRADED = "DEGRADED"          # one link down or store >= 80 % or recent invalid traffic
BUFFERING = "BUFFERING"        # laptop down, camera up: storing for later delivery
ISOLATED = "ISOLATED"          # both links down
FAULT = "FAULT"                # internal error


def classify(h: dict) -> str:
    up, down = h["upstream_connected"], h["downstream_connected"]
    st = h["store"]
    fill = max(st["items"] / max(1, st["capacity_items"]), st["bytes"] / max(1, st["capacity_bytes"]))
    if not up and not down:
        return ISOLATED
    if up and not down:
        return BUFFERING
    if not up or fill >= 0.8:
        return DEGRADED
    return OK


def write(path: Path, engine, extra: dict | None = None) -> dict:
    h = engine.health()
    h["state"] = classify(h)
    h["time"] = time.time()
    h.update(extra or {})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(h, indent=1, default=str))
    os.replace(tmp, path)
    return h
