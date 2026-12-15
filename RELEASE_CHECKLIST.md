# Release checklist

Tick each item with evidence (file, log, or result JSON). Software items are automated;
hardware items need the physical devices and **must not be ticked from simulation results**.

## A. Software (automated: `python scripts/build_release.py`)
- [ ] `python scripts/run_all_tests.py` — all stages PASS, skipped stages explained in TEST_REPORT.md
- [ ] generated constants, vectors and device copies current (`--check` scripts)
- [ ] ESP32 and Arduino firmware build without warnings in project files
- [ ] no secrets, datasets or model weights tracked (`scripts/validate_repository.py`)
- [ ] CHANGELOG.md updated, version tagged

## B. Arduino Uno + MPU6050
- [ ] wiring checked against HARDWARE_CONNECTIONS.md §3 (breakout regulator verified)
- [ ] `$DMB` shows WHO_AM_I 0x68 (or documented clone value)
- [ ] `serial_telemetry_check.py` PASS (rate ≈ 20 Hz, 0 parse errors) → `physical_arduino_serial_*.json`
- [ ] motion during calibration is flagged; `c` recalibrates

## C. ESP32-CAM
- [ ] board variant identified; pin profile verified or CUSTOM profile written
- [ ] boot log: camera init OK, sensor PID recorded, PSRAM status recorded
- [ ] advertising visible (nRF Connect or `diagnose.sh`), MTU ≥ 185 negotiated with the Pi
- [ ] measured TX bytes/s recorded (serial `tx` line, and `ble_throughput_probe.py`)
- [ ] 30-minute soak: no reset/brown-out, heap stable

## D. Raspberry Pi 5
- [ ] `./install.sh`, `./configure.sh` on Raspberry Pi OS Bookworm
- [ ] `./diagnose.sh` all PASS
- [ ] `./diagnose.sh --full --hold 600`: camera and laptop connections held simultaneously
      (or second adapter configured and re-tested)
- [ ] laptop disconnected 10 min while camera streams: units buffered, delivered in priority order on reconnect
- [ ] gateway restart with buffered units: restored and delivered
- [ ] Arduino telemetry visible on the laptop dashboard

## E. Windows laptop
- [ ] `install.ps1`, `configure.ps1`, `diagnose.ps1` on the field laptop (Bluetooth ON)
- [ ] BLE scan finds `DMESH-GW`; receiver connects, frames shown as ORIGINAL_RECEIVED
- [ ] received unit bytes in `data/` match camera output (CRC in metadata)
- [ ] detector timing recorded; optional GPU path verified by `diagnose.ps1`
- [ ] optional: Qwen model installed, guardrail behaviour spot-checked

## F. End-to-end field test
- [ ] camera → Pi → laptop at realistic distance; measured latency and frame rate recorded
- [ ] keyframe recovery after forced loss (temporal mode, if enabled)
- [ ] results saved as `research/results/physical_*.json` and summarised in TEST_REPORT.md
- [ ] README status table updated only for items with physical evidence
