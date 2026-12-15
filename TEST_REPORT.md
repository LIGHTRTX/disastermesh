# Test report

Generated 2026-12-15 08:55:44 by `scripts/generate_test_report.py` from `research/results/*.json`. Results are separated into **software**, **simulation**, **firmware build** and **physical hardware** categories; a category without results says so.

## 1. Software and build stages (`scripts/run_all_tests.py`)

Environment: Python 3.12.3 on Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.39 (x86_64); commit `fatal: Needed a single revision`; run at 2026-12-15T08:55:44.

| Stage | Result | Passed | Failed | Skipped | Time s |
|---|---|---|---|---|---|
| repository + configuration validation | PASS |  |  |  | 0.2 |
| unit | PASS | 64 | 0 | 0 | 0.7 |
| integration | PASS | 6 | 0 | 0 | 0.3 |
| protocol + cross-language (Python vectors, C harness, firmware host test) | PASS | 5 | 0 | 0 | 1.1 |
| simulation scenarios S01-S20 (SIMULATED) | PASS | 21 | 0 | 0 | 4.4 |
| regression | PASS | 10 | 0 | 0 | 0.4 |
| end-to-end (deploy folders copied and run standalone) | PASS | 3 | 0 | 0 | 9.8 |
| Raspberry Pi folder tests | PASS | 10 | 0 | 0 | 0.2 |
| laptop folder tests | PASS | 10 | 0 | 0 | 0.6 |
| Arduino folder host tests | PASS | 1 | 0 | 0 | 0.2 |
| static analysis (ruff) | PASS |  |  |  | 0.0 |
| deployment contract + script syntax | PASS |  |  |  | 1.0 |
| firmware build: esp32_cam (esp32cam_aithinker) | PASS |  |  |  | 2.3 |
| firmware build: arduino_uno (uno) | PASS |  |  |  | 1.4 |

## 2. Simulation (SIMULATED — production protocol code over simulated links)

Generated 2026-12-15T08:55:44+0000: **20/20 passed**.

| Scenario | Result | Checks |
|---|---|---|
| S01 A JPEG frame is transmitted successfully | PASS | frames delivered: ok (4); delivered bytes identical to camera output: ok (0); labelled ORIGINAL_RECEIVED: ok (None); camera received hop ACKs: ok (5) |
| S02 A JPEG is fragmented into BLE-compatible packets | PASS | mtu 64: fragment count: ok (257); mtu 64: every packet fits one ATT notification: ok (61); mtu 64: reassembled bytes identical: ok (None); mtu 185: fragment count: ok (60); mtu 185: every packet fits one ATT notification: ok (182); mtu 185: reassembled bytes identical: ok (None); mtu 247: fragment count: ok (44); mtu 247: every packet fits one ATT notification: ok (244); mtu 247: reassembled bytes identical: ok (None); mtu 512: fragment count: ok (20); mtu 512: every packet fits one ATT notification: ok (509); mtu 512: reassembled bytes identical: ok (None) |
| S03 Packets arrive out of order | PASS | frames delivered despite reordering: ok (7); no corrupted frames: ok (0) |
| S04 Packets are lost | PASS | losses occurred: ok (46); NACK/retransmission used: ok (47); frames recovered: ok ([9, 10]); no corrupted frames: ok (0) |
| S05 Duplicate packets arrive | PASS | duplicates were injected: ok (None); duplicates detected at gateway: ok (110); each frame delivered once and intact: ok ([7, 0]) |
| S06 Laptop disconnects while Pi continues receiving | PASS | no deliveries while laptop is down: ok (None); gateway kept receiving and ACKing camera: ok (8); units buffered in store: ok (9) |
| S07 Laptop reconnects and receives buffered information | PASS | buffer drained: ok (0); all buffered units delivered: ok ([9, 9]); same-priority units delivered oldest first: ok ([3, 4, 5, 6, 7, 8, 9, 10, 11]); no corruption: ok (None) |
| S08 Refinement arrives after the base frame | PASS | base delivered first as DETERMINISTIC_PARTIAL: ok ([[1, 'DETERMINISTIC_PARTIAL', 'awaiting_refinement'], [1, 'ORIGINAL_RECEIVED', 'complete']]); refinement applied afterwards -> ORIGINAL_RECEIVED: ok ([[1, 'DETERMINISTIC_PARTIAL', 'awaiting_refinement'], [1, 'ORIGINAL_RECEIVED', 'complete']]); exact reconstruction: ok (None) |
| S09 Refinement arrives with the wrong frame ID | PASS | mismatched refinement rejected: ok ({'rx_packets': 120, 'rx_bytes': 26012, 'invalid': 2, 'dup_seq': 0, 'units': 5, 'unit_errors': 0, 'refine_rejected': 2, 'keyframe_requests': 0, 'telemetry': 0, 'invalid_reasons': {'REFINE_FRAME_MISMATCH': 1, 'REFINE_BASE_CRC_MISMATCH': 1}}); frame 2 untouched (still partial): ok (None); refinement for a different base (CRC) rejected: ok (None); frame 1 still partial: ok (None); correct refinement still accepted: ok (None) |
| S10 A temporal reference frame is lost | PASS | delta with missing reference not displayed: ok (None); keyframe requested: ok (None); recovered with new keyframe: ok (None); recovered frame matches encoder reconstruction (no drift): ok (50.655626844859725); camera received relayed keyframe request: ok ([['keyframe_request', 5], ['keyframe_request', 7]]); stream decodes again after recovery: ok (complete) |
| S11 BLE throughput drops below the input bitrate | PASS | camera skipped captures (adaptive frame rate): ok (70); camera queue bounded: ok (5); frames still delivered: ok (5) |
| S12 Gateway queue reaches its configured limit | PASS | store never exceeds limit: ok (5); overflow handled by eviction: ok ({'stored': 16, 'evicted': 11, 'rejected': 0, 'expired': 0, 'removed': 0, 'restored': 0}); oldest evicted first; most recent 5 retained: ok ([[12, 13, 14, 15, 16], [12, 13, 14, 15, 16]]); critical item never evicted by low-priority flood: ok (None) |
| S13 System restarts after a simulated crash | PASS | buffered units restored from disk: ok (6); restored units delivered after restart: ok ([6, 6]); store empty after delivery: ok (None) |
| S14 Decoder receives incomplete visual information | PASS | truncated latent decodes deterministically: ok (None); incomplete latents yield lower fidelity: ok ([32.072626327298515, 36.094731539560705]); learned decode labelled DETERMINISTIC_RECONSTRUCTION, never ORIGINAL: ok (None); MSB-only frame labelled DETERMINISTIC_PARTIAL: ok (None); receiver without model refuses latent unit: ok ({'NO_LATENT_MODEL': 1}) |
| S15 Arduino telemetry arrives during image transmission | PASS | all telemetry delivered: ok ([80, 80]); images delivered concurrently: ok (10); telemetry not reported as position: ok (None) |
| S16 ESP32-CAM disconnects and reconnects | PASS | transfer resumes after reconnect: ok (7); no corrupted frames: ok (0); reboot gets a new session id; frames from both sessions kept apart: ok ({125, 126}) |
| S17 A malformed packet is received | PASS | gateway rejected malformed packets: ok ({'BAD_MAGIC': 46, 'TOO_SHORT': 4, 'BAD_CRC': 1, 'PAYLOAD_TOO_LARGE': 1}); receiver rejected malformed packets: ok (None); normal traffic unaffected: ok ([5, 0]) |
| S18 An invalid protocol version is received | PASS | gateway reports BAD_VERSION: ok (None); receiver reports BAD_VERSION: ok (None); nothing reassembled: ok (None) |
| S19 A frame expires before completion | PASS | partial existed: ok (None); partial expired and was discarded: ok (None); nothing incomplete forwarded: ok (None); undelivered buffered unit expires per TTL: ok (None) |
| S20 Receiver recovers after a corrupted keyframe | PASS | corrupted keyframe rejected by unit CRC: ok (None); corrupted keyframe not ACKed (sender will retransmit): ok (None); dependent delta not displayed: ok (None); recovered after fresh keyframe: ok (None) |

