# DisasterMesh architecture

## 1. Device responsibilities

| Device | Responsibilities | Code |
|---|---|---|
| ESP32-CAM | capture, sensor identification, unit encoding (JPEG / bit-plane), MVE-BLE/1 GATT server, reliable priority TX queue, adaptation, diagnostics | `deploy/esp32_cam/firmware` |
| Raspberry Pi 5 | BLE central to camera, BLE peripheral to laptop, validation, reassembly, dedup, persistent store-and-forward, expiry, re-fragmentation, Arduino serial ingest, health | `deploy/raspberry_pi/src` |
| Windows laptop | BLE central to gateway, reassembly, MVE decode, progressive + temporal reconstruction, provenance labelling, audit storage, human detection, optional Qwen, FastAPI + dashboard | `deploy/laptop_windows/src` |
| Arduino Uno + MPU6050 | I²C acquisition, calibration, timestamping, validation, DMT/1 serial lines | `deploy/arduino_uno/src` |
| ESP32-S dev board | **not assigned.** Candidate future roles: second BLE relay (multi-hop), BLE sniffer/diagnostics node, secondary sensor node. Not implemented until a role is justified. | – |

## 2. BLE topology

Two independent point-to-point links with application-level store-and-forward
(**not Bluetooth Mesh**):

```mermaid
flowchart LR
  CAM["ESP32-CAM<br/>GATT server / peripheral"] -- "DATA notify" --> PI
  PI -- "ACK/NACK/ctl write" --> CAM
  PI["Raspberry Pi 5<br/>central (Bleak, hci0)<br/>+ peripheral (BlueZ D-Bus, hci0 or hci1)"] -- "DATA notify" --> LAP
  LAP["Windows laptop<br/>central (Bleak/WinRT)"] -- "ACK/NACK/HELLO/ctl write" --> PI
  ARD["Arduino Uno + MPU6050"] -- "USB serial DMT/1" --> PI
```

The Pi's need to hold a central and a peripheral role at once is **tested, not assumed**
(`deploy/raspberry_pi/diagnose.sh --full`); a second USB adapter is the supported fallback.
There is no Wi-Fi, TCP/IP or internet path for visual data anywhere (a test enforces this
for device code).

## 3. Data flow

```mermaid
sequenceDiagram
  participant C as ESP32-CAM
  participant G as Pi gateway
  participant L as Laptop
  C->>C: capture → unit (16-B header, CRC-32) → TxQueue
  loop fragments (MTU-sized)
    C-->>G: DATA notify (frag i/n, CRC-16)
  end
  G->>G: validate, dedup, reassemble, verify unit CRC
  G->>G: store (SQLite, priority, TTL)
  G->>C: ACK (object key)
  Note over G,L: laptop may be away — store keeps buffering
  L->>G: subscribe + CONTROL HELLO_MTU
  loop by priority then age
    G-->>L: DATA notify (re-fragmented for laptop MTU)
  end
  L->>L: reassemble → decode → provenance label → store bytes → detect
  L->>G: ACK → gateway deletes unit
  opt missing fragments
    L->>G: NACK [missing indices]
    G-->>L: retransmissions
  end
```

Failure handling sequence (temporal reference lost):

```mermaid
sequenceDiagram
  participant C as Camera
  participant G as Gateway
  participant L as Laptop
  C-->>G: TEMPORAL_DELTA (ref = frame 41, ref CRC)
  G-->>L: forwarded
  L->>L: reference 41 missing / CRC mismatch → do NOT display, invalidate stream refs
  L->>G: KEYFRAME_REQUEST
  G->>C: relayed
  C-->>G: TEMPORAL_KEY
  G-->>L: forwarded → decoding resumes, no drift
```

## 4. Protocol
See [shared/protocol/MVE-BLE-1.md](shared/protocol/MVE-BLE-1.md). Key properties: 24-byte
overhead per packet, little-endian, CRC-16 per packet + CRC-32 per unit, object key
`(node, session, stream, frame, layer)`, priorities, NACK lists, last-fragment probing,
bounded memory with explicit drop accounting, `HELLO_MTU`, version rejection.

Single source of truth: `shared/protocol/mve_ble_v1.json` → generated constants for C and
Python. Device folders contain *copies* of shared code (so each folder is self-contained);
`scripts/sync_shared.py --check` fails CI on any drift.

