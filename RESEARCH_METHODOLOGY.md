# Research methodology — Multiplicative Visual Encoding (MVE) over BLE

## 1. Questions
1. How many bytes must cross a BLE link for a rescue-useful image, per representation?
2. Can a progressive scheme (coarse base first, exact refinement later) deliver *something useful
   early* and *the exact original eventually*?
3. Does a learned transform or temporal prediction reduce bytes relative to JPEG at equal quality?
4. How do loss and link rate affect delivery and latency with the implemented reliability layer?
5. Does reconstruction quality affect human detection?

## 2. Methods compared (E1–E7)
| Exp | Representation | Implementation |
|---|---|---|
| E1 | JPEG baseline, q ∈ {40, 20, 12, 6} (camera quality scale; lower = better) | Pillow, quality mapped `100 − 1.5·q` (approximation of the esp32-camera scale) |
| E2 | 6-MSB per channel, zero-fill and mid-step fill, raw and deflated | `bitplane.encode_base` |
| E3 | 4-MSB per channel, same variants | `bitplane.encode_base` |
| E4 | 4- or 6-MSB base, then delayed LSB refinement, exact merge verified | `bitplane.encode_refine/merge` |
| E5 | Learned linear multiplicative transform Z = A(X − μ) on 8×8×3 blocks, k ∈ {24, 32, 48}, int8 + per-block scale + deflate | `latent.LinearBlockCodec` (PCA basis trained on held-out frames) |
| E6 | Temporal: block motion search ±2 px, residual quantisation q ∈ {2, 4, 8}, GOP 10, closed loop | `temporal` |
| E7 | E5 base + quantised residual (EXPERIMENTAL; no wire format) | composition |

The learned transform is linear (PCA = optimal linear autoencoder under MSE). A non-linear
neural autoencoder was **not implemented**; claims about non-linear MVE are out of scope.

## 3. Metrics
Transmitted bytes (including unit headers, scales, model ids; the basis itself is pre-shared and
not counted per frame — this is stated with every result), bits per pixel, compression ratio vs
raw RGB, PSNR, SSIM (Gaussian, 11×11, σ 1.5, on luma), encode/decode time (CPU, this machine),
simulated transmission time at a stated link rate, peak Python memory, and human-detector
*agreement* (IoU ≥ 0.5 match between detections on the original and on the reconstruction).
Not computed: LPIPS (PyTorch + weights), detection recall/false-negative rate (needs labels),
physical BLE throughput (needs hardware).

## 4. Data
Current results use **synthetic** 320×240 frames (`dmesh_core.synthetic`: textured background,
gradient, moving person-like silhouettes, per-frame sensor noise; seeded, deterministic). This is
a controlled sanity dataset, **not** evidence about real disaster imagery. The same harness runs
on real images: `python research/experiments/run_experiments.py --images DIR`. Training frames
for the latent basis are disjoint from evaluation frames.

## 5. Results so far (SYNTHETIC; `research/results/mve_experiments.md`)
- JPEG q12: 9 534 B/frame, 33.9 dB PSNR. JPEG remains by far the most byte-efficient method here.
- 4-MSB base (deflated): 58 719 B, 34.9 dB with mid-step fill — ~6× more bytes than JPEG for similar PSNR.
- E4 progressive: the base is useful early; the refinement restores the frame **exactly**
  (`exact_reconstruction_all_frames: true`), total cost ≈ raw size — the value is exactness/auditability,
  not compression.
- Linear latent k24: 21 579 B, 35.9 dB — better than bit-planes, worse than JPEG.
- Temporal coding is ineffective on this data (fresh noise every frame) and slow in numpy
  (170–330 ms/frame).
- Mid-step fill beats zero fill by 3.6–5.6 dB at no byte cost.
- Detector agreement drops for latent/temporal reconstructions (0.58–0.83) — reconstruction artefacts
  change HOG responses; a reason to prefer ORIGINAL_RECEIVED frames for detection.

**Interpretation.** On this data, MVE variants do not beat JPEG on bytes. The defensible
contribution is the *system* property: progressive delivery with exact, verifiable final
reconstruction and explicit provenance, under priority-aware store-and-forward. Whether learned
transforms help on real camera data (with JPEG artefacts and less noise) is an open question.

## 6. Network experiments (SIMULATED)
`simulation/packet_loss/sweep.py`: JPEG q12 frames at 0.5 fps over the production reliability
code; link rate ∈ {5 000, 20 000} B/s, loss ∈ {0, 5, 10, 20, 30 %}. At 20 kB/s all frames arrive
up to 20 % loss (80 % at 30 %); at 5 kB/s delivery falls to 87 % at 20 % and 27 % at 30 % loss as
back-pressure drops frames. These are model link rates, not BLE measurements.

## 7. Validity threats
Synthetic data; Pillow JPEG ≠ ESP32 hardware JPEG encoder; single-machine timings; iid loss model
(real BLE loss is bursty and connection-event based); HOG agreement is not ground truth.

## 8. Next steps for publication-grade results
1. Capture ≥ 500 real frames with the project's ESP32-CAM (multiple scenes, lighting) and rerun E1–E7.
2. Measure BLE throughput and loss physically (`tools/hardware_diagnostics/ble_throughput_probe.py`)
   and replay measured traces in the simulator.
3. Evaluate detection with a labelled set (precision, recall, false-negative rate, FP/image) on
   original vs reconstructed frames; include prone/occluded persons.
4. Add LPIPS (optional PyTorch) and a non-linear autoencoder as a separate, clearly labelled study.
