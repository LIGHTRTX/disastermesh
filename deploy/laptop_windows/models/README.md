# Model files (not stored in Git)

Model weights are **not committed** (size and licence). Put them here; `*.pt`, `*.onnx`, `*.npz`
in this folder are git-ignored.

| Model | Needed for | How to obtain |
|---|---|---|
| OpenCV HOG people detector | default detector | built into OpenCV, nothing to download |
| YOLO (e.g. `yolov8n.pt`) | `vision.backend: yolo` | after `install.ps1 -Gpu`: `.venv\Scripts\python -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"` (downloads; check the AGPL-3.0 licence fits your use), then set `vision.yolo_weights: models/yolov8n.pt` |
| MVE latent basis (`*.npz`) | decoding `MVE_LATENT` units | train with `research/experiments` (`LinearBlockCodec.fit(...).save(...)`) and set `receiver.latent_model`; the camera side must use the identical file (model id is checked) |
| Qwen | optional observations | managed by Ollama (`ollama pull ...`), not stored here |