All protocol logic is **sans-IO** (`dmesh_core.link`, `.gateway`, `.receiver`): real BLE
adapters and the simulator feed bytes in and pull bytes out of the same code.

## 5. MVE pipeline (Multiplicative Visual Encoding)

| Stage | Module | Wire format | Provenance when decoded |
|---|---|---|---|
| JPEG baseline | camera / `camera_sim.jpeg_unit` | CT 1 | ORIGINAL_RECEIVED |
| MSB base (k bits), tightly packed | `bitplane.encode_base`, `mve_bitpack_*` | CT 2 | DETERMINISTIC_PARTIAL (mid-step fill) |
| Delayed LSB refinement, CRC-bound to its base | `bitplane.encode_refine` | CT 3 (layer 1, LOW priority) | ORIGINAL_RECEIVED after exact merge |
| Learned linear transform Z = A(X − μ), 8×8×3 blocks, k = 24/32/48, int8 + deflate | `latent.LinearBlockCodec` | CT 4 | DETERMINISTIC_RECONSTRUCTION |
| Temporal: block motion search ±2 px, quantised residuals, skip blocks, closed loop, GOP keyframes, reference CRC | `temporal` | CT 5/6 | DETERMINISTIC_RECONSTRUCTION |

The learned transform is PCA (the optimal *linear* encoder/decoder under MSE). A non-linear
neural `f_θ/g_φ` is not implemented. Bytes are always counted including headers, scales and
model ids; the shared basis is pre-distributed, not transmitted per frame. Measured results:
`research/results/mve_experiments.md`.

## 6. Reconstruction safety
Four provenance labels (`receiver.py`) travel with every image to storage, API and dashboard:
`ORIGINAL_RECEIVED`, `DETERMINISTIC_PARTIAL`, `DETERMINISTIC_RECONSTRUCTION`, `AI_ESTIMATED`
(reserved; nothing currently generates it). The exact received unit bytes are stored for
audit. Detection results carry the provenance of the image they ran on and the statement
"no detection … does NOT establish that no person is present".

## 7. Computer vision
`vision/detector.py`: replaceable `Detector` interface. Default OpenCV HOG+SVM (CPU, weights
in OpenCV; scores are uncalibrated SVM margins and labelled as such). Optional Ultralytics YOLO
on CUDA when installed and verified (`vision/gpu.py` launches a real CUDA kernel before
selecting the GPU). Evaluation helpers: `metrics.detection_metrics` (precision, recall, FNR,
FP/image) — requires a labelled dataset (not included).

## 8. Qwen (optional)
`qwen/ollama.py`. Not part of decoding. Probes Ollama (loopback only), picks an installed Qwen
model, detects the `vision` capability; sends only verified facts (detections with measured
scores, IMU telemetry, provenance) and an image only to vision models. Output is checked in code
for coordinates/GPS, identity claims and numbers absent from the facts; violating output is
withheld. All output is labelled MACHINE-GENERATED.

## 9. Failure handling summary
| Failure | Behaviour |
|---|---|
| packet loss / reordering / duplication | NACK + retransmission, probing, fragment and seq dedup (S03–S05) |
| laptop disconnects | gateway keeps ACKing the camera and buffering; forwards on reconnect by priority/age (S06/S07) |
| camera disconnect / reboot | sender resets in-flight state; new session id keeps objects apart (S16) |
| throughput collapse | camera back-pressure: skip frames, degrade quality, bounded queues (S11) |
| gateway store full | evict lowest priority, oldest; reject less important newcomers (S12) |
| gateway crash | SQLite store restored on start (S13) |
| corrupt unit | unit CRC rejects, no ACK → retransmission (S20) |
| malformed / wrong-version packets | rejected and counted (S17/S18) |
| incomplete objects | NACK rounds then expiry; never forwarded (S19) |
| temporal reference loss | no display, keyframe request, recovery (S10/S20) |

## 10. Future expansion
- Multi-hop: the gateway engine is already a relay (re-fragmenting, hop-by-hop ACK); a second
  ESP32-S/Pi relay needs only routing ids and a loop-prevention rule (not implemented).
- Drones: a drone would carry the camera node; requires flight controller, power, and
  regulatory work — ADDITIONAL HARDWARE REQUIRED.
- GPS / thermal: new content types and telemetry sources in protocol v1-compatible form.
- Security: application-layer authenticated encryption (e.g. AES-CCM with pre-shared keys) — design
  noted in KNOWN_LIMITATIONS.md.
