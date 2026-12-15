# Changelog

## [0.1.0] — 2026-12-15 (unreleased; pending hardware validation)
### Added
- MVE-BLE/1 protocol: specification, single-source constants, C and Python implementations,
  shared test vectors (packets, invalid packets, CRCs, units, bit-planes, telemetry lines).
- Reliability layer: fragmentation, reassembly, ACK/NACK, last-fragment probing, priorities, TTL,
  bounded queues, duplicate suppression, MTU HELLO, NACK trimming.
- ESP32-CAM firmware (NimBLE GATT server, sensor PID detection, PSRAM handling, JPEG and
  bit-plane modes, priority TX queue with re-fragmentation, AIMD pacing, back-pressure).
- Arduino Uno + MPU6050 firmware (calibration, WHO_AM_I, I²C timeout, DMT/1 lines with CRC).
- Raspberry Pi gateway: Bleak central, BlueZ D-Bus peripheral, SQLite store-and-forward, serial
  telemetry, health state, diagnostics, systemd unit, simulation mode.
- Windows receiver: BLE client, MVE decoding with provenance labels, audit storage, HOG/YOLO
  detection, optional Qwen via Ollama with guardrails, FastAPI dashboard, PowerShell scripts.
- Simulator with scenarios S01–S20 and packet-loss sweep; research experiments E1–E7.
- Test suite (unit, integration, cross-language, simulation, regression, end-to-end, device),
  `run_all_tests.py`, reports, packaging, CI workflows, documentation.
### Fixed
- See ENGINEERING_AUDIT.md §1 (A01–A14).
