# Raspberry Pi 5 gateway (BLE central + BLE peripheral, store-and-forward)

Status: simulation mode **IMPLEMENTED AND TESTED** (installs and runs from a copied folder);
BLE central/peripheral and serial input **IMPLEMENTED BUT NOT HARDWARE-TESTED**.

## Role
```
ESP32-CAM --(BLE, Pi = central/GATT client, Bleak)--> Pi --(BLE, Pi = peripheral/GATT server, BlueZ D-Bus)--> Laptop
Arduino Uno --(USB serial, DMT/1 lines)--> Pi
```
- Receives and validates MVE-BLE/1 packets, reassembles units, drops duplicates, verifies CRCs.
- ACKs the camera once a unit is complete and stored (hop-by-hop reliability).
- Buffers units in a bounded, priority-ordered, **persistent** (SQLite) store with per-priority TTL.
- Keeps buffering while the laptop is disconnected; on reconnection forwards by priority, then age.
- Re-fragments for the laptop link's MTU (reported by the laptop with a `HELLO_MTU` control packet).
- Relays keyframe requests / control packets from the laptop to the camera.
- Reads the Arduino's MPU6050 telemetry over USB serial and forwards it as TELEMETRY packets.
- Writes explicit health state (`OK` / `DEGRADED` / `BUFFERING` / `ISOLATED`) to `state/health.json`.
- Never uses Wi-Fi as a fallback. If one controller cannot hold both BLE roles, use a second adapter.

## Requirements
Raspberry Pi OS Bookworm (64-bit), Python ≥ 3.10, BlueZ (≥ 5.66 recommended), `python3-venv`.

## Install and run
```bash
cd deploy/raspberry_pi
chmod +x *.sh
./install.sh            # checks OS/Python/BlueZ, apt-installs missing bluez/python3-venv, creates .venv
./configure.sh          # creates config.yaml from the template (never overwrites), validates, sets BLE alias
./diagnose.sh           # adapters, BlueZ, scanning, advertising, GATT registration, scan-while-advertising
./run.sh                # hardware mode, foreground (Ctrl+C stops)
./run.sh --daemon       # background; ./stop.sh to stop
./run.sh --sim --duration 30   # SIMULATED camera + laptop, no radio needed
```
Service: `./install.sh --systemd` then `sudo systemctl start dmesh-gateway`.
Permissions: `sudo usermod -aG bluetooth,dialout $USER` and log in again.
On development machines: `./install.sh --sim-only --no-apt`.

## The critical BLE test
The Pi must be a **central** (to the camera) and a **peripheral** (to the laptop) at the same time.
This is not assumed. `./diagnose.sh` checks advertising + GATT registration + scanning together;
`./diagnose.sh --full --hold 120` then holds a real camera connection and a real laptop connection
simultaneously and reports how long both stayed up (`state/ble_diagnostics.json`).
If it fails on the built-in controller: plug in a USB BLE adapter (e.g. one with a CSR8510 or
Realtek RTL8761B chip), set `ble.adapter_downstream: hci1` (or `adapter_upstream`), re-run the test.

## Configuration (`config.yaml`)
See comments in `config.example.yaml`. Relative paths resolve against this folder.
Important keys: `ble.adapter_upstream`, `ble.adapter_downstream`, `ble.camera_address`,
`ble.downstream_packet_interval_ms` (notification pacing — BlueZ notifications have no flow control),
`store.max_items/max_bytes/ttl_s`, `serial.port`.

## Code map
| Path | Purpose |
|---|---|
| `src/dmesh_gateway/__main__.py` | entry point: `run`, `sim`, `diagnose`, `check-config` |
| `src/dmesh_gateway/ble/central.py` | Bleak GATT client to the camera, reconnect with back-off |
| `src/dmesh_gateway/ble/peripheral.py` | BlueZ GATT application + LE advertisement over D-Bus (dbus-next) |
| `src/dmesh_gateway/ble/diagnostics.py` | BLE capability tests |
| `src/dmesh_gateway/sensors/arduino_serial.py` | Arduino serial reader (exact DMT/1 parser) |
| `src/dmesh_gateway/monitoring/health.py` | health state file |
| `src/dmesh_core/` | protocol, reassembly, buffering (`store.py`), forwarding (`gateway.py`) — **copy** of `shared/python/dmesh_core`, verified by tests |

## Troubleshooting
| Symptom | Check |
|---|---|
| `org.bluez.Error.NotPermitted` / access denied | user in `bluetooth` group? BlueZ running? |
| `Failed to register advertisement` | another advertiser active, or controller cannot advertise while connected as central → second adapter |
| camera never found | camera powered/advertising (`monitor.sh` on ESP32), `ble.camera_name_prefix`, distance |
| laptop never subscribes | run the laptop's `diagnose.ps1`; Windows Bluetooth must be on |
| `MTU < 64` errors | upgrade BlueZ; Bleak `_acquire_mtu` requires BlueZ ≥ 5.62 |
| serial not found | `ls /dev/ttyACM*`, `dialout` group, close any serial monitor |
| buffer grows, `DEGRADED` | laptop link slower than camera — reduce camera quality / interval |
| buffered data lost after reboot without RTC battery/NTP | see KNOWN_LIMITATIONS.md (wall-clock TTL) |
