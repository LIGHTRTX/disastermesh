# Deployment

Each device is deployed **independently** from its own folder. Shared code is already copied into
every folder; nothing has to be collected from elsewhere. All scripts work from any working
directory (they `cd` to their own folder) and exit non-zero on failure.

Recommended bring-up order: Arduino → ESP32-CAM → Raspberry Pi (diagnose!) → laptop.

## 1. Arduino Uno + MPU6050 (`deploy/arduino_uno`)
```bash
cd deploy/arduino_uno
./install.sh                    # PlatformIO in .venv + AVR platform
./flash.sh /dev/ttyACM0         # builds and uploads (COMx on Windows/Git Bash)
./monitor.sh /dev/ttyACM0       # $DMB, $DMC, $DMT lines; close before step 3
python ../../tools/hardware_diagnostics/serial_telemetry_check.py /dev/ttyACM0   # optional, from a repo clone
```
Wiring: [HARDWARE_CONNECTIONS.md §3](HARDWARE_CONNECTIONS.md). Connect the Uno to the Pi by USB.

## 2. ESP32-CAM (`deploy/esp32_cam`)
```bash
cd deploy/esp32_cam
./install.sh                    # PlatformIO + espressif32@6.9.0 + NimBLE-Arduino 1.4.3
$EDITOR config.json             # board_profile, node_id, device_name, mode, quality, interval
./build.sh
./flash.sh /dev/ttyUSB0         # GPIO0 low at reset (MB adapter does it)
./monitor.sh /dev/ttyUSB0       # verify: camera init OK + sensor PID, PSRAM, advertising
```
Record the verified sensor PID and board in HARDWARE_CONNECTIONS.md.

## 3. Raspberry Pi 5 (`deploy/raspberry_pi`)
```bash
cd deploy/raspberry_pi
chmod +x *.sh
./install.sh                    # apt: bluez python3-venv (if missing); .venv; deps
sudo usermod -aG bluetooth,dialout $USER && newgrp bluetooth   # once
./configure.sh                  # config.yaml (kept if present), validation, adapter alias
./diagnose.sh                   # must PASS adapter/BlueZ/scan/advertise/GATT
./diagnose.sh --full --hold 120 # with camera + laptop powered: proves concurrent roles
./run.sh                        # or ./install.sh --systemd && sudo systemctl start dmesh-gateway
```
If `--full` fails on one controller: add a USB BLE adapter, set `ble.adapter_downstream: hci1`.

## 4. Windows laptop (`deploy\laptop_windows`)
```powershell
cd deploy\laptop_windows
powershell -ExecutionPolicy Bypass -File .\install.ps1      # add -Gpu for the optional CUDA detector
.\configure.ps1                 # config.yaml; set mode: ble
.\diagnose.ps1                  # Python deps, GPU/CUDA, detector timing, Qwen, BLE scan
.\run.ps1                       # dashboard: http://127.0.0.1:8765/
```
Bluetooth must be switched on. Without hardware: `.\run.ps1 -Sim`.

## 5. Optional release bundles
`python scripts/package_devices.py` writes `dist/<device>.zip` (same content as the folders,
minus local environments/state). The folders in Git remain the primary deliverable.

## 6. Validated so far
| Step | Where validated |
|---|---|
| Pi `install.sh --sim-only`, `configure.sh`, `run.sh --sim` | Linux (WSL2 Ubuntu, x86_64) |
| Laptop `install.ps1`, `configure.ps1`, `diagnose.ps1`, `run.ps1 -Sim [-Background]`, `stop.ps1` | Windows 11, PowerShell 5.1, Python 3.11, from a clean copy of the folder |
| ESP32 `install.sh`, `build.sh` | Linux; flashing not done (no board connected) |
| Arduino `install.sh`, `build.sh` | Linux; flashing not done |
| Pi on real Raspberry Pi OS / BlueZ, all BLE links | **pending hardware** |