### Packet-loss sweep (SIMULATED link rates, not BLE measurements)

Content: JPEG q12 320x240 synthetic, 0.5 fps.

| link B/s | loss | frames delivered | median latency s | p95 latency s | camera retx | goodput B/s |
|---|---|---|---|---|---|---|
| 5000 | 0.0 | 15/15 | 5.55 | 6.68 | 0 | 2864.84 |
| 5000 | 0.05 | 15/15 | 8.88 | 11.49 | 161 | 2864.84 |
| 5000 | 0.1 | 15/15 | 11.57 | 18.16 | 263 | 2864.84 |
| 5000 | 0.2 | 13/15 | 14.59 | 20.71 | 428 | 2481.2 |
| 5000 | 0.3 | 4/15 | 35.76 | 41.24 | 616 | 763.22 |
| 20000 | 0.0 | 15/15 | 1.24 | 1.25 | 0 | 2864.84 |
| 20000 | 0.05 | 15/15 | 1.91 | 2.48 | 46 | 2864.84 |
| 20000 | 0.1 | 15/15 | 2.43 | 2.66 | 81 | 2864.84 |
| 20000 | 0.2 | 15/15 | 3.29 | 3.77 | 193 | 2864.84 |
| 20000 | 0.3 | 12/15 | 10.15 | 25.47 | 798 | 2292.6 |

## 3. MVE research experiments

Dataset: **SYNTHETIC (procedurally generated, not camera data)**, 12 frames; generated 2026-12-15T08:38:08. Full tables: `research/results/mve_experiments.md`.

Not computed: LPIPS (requires PyTorch + LPIPS weights); human-detection recall / false-negative rate (requires a labelled human dataset); physical BLE throughput (requires hardware; see TEST_REPORT.md)


## 4. Physical hardware tests

**None recorded.** No physical device was connected during any test run. Hardware status:

| Item | Status |
|---|---|
| ESP32-CAM firmware on a board (camera init, sensor PID, PSRAM, BLE advertising, throughput) | IMPLEMENTED BUT NOT HARDWARE-TESTED |
| Arduino Uno + MPU6050 firmware on hardware | IMPLEMENTED BUT NOT HARDWARE-TESTED |
| Raspberry Pi 5: BlueZ GATT server/advertising, Bleak central, concurrent roles, serial | IMPLEMENTED BUT NOT HARDWARE-TESTED |
| Windows BLE central to the gateway | IMPLEMENTED BUT NOT HARDWARE-TESTED (adapter present, radio reported not ready) |
| Measured BLE throughput / range / latency | NOT MEASURED |
| GPU (CUDA) detector | IMPLEMENTED BUT NOT HARDWARE-TESTED |
| GPS, thermal, drone | ADDITIONAL HARDWARE REQUIRED |

Procedures: `tools/hardware_diagnostics/README.md`, `RELEASE_CHECKLIST.md`.

## 5. Manually executed platform checks

Recorded in ENGINEERING_AUDIT.md / DEPLOYMENT.md §6 (Windows 11 PowerShell 5.1 install/run/stop from a clean copy; Pi folder install/configure/run in simulation mode on Linux).
