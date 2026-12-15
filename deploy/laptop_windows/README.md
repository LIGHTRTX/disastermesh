# Windows laptop receiver, MVE decoder and rescue dashboard

Status: install + simulation mode **IMPLEMENTED AND TESTED** on Windows 11 / PowerShell 5.1 /
Python 3.11 (clean copy of this folder). BLE link to the Pi **IMPLEMENTED BUT NOT HARDWARE-TESTED**.

## What it does
- BLE central (Bleak/WinRT) to the Raspberry Pi gateway; reports its MTU (`HELLO_MTU`), receives
  notifications, sends ACK/NACK/keyframe requests, reads the gateway's buffer/health characteristic.
- Reassembly, protocol validation, MVE decoding (JPEG, bit-plane base/refinement, temporal residual,
  learned linear latent), progressive refinement, keyframe recovery.
- Stores every received unit **byte-exact** with metadata (`data/session-*/frames/...`) for audit.
- Human detection (replaceable backend: OpenCV HOG on CPU by default; optional YOLO on CUDA).
- Optional Qwen (Ollama) observations with code-enforced guardrails. Works without Ollama.
- Local dashboard at `http://127.0.0.1:8765/` (loopback only).

Every image is labelled **ORIGINAL_RECEIVED**, **DETERMINISTIC_PARTIAL**,
**DETERMINISTIC_RECONSTRUCTION** or **AI_ESTIMATED**. "No detection" is never presented as
"nobody present".

## Install and run (PowerShell, from this folder)
```powershell
cd deploy\laptop_windows
powershell -ExecutionPolicy Bypass -File .\install.ps1     # or .\install.ps1 if scripts are allowed
.\configure.ps1
.\diagnose.ps1
.\run.ps1 -Sim             # SIMULATED camera + gateway, dashboard at http://127.0.0.1:8765/
.\run.ps1                  # real BLE (set mode: ble in config.yaml)
.\run.ps1 -Background ; .\stop.ps1
```
If PowerShell refuses to run scripts: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
(or prefix each command with `powershell -ExecutionPolicy Bypass -File`).

Requirements: Windows 10/11 x64, Python 3.10–3.12 64-bit (python.org installer + `py` launcher),
a Bluetooth LE adapter switched **on** for BLE mode. No GPU required.

### Optional GPU detector
`.\install.ps1 -Gpu` installs PyTorch (CUDA 12.4 wheels) + ultralytics **only if `nvidia-smi`
works**, and verifies CUDA with a real kernel launch. Download YOLO weights yourself (see
`models/README.md`), set `vision.backend: yolo` and `vision.yolo_weights`. `diagnose.ps1` shows
the GPU, the PyTorch CUDA status and the device actually selected.

### Optional Qwen
Install Ollama, then e.g. `ollama pull qwen2.5:3b` (text) or a vision-capable Qwen model.
The app picks the first installed model whose name contains `qwen` (or `qwen.model`), detects
whether it reports the `vision` capability, and sends images only if it does. Qwen never sees
anything but verified facts (detections with measured scores, IMU telemetry, provenance); output
mentioning coordinates/GPS, identities or numbers not in the facts is **withheld**.

## Code map
| Path | Purpose |
|---|---|
| `src/dmesh_laptop/__main__.py` | `run [--sim]`, `diagnose`, `check-config` |
| `src/dmesh_laptop/ble/client.py` | Bleak central, reconnects, MTU HELLO, status reads |
| `src/dmesh_laptop/pipeline.py` | receiver → storage → detection → dashboard state |
| `src/dmesh_laptop/vision/` | detectors (HOG, YOLO), GPU/CUDA detection |
| `src/dmesh_laptop/qwen/ollama.py` | Ollama client, capability check, guardrails |
| `src/dmesh_laptop/api/server.py`, `dashboard/static/index.html` | FastAPI + dashboard |
| `src/dmesh_laptop/sim_source.py` | SIMULATED in-process camera + gateway |
| `src/dmesh_core/` | protocol, reassembly (`link.py`), reconstruction/MVE (`receiver.py`, `bitplane.py`, `latent.py`), temporal (`temporal.py`) — **copy** of `shared/python/dmesh_core` |

## Troubleshooting
| Symptom | Fix |
|---|---|
| `No suitable Python runtime found` | install 64-bit Python 3.10–3.12 from python.org |
| `The device is not ready for use` in BLE scan | turn Bluetooth on (Settings → Bluetooth) |
| gateway not found | Pi running `./run.sh`? Pi `diagnose.sh` advertising PASS? |
| detector `none` | OpenCV missing or ≥ 5 (no `HOGDescriptor`); reinstall requirements |
| dashboard unreachable | port 8765 in use → change `api.port` |
| pip retries to unknown hosts | a global pip config adds extra indexes (`pip config list`) |
