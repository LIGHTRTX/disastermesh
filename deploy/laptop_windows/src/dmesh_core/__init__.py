"""DisasterMesh core: MVE-BLE/1 protocol, link layer, store-and-forward, MVE codecs.

Canonical copy lives in shared/python/dmesh_core. Device folders carry verified copies
(see scripts/sync_shared.py); tests fail if a copy drifts from the canonical source.
"""
from . import constants  # noqa: F401

__version__ = "0.1.0"
PROTOCOL = f"MVE-BLE/{constants.PROTOCOL_VERSION}"
