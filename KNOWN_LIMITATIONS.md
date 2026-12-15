# Known limitations

## Hardware not tested (everything physical is pending)
- No firmware has been flashed to a physical ESP32-CAM or Arduino Uno yet. Both **build**.
- The Raspberry Pi gateway has not run on a Raspberry Pi / real BlueZ; its BLE code is
  IMPLEMENTED BUT NOT HARDWARE-TESTED. Simulation mode is tested.
- **Concurrent BLE central + peripheral on the Pi 5's built-in controller is unmeasured.**
  `diagnose.sh --full` is the test; a second USB BLE adapter is the documented fallback.
- The laptop's BLE link was not exercised: during testing Windows reported the Bluetooth radio as
  "not ready" (radio off). The receiver, dashboard and storage were tested in simulation on Windows.
- GPU detection path (PyTorch CUDA + YOLO) not installed or run; CPU HOG path tested.
- No Qwen model is installed on this machine (Ollama 0.40 responds, model list empty). Qwen
  integration is tested only with a fake client.

## Unverified board profiles
- ESP32-CAM variant, camera sensor (ribbon `DC-5M21-5640…` suggests but does not prove OV5640) and
  pin map are unverified. The default `AI_THINKER` profile is Espressif's published map.
- GY-521 regulator / pull-up configuration unverified; 3.3 V pull-ups vs Uno 5 V input threshold
  is out of spec (level shifter recommended).

## BLE throughput constraints
- **No physical BLE throughput has been measured.** All throughput numbers in this repository are
  SIMULATED (configured link rates) unless a file is named `physical_*`.
  `tools/hardware_diagnostics/ble_throughput_probe.py` and the camera's serial `tx … B/s` line
  produce real measurements.
- BlueZ GATT-server notifications (Pi → laptop) have no application flow control; pacing is a
  fixed configurable interval (`downstream_packet_interval_ms`), not adaptive yet.
- A 320×240 RGB frame is 230 400 bytes; BITPLANE mode transmits ~59 KB (base, deflated) + refinement
  per frame on the synthetic data — far more than JPEG (~9.5 KB at q12). JPEG is the realistic default.

## Experimental MVE limitations
- The "learned multiplicative transform" is linear (PCA). A non-linear neural encoder/decoder is
  **NOT IMPLEMENTED** (PyTorch is optional and absent).
- On the synthetic dataset, none of the MVE variants beats JPEG on bytes for equal PSNR; temporal
  residual coding is poor because synthetic frames carry fresh noise. Results on real camera frames
  are still to be produced (`run_experiments.py --images DIR`).
- The temporal encoder (numpy block search) takes 170–330 ms/frame on a laptop CPU and is not
  implemented on the ESP32. Latent/temporal codecs are laptop/simulation research codecs.
- E7 (latent + residual) is an experimental composition without a wire content type.
- In BITPLANE mode the camera delivers RGB565: the refinement restores the sensor's 5/6-bit data
  (low bits replicated), not 8 true bits per channel.
- LPIPS is not computed (needs PyTorch + weights).

## Computer vision
- Default detector is OpenCV HOG+SVM: designed for upright pedestrians ≥ ~64×128 px; it will miss
  prone, partially buried, occluded or small people — the main disaster case. Its scores are
  uncalibrated SVM margins.
- No labelled human dataset is included, so precision/recall/false-negative rates have **not**
  been measured. The experiment harness reports only detector *agreement* between original and
  reconstructed frames.

## Security
- No BLE pairing/bonding, no link-layer encryption, no application-layer authentication or
  encryption. CRCs detect corruption, not tampering. A nearby attacker could connect to the camera or
  gateway, read data or inject well-formed packets (input validation limits the damage to
  denial-of-service / false data). Planned design: pre-shared-key AES-CCM per unit with a
  replay counter, plus BLE LE Secure Connections bonding.
- The dashboard has no authentication; it is restricted to loopback by configuration validation.

## Reliability
- Gateway buffer TTLs use wall-clock time so they survive restarts. A Pi 5 without an RTC battery
  and without NTP may boot with a wrong clock: a forward jump expires buffered units early, a
  backward jump keeps them longer. Fit the RTC battery or disable TTL-based expiry for long outages.
- frame_id is 16-bit per (node, session, stream); at 1 fps it wraps after ~18 h. Keys stay unique
  within the completed-key memory and TTL windows used here, but very long-lived buffers could
  in principle collide after a wrap.
- Camera-side objects that are dropped (overflow/TTL/retries) are lost; there is no camera flash storage.
- Single camera stream tested in simulation; multi-camera operation is supported by the protocol
  (node/session/stream ids) but not exercised.

## Missing hardware / modules
- GPS: none. **MPU6050 data is motion/orientation only and is never presented as position.**
- Thermal camera: none.
- Drone platform (flight controller, motors, ESCs, batteries): none. No autonomous flight exists.
- The ESP32-S board has no assigned role.

## Future drone integration requirements
Flight controller with telemetry link, power budget for camera node + radio, vibration-isolated
camera mount, GPS for geotagging, regulatory approval, failsafe behaviour, and a multi-hop relay
protocol extension (routing ids, loop prevention).
