# Hardware connections

Legend: **VERIFIED** = confirmed on the project's physical hardware. **PUBLISHED, UNVERIFIED** =
taken from the manufacturer/Espressif reference, not yet confirmed on our board.
**UNKNOWN** = must be identified before use. Nothing below is invented.

Current verification state: **no item has been verified on the physical hardware yet.**

## 1. Inventory
| Item | Identified details | State |
|---|---|---|
| ESP32-CAM | variant not confirmed (AI-Thinker layout assumed by default profile) | UNKNOWN |
| Camera module | ribbon `DC-5M21-5640-8-03-V1` (suggests OV5640, not proof) — firmware reads the PID | UNKNOWN |
| ESP32-CAM programmer | not confirmed (MB adapter or 3.3 V USB-UART needed) | UNKNOWN |
| Raspberry Pi 5 | built-in Bluetooth 5.0 controller; dual-role capability untested | UNVERIFIED |
| ESP32-S dev board | present, no role assigned | – |
| Arduino Uno | ATmega328P, 5 V logic | PUBLISHED |
| MPU6050 / GY-521 | breakout variant (regulator, pull-ups) to be checked | UNKNOWN |
| Laptop | RTX 4050 Laptop 6 GB (driver 616.56 seen by nvidia-smi), Realtek Bluetooth adapter present (radio reported "not ready" during test) | PARTLY VERIFIED |
| GPS, thermal, drone hardware | not available | ADDITIONAL HARDWARE REQUIRED |

## 2. ESP32-CAM
### 2.1 Camera pins — profile `AI_THINKER` (PUBLISHED, UNVERIFIED)
Source: Espressif `CAMERA_MODEL_AI_THINKER` in the arduino-esp32 CameraWebServer example.

| Signal | GPIO | Signal | GPIO |
|---|---|---|---|
| PWDN | 32 | D7 (Y9) | 35 |
| RESET | – (not connected) | D6 (Y8) | 34 |
| XCLK | 0 | D5 (Y7) | 39 |
| SIOD (SDA) | 26 | D4 (Y6) | 36 |
| SIOC (SCL) | 27 | D3 (Y5) | 21 |
| VSYNC | 25 | D2 (Y4) | 19 |
| HREF | 23 | D1 (Y3) | 18 |
| PCLK | 22 | D0 (Y2) | 5 |
| Flash LED | 4 (kept off) | | |

If your board is not AI-Thinker: obtain its schematic, fill `firmware/include/board_custom.h`, use
`board_profile: CUSTOM`. The build refuses to guess.

### 2.2 Programming (AI-Thinker style boards have no USB)
| USB-UART (3.3 V logic!) | ESP32-CAM |
|---|---|
| TX | U0R (GPIO3) |
| RX | U0T (GPIO1) |
| GND | GND |
| – | GPIO0 → GND while resetting (bootloader); remove for normal boot |
| 5 V supply | 5V pin (≥ 500 mA capable) |

### 2.3 Power
Camera + radio peaks cause brown-outs on weak USB ports. Use a supply rated ≥ 1 A at 5 V with
short wires. GPIO0 is shared with XCLK — do not load it during normal operation.

## 3. Arduino Uno ↔ MPU6050 (GY-521) — I²C
| GY-521 | Uno | Condition |
|---|---|---|
| VCC | 5V | **only** if the breakout has an on-board 3.3 V regulator (typical GY-521: yes — verify the LDO on your board). Otherwise use the Uno's 3.3V pin. |
| GND | GND | |
| SCL | A5 / SCL | |
| SDA | A4 / SDA | |
| AD0 | GND/open → 0x68 | high → 0x69 (change `MPU_ADDR`) |
| INT | – | unused |

Voltage notes (PUBLISHED datasheet values): MPU6050 VDD 2.375–3.46 V; ATmega328P V_IH(min) =
0.7·VCC = 3.5 V at 5 V. GY-521 pull-ups go to its 3.3 V rail → below the Uno's guaranteed V_IH.
Often works; out of spec. For field use add a bidirectional I²C level shifter (e.g. BSS138
based). Firmware disables the Uno's internal 5 V pull-ups (`digitalWrite(SDA/SCL, LOW)` after
`Wire.begin()`).

## 4. Arduino Uno ↔ Raspberry Pi 5 — USB serial
USB-A (Pi) to USB-B (Uno). Appears as `/dev/ttyACM0` (genuine Uno, VID 0x2341) or `/dev/ttyUSB0`
(CH340 clones, VID 0x1A86). 115200 baud, 8N1. Opening the port resets the Uno (DTR); the gateway
tolerates the boot lines. The Uno is powered from the Pi's USB (≤ 500 mA total budget is
plenty for Uno + GY-521).

## 5. BLE relationships
| Link | Central (client) | Peripheral (server) | Adapter |
|---|---|---|---|
| hop 1 | Raspberry Pi (Bleak) | ESP32-CAM (NimBLE) | `ble.adapter_upstream` (hci0) |
| hop 2 | Windows laptop (Bleak/WinRT) | Raspberry Pi (BlueZ D-Bus GATT server) | `ble.adapter_downstream` (hci0, or hci1 with a USB dongle) |

Range: BLE 1M PHY, indoor ~10–30 m typical, highly dependent on obstacles — not measured yet.

## 6. Hardware-specific caveats
- The ESP32 shares one radio between BLE and Wi-Fi; Wi-Fi is disabled entirely.
- OV5640 modules draw more current than OV2640; brown-outs are the first suspect.
- BITPLANE mode needs PSRAM and transfers far more data than JPEG (see experiments).
- The Pi 5 has an RTC but no battery by default; without battery/NTP the clock may be wrong after
  a power cycle (affects buffer TTLs — KNOWN_LIMITATIONS.md).
