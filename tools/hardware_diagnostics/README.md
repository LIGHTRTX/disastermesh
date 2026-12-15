# Hardware diagnostics

All tools here are **physical hardware tests**. Their results are written to `research/results/physical_*.json`
and must never be mixed with simulated results.

| Tool | Target | What it proves |
|---|---|---|
| `deploy/raspberry_pi/diagnose.sh [--full]` | Pi 5 | adapters, BlueZ, scanning, advertising, GATT registration, scan-while-advertising; `--full` holds camera + laptop connections simultaneously |
| `deploy/laptop_windows/diagnose.ps1` | Windows laptop | Python deps, GPU/CUDA, detector inference, Ollama/Qwen, BLE scan |
| `deploy/esp32_cam/monitor.sh` | ESP32-CAM | boot log: camera sensor PID, PSRAM, MTU, queue, measured TX bytes/s |
| `serial_telemetry_check.py PORT` | Arduino Uno + MPU6050 | the real serial output parses with the Pi's parser; WHO_AM_I; sample rate |
| `ble_throughput_probe.py` | camera or gateway | measured BLE application throughput, MTU, packet validity |
