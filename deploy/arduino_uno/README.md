# Arduino Uno + MPU6050 (GY-521) telemetry node

Status: firmware **builds**; serial format **verified across C and Python** (shared test vectors);
**IMPLEMENTED BUT NOT HARDWARE-TESTED** on the physical Uno/breakout.

## What it does
- Initialises the MPU6050 over I²C (100 kHz, bus timeout so a stuck bus never hangs the Uno).
- Reads and reports `WHO_AM_I` (0x68 expected; clones may differ → flagged, data still reported).
- Calibrates gyro/accel offsets at boot (keep it still and level, Z up). Motion during
  calibration is detected and flagged (`NOT_CALIBRATED` + `$DME,1,4`). Send `c` to recalibrate.
- Streams 20 Hz samples: acceleration (milli-g), angular rate (centi-°/s), temperature (centi-°C),
  sequence number, `millis()` timestamp, status bits (I²C error, saturation, not calibrated).
- Output format **DMT/1** with CRC-16 per line, parsed by the Pi with the same code that the tests use.

**These are motion/orientation measurements. They are not a position or GPS fix.**

## Wiring (verify against YOUR breakout before powering)
| GY-521 pin | Uno pin | Note |
|---|---|---|
| VCC | 5V | Only if your breakout has an on-board 3.3 V regulator (common GY-521 boards do: a small 3-pin LDO near VCC). A bare MPU6050 module without regulator must be fed **3.3 V**. |
| GND | GND | |
| SCL | A5 (SCL) | |
| SDA | A4 (SDA) | |
| AD0 | GND or open | I²C address 0x68 (0x69 if AD0 high → change `MPU_ADDR`) |
| INT | not used | |

Logic levels: GY-521 boards pull SDA/SCL up to their 3.3 V rail. The Uno's I²C input-high threshold
is 0.7×5 V = 3.5 V, so 3.3 V pull-ups are **below spec**; many units work, but for a field system
use a bidirectional I²C level shifter. The firmware disables the Uno's internal 5 V pull-ups so the
bus is not pulled to 5 V through the sensor.

## Install, build, flash
```bash
cd deploy/arduino_uno
./install.sh
./build.sh
./flash.sh /dev/ttyACM0      # COM5 on Windows (Git Bash)
./monitor.sh /dev/ttyACM0    # expect $DMB..., $DMC..., then $DMT... lines; close before starting the Pi gateway
```
Validate against the Pi parser: `python tools/hardware_diagnostics/serial_telemetry_check.py /dev/ttyACM0`.

## Output example (format)
```
$DMB,1,100,104,4*XXXX            fw 1.00, WHO_AM_I 0x68 (104), status NOT_CALIBRATED before calibration
$DMC,1,400,-120,35,-184,12,-40,3*XXXX
$DMT,1,17,5123,3,-8,998,-12,4,1,2731,0*XXXX
```

## Troubleshooting
| Output | Meaning |
|---|---|
| `$DME,1,1` | no I²C ACK: wiring, power, address (AD0) |
| `$DME,1,2` | read error / timeout: loose wires, long cables, missing pull-ups |
| `$DME,1,3` | WHO_AM_I ≠ 0x68: clone or different chip (MPU6500 = 0x70); register map may differ |
| `$DME,1,4` | moved during calibration: keep still, send `c` |
| status bit 8 | axis saturated (±2 g / ±250 °/s range exceeded) |
