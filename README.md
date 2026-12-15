# DisasterMesh

**Infrastructure-independent disaster search-and-rescue communication and visual intelligence.**

When cellular networks, Wi-Fi and the internet are gone, rescue teams still need to see what a
field camera sees and know where motion and survivors may be. DisasterMesh moves low-bandwidth
images and sensor telemetry **over Bluetooth Low Energy only**, through a store-and-forward
gateway, to a laptop that reconstructs the images, runs human detection and presents everything
on a local rescue dashboard — without any internet connection at runtime.

> This repository is a **ground-based communication prototype + simulator**. It is not an
> autonomous drone network. Physical hardware validation is still pending (see the status
> table). Human operators remain responsible for every rescue decision.

## Architecture

```
 ESP32-CAM  ──BLE──▶  Raspberry Pi 5  ──BLE──▶  Windows laptop
 (camera,            (store-and-forward        (reassembly, MVE decode,
  MVE-BLE/1           gateway, buffering,       progressive/temporal reconstruction,
  peripheral)         Pi = central + peripheral) human detection, optional Qwen,
                          ▲                      local dashboard)
 Arduino Uno + MPU6050 ─USB serial─┘
```
Protocol: [MVE-BLE/1](shared/protocol/MVE-BLE-1.md) — one canonical spec, C and Python
implementations proven byte-identical by shared test vectors. Details: [ARCHITECTURE.md](ARCHITECTURE.md).

## Capabilities and status

| Component | Status |
|---|---|
| MVE-BLE/1 protocol (C + Python), cross-language vectors | IMPLEMENTED AND TESTED |
| Fragmentation, reassembly, ACK/NACK, retransmission, priorities, expiry, bounded queues | IMPLEMENTED AND TESTED (software + simulation) |
| Store-and-forward gateway engine with SQLite persistence | IMPLEMENTED AND TESTED (software + simulation) |
| Simulation scenarios S01–S20 | SIMULATED — 20/20 pass |
| ESP32-CAM firmware (camera, sensor ID, PSRAM, NimBLE GATT server, TX queue, adaptation) | IMPLEMENTED BUT NOT HARDWARE-TESTED (builds) |
| Arduino Uno + MPU6050 firmware | IMPLEMENTED BUT NOT HARDWARE-TESTED (builds) |
| Raspberry Pi gateway: BLE central (Bleak) + peripheral (BlueZ D-Bus) + serial | IMPLEMENTED BUT NOT HARDWARE-TESTED; `sim` mode tested |
| Concurrent central + peripheral on the Pi 5 controller | NOT YET MEASURED — diagnostic provided |
| Windows receiver, dashboard, storage, CPU detector | IMPLEMENTED AND TESTED on Windows in simulation mode; BLE link not hardware-tested |
| MVE: JPEG, 6/4-MSB, progressive bit-planes (exact), temporal prediction, learned linear latent | IMPLEMENTED AND TESTED (software, synthetic data) |
| Non-linear neural MVE encoder/decoder | NOT IMPLEMENTED |
| GPU (CUDA) detector path | IMPLEMENTED BUT NOT HARDWARE-TESTED (optional install) |
| Qwen via Ollama with guardrails | IMPLEMENTED AND TESTED with a fake model; no Qwen model installed here |
| GPS, thermal camera, drone integration | ADDITIONAL HARDWARE REQUIRED |
| BLE link encryption / authentication | NOT IMPLEMENTED |

## Quick start (no hardware)

```bash
python3 -m venv .venv && . .venv/bin/activate      # Windows: py -3.11 -m venv .venv; .venv\Scripts\activate
pip install -r requirements-dev.txt
python scripts/run_all_tests.py                    # everything that can run on this machine
python simulation/run_scenarios.py                 # S01-S20, SIMULATED
cd deploy/laptop_windows && PYTHONPATH=src python -m dmesh_laptop run --sim   # dashboard http://127.0.0.1:8765/
```

## Device deployment
Each device folder is self-contained — clone, `cd` into it, follow its README:

| Device | Folder | Commands |
|---|---|---|
| ESP32-CAM | [`deploy/esp32_cam`](deploy/esp32_cam/README.md) | `./install.sh && ./build.sh && ./flash.sh` |
| Raspberry Pi 5 | [`deploy/raspberry_pi`](deploy/raspberry_pi/README.md) | `./install.sh && ./configure.sh && ./diagnose.sh && ./run.sh` |
| Windows laptop | [`deploy/laptop_windows`](deploy/laptop_windows/README.md) | `.\install.ps1; .\configure.ps1; .\diagnose.ps1; .\run.ps1` |
| Arduino Uno | [`deploy/arduino_uno`](deploy/arduino_uno/README.md) | `./install.sh && ./flash.sh` |

Full instructions: [DEPLOYMENT.md](DEPLOYMENT.md). Wiring: [HARDWARE_CONNECTIONS.md](HARDWARE_CONNECTIONS.md).

## Repository layout
```
shared/        protocol spec + constants (single source), C and Python reference code, test vectors
deploy/        one self-contained folder per device (shared code is copied in and verified)
simulation/    network simulator, scenarios S01-S20, packet-loss sweep, hardware mocks
research/      MVE experiments E1-E7, results (machine-readable), methodology
tools/         protocol validator/generators, hardware diagnostics, env check, benchmarks, deploy validator
tests/         unit, integration, cross-language, simulation, regression, end-to-end
scripts/       run_all_tests, validate_repository, generate_test_report, package_devices, build_release
```

## Testing
`python scripts/run_all_tests.py` runs repository validation, config validation, unit/integration/
regression/end-to-end tests, cross-language vectors (C compiler), simulation, static analysis,
deployment-script checks and firmware builds (if PlatformIO is installed), then writes
[TEST_REPORT.md](TEST_REPORT.md). Software, simulated, firmware-build and physical-hardware
results are kept separate; nothing physical is marked as passed by CI.

## Known limitations
See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) — notably: no hardware validation yet, no BLE
security, measured BLE throughput unknown, the MVE research codecs do not beat JPEG on the
synthetic data used so far, and HOG is a weak detector for disaster scenes.

## Safety statement
AI outputs are machine-generated observations. Reconstructed or estimated imagery is labelled
and never presented as original evidence. The absence of a detection is never reported as the
absence of a person. Human operators make all rescue decisions.

License: see [LICENSE](LICENSE).
