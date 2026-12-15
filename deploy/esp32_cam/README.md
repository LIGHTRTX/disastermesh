# ESP32-CAM camera node (MVE-BLE/1 peripheral)

Status: **firmware builds** (PlatformIO, `esp32cam_aithinker`) — **IMPLEMENTED BUT NOT HARDWARE-TESTED**.
The board variant, camera sensor and pin map have **not** been verified on the physical board yet.

## What it does
- Initialises the camera with the selected board profile, reads and prints the **sensor PID**
  (OV2640 / OV3660 / OV5640 / unknown). Nothing assumes a particular sensor.
- Detects PSRAM; uses it for frame buffers and the transmit queue (falls back to DRAM, JPEG only).
- Captures 320×240 (QVGA) JPEG frames at a configurable interval, or in `BITPLANE` mode RGB565
  frames split into a 4-MSB base layer + LSB refinement layer (tightly packed bit-planes).
- BLE GATT server (NimBLE) with the MVE-BLE/1 service; advertises the service UUID, name in scan response.
- Fragments units to the negotiated MTU, frame ids, sequence numbers, CRC-16 per packet, CRC-32 per unit.
- ACK/NACK handling, retransmission, ACK-timeout probing, priority (base > refinement), TTL expiry,
  bounded queue with explicit drop counters.
- Adapts to throughput: AIMD inter-packet delay (NACK → slower), frame skipping and JPEG-quality
  degradation when the queue backs up. No unbounded queues.
- **Wi-Fi is never started** (`esp_wifi_stop()` at boot).
- Serial diagnostics every 2 s: heap, PSRAM, MTU, queue, **measured** TX bytes/s, drops.

## Files
| Path | Purpose |
|---|---|
| `platformio.ini` | build environments (`esp32cam_aithinker`, `esp32cam_custom`) |
| `config.example.json` | node id, name, frame size, quality, interval, mode, queue limits |
| `firmware/src/main.cpp` | camera, BLE, control handling, adaptation, diagnostics |
| `firmware/src/tx_queue.cpp` | reliable priority transmit queue (host-tested with g++) |
| `firmware/include/board_profiles.h` | pin maps + verification status |
| `firmware/lib/mve_ble/` | protocol C library — **copy** of `shared/c` (kept in sync by `scripts/sync_shared.py`) |
| `tests/host_tx_queue_test.cpp` | host unit test of the transmit queue |

## Hardware you need
- ESP32-CAM board (AI-Thinker layout assumed by the default profile, **unverified**).
- A USB programmer: ESP32-CAM-MB adapter, or a **3.3 V** USB-UART (TX→U0R/GPIO3, RX→U0T/GPIO1, GND),
  with GPIO0 tied to GND while resetting to enter the bootloader.
- A stable 5 V supply of at least 500 mA (camera + radio peaks; brown-outs show up as random resets).

## Install, build, flash
```bash
cd deploy/esp32_cam
./install.sh      # local .venv with PlatformIO, downloads espressif32@6.9.0 + NimBLE-Arduino 1.4.3
nano config.json  # created by install.sh from config.example.json
./build.sh        # writes firmware/include/dm_config_generated.h, compiles
./flash.sh /dev/ttyUSB0   # or COM5 on Windows (Git Bash); port can also be set in config.json
./monitor.sh /dev/ttyUSB0
```
On Windows without Git Bash: `pip install platformio`, then `pio run -e esp32cam_aithinker -t upload`
from this folder (config defaults from `dm_config.h` are used unless you run `python tools/gen_config.py`).

## Configuration (`config.json`)
| Key | Meaning |
|---|---|
| `board_profile` | `AI_THINKER` (published map, unverified) or `CUSTOM` (you provide `firmware/include/board_custom.h`) |
| `node_id`, `device_name` | node identity (1..254), BLE name `DMESH-CAM-…` |
| `frame_size` | `QQVGA`/`QVGA`/`CIF`/`VGA`/`SVGA` (default QVGA 320×240) |
| `jpeg_quality`, `jpeg_quality_worst` | esp32-camera scale 0..63 (lower = better); adaptive range |
| `frame_interval_ms` | capture period; frames are skipped automatically under back-pressure |
| `mode` | `JPEG` or `BITPLANE` (needs PSRAM) |
| `tx_max_objects`, `tx_max_bytes` | transmit queue bounds |

## Verifying the board (do this first)
1. `./monitor.sh` and reset the board. Expect:
   `[mem] PSRAM found …`, `[cam] init OK: sensor PID 0x5640 = OV5640` (or another PID), `[ble] advertising …`.
2. `[cam] init FAILED 0x105/0x20004` ⇒ wrong pin profile, ribbon not seated, or unsupported board.
   Do **not** guess pins: obtain the schematic and use the `CUSTOM` profile.
3. Record the verified board name, sensor PID and pin map in `HARDWARE_CONNECTIONS.md`.

## Troubleshooting
| Symptom | Likely cause |
|---|---|
| `Brownout detector was triggered` | weak USB/5 V supply — use a powered supply |
| `PSRAM NOT found` | board without PSRAM or wrong board flags; BITPLANE mode disabled, smaller queue |
| `MTU 23` and `payload -11` in log | central did not negotiate a larger MTU; protocol needs ≥ 64 |
| Many `retx` / growing `delay` | weak link or congestion: lower quality / longer interval |
| Upload fails `Failed to connect` | GPIO0 not held low at reset; wrong port; programmer at 5 V logic |
