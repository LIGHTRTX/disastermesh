# MVE experiment results

- Dataset: **SYNTHETIC (procedurally generated, not camera data)**
- Frames: 12 at 320x240
- Simulated link rate for tx times: 10000.0 B/s (SIMULATED, not a BLE measurement)
- Environment: Python 3.12.3 numpy 2.5.5 on Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.39 (CPU)
- Generated: 2026-12-15T08:38:08

Not computed: LPIPS (requires PyTorch + LPIPS weights); human-detection recall / false-negative rate (requires a labelled human dataset); physical BLE throughput (requires hardware; see TEST_REPORT.md)

## E1: JPEG baseline

| variant | bytes | bpp | ratio | PSNR dB | SSIM | enc ms | dec ms | sim tx s | det. agreement |
|---|---|---|---|---|---|---|---|---|---|
| jpeg_q40 | 4103 | 0.427 | 56.2 | 32.96 | 0.9211 | 3.56 | 0.44 | 0.410 | 0.88 |
| jpeg_q20 | 6399 | 0.667 | 36.0 | 33.63 | 0.9306 | 0.39 | 0.47 | 0.640 | 0.88 |
| jpeg_q12 | 9534 | 0.993 | 24.2 | 33.93 | 0.9392 | 0.41 | 0.48 | 0.953 | 0.92 |
| jpeg_q6 | 16380 | 1.706 | 14.1 | 34.22 | 0.9529 | 0.44 | 0.50 | 1.638 | 0.92 |

## E2: Six-MSB representation

| variant | bytes | bpp | ratio | PSNR dB | SSIM | enc ms | dec ms | sim tx s | det. agreement |
|---|---|---|---|---|---|---|---|---|---|
| 6msb_zerofill | 172816 | 18.002 | 1.3 | 42.72 | 0.9947 | 1.52 | 4.10 | 17.282 | 1.00 |
| 6msb_zerofill_deflate | 160628 | 16.732 | 1.4 | 42.72 | 0.9947 | 5.15 | 4.52 | 16.063 | 1.00 |
| 6msb_midfill | 172816 | 18.002 | 1.3 | 46.33 | 0.9948 | 1.53 | 4.06 | 17.282 | 1.00 |
| 6msb_midfill_deflate | 160628 | 16.732 | 1.4 | 46.33 | 0.9948 | 5.25 | 4.50 | 16.063 | 1.00 |

## E3: Four-MSB representation

| variant | bytes | bpp | ratio | PSNR dB | SSIM | enc ms | dec ms | sim tx s | det. agreement |
|---|---|---|---|---|---|---|---|---|---|
| 4msb_zerofill | 115216 | 12.002 | 2.0 | 29.29 | 0.9188 | 1.35 | 4.32 | 11.522 | 1.00 |
| 4msb_zerofill_deflate | 58719 | 6.117 | 3.9 | 29.29 | 0.9188 | 4.03 | 4.26 | 5.872 | 1.00 |
| 4msb_midfill | 115216 | 12.002 | 2.0 | 34.86 | 0.9220 | 1.42 | 4.18 | 11.522 | 1.00 |
| 4msb_midfill_deflate | 58719 | 6.117 | 3.9 | 34.86 | 0.9220 | 4.08 | 4.33 | 5.872 | 1.00 |

## E4: MSB base followed by delayed LSB refinement

| variant | bytes | bpp | ratio | PSNR dB | SSIM | enc ms | dec ms | sim tx s | det. agreement |
|---|---|---|---|---|---|---|---|---|---|
| base4_then_lsb4 | 58719 | 6.117 | 3.9 | 34.86 | 0.9220 | 4.17 | 0.00 | 5.872 | 1.00 |
| base6_then_lsb2 | 160628 | 16.732 | 1.4 | 46.33 | 0.9948 | 5.23 | 0.00 | 16.063 | 1.00 |

## E5: Learned multiplicative (linear PCA) latent encoding

| variant | bytes | bpp | ratio | PSNR dB | SSIM | enc ms | dec ms | sim tx s | det. agreement |
|---|---|---|---|---|---|---|---|---|---|
| latent_k24 | 21579 | 2.248 | 10.7 | 35.86 | 0.9344 | 1.87 | 0.72 | 2.158 | 0.83 |
| latent_k32 | 28224 | 2.940 | 8.2 | 36.28 | 0.9396 | 3.87 | 3.28 | 2.822 | 0.58 |
| latent_k48 | 42790 | 4.457 | 5.4 | 36.91 | 0.9481 | 7.28 | 4.41 | 4.279 | 0.67 |

## E6: Temporal prediction + residual coding

| variant | bytes | bpp | ratio | PSNR dB | SSIM | enc ms | dec ms | sim tx s | det. agreement |
|---|---|---|---|---|---|---|---|---|---|
| temporal_q2_gop10 | 139363 | 14.517 | 1.7 | 51.05 | 0.9981 | 169.53 | 2.49 | 13.936 | 0.79 |
| temporal_q4_gop10 | 107534 | 11.201 | 2.2 | 46.33 | 0.9940 | 263.80 | 2.39 | 10.753 | 0.83 |
| temporal_q8_gop10 | 74082 | 7.717 | 3.2 | 40.64 | 0.9778 | 326.43 | 2.16 | 7.408 | 0.83 |

## E7: Combined progressive MVE (latent + residual)

| variant | bytes | bpp | ratio | PSNR dB | SSIM | enc ms | dec ms | sim tx s | det. agreement |
|---|---|---|---|---|---|---|---|---|---|
| latent24_plus_residual_q4 | 91764 | 9.559 | 2.5 | 46.42 | 0.9938 | 149.04 | 0.86 | 9.176 | 0.33 |
| latent24_plus_residual_q8 | 61280 | 6.383 | 3.8 | 40.85 | 0.9775 | 240.78 | 0.77 | 6.128 | 0.50 |

