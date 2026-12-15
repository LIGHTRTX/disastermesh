# Engineering audit

Date: 2026-12-15. Scope: entire repository. Baseline (M0): the working directory was **empty
and not a Git repository** — there was no prior code, documentation or remote to preserve. A local
repository was initialised (`git init -b main`).

## 1. Defects found and corrected

Each defect has a regression test in `tests/regression/test_regressions.py` (IDs match) or the
named test.

| ID | Defect | Root cause | Correction | Regression test |
|---|---|---|---|---|
| A01 | Simulator silently replaced a caller-supplied store; S12/S13 measured the wrong object | `store or StoreForwardQueue()` — an **empty** store is falsy because it defines `__len__` | explicit `is not None` checks (camera, store, receiver) | `test_A01_empty_store_not_replaced` |
| A02 | A unit that failed CRC/association after reassembly blocked its intact retransmission, which was then **re-ACKed as a duplicate**, so the corrupt keyframe was never resent | reassembler recorded the key as completed before validation | `Reassembler.forget(key)` on any post-reassembly validation failure (receiver and gateway) | `test_A02_invalid_unit_retransmission_accepted`, S09, S20 |
| A03 | Detector silently disabled on fresh installs | OpenCV 5.x removed `cv2.HOGDescriptor`; requirement allowed `<6` | pinned `opencv-python-headless>=4.8,<5`; install.ps1 import check calls `cv2.HOGDescriptor()` | `test_A03_opencv_pinned_below_5` |
| A04 | `install.ps1` aborted on Windows PowerShell 5.1 at the Python probe | with `$ErrorActionPreference='Stop'`, any stderr of a native program (py launcher, pip warnings) becomes a terminating error | `Invoke-Native`/`Test-Native` run native commands with `Continue` and judge by exit code | `test_A04_powershell_native_calls_judged_by_exit_code` (found by running on real Windows) |
| A05 | `run.ps1 -Background` did not return to a caller reading its output | `Start-Process -RedirectStandard*` makes the child inherit the console handles | no redirection; the app writes `logs\receiver.log` itself | `test_A05_background_start_without_redirection` (re-verified on Windows: returns in 0.3 s) |
| A06 | Telemetry formatter could write the NUL terminator one byte past a buffer sized exactly to the line | bound check `body+7 > cap` ignored the NUL `snprintf` writes | `body+8 > cap` | `test_A06_telemetry_formatter_nul_bound` |
| A07 | Restored gateway buffer expired immediately in the restart test | TTLs are wall-clock; the restarted store used a different clock | test fixed; **real risk documented** (Pi without RTC battery/NTP) | `test_A07_store_restart_clock_documented`, S13 |
| A08 | Python sender evicted the **newest** object of the lowest priority on overflow, contradicting the store and firmware (oldest) | sort key `(priority, -created)` | key `(priority, created)` | `test_A08_sender_overflow_evicts_oldest`, `test_sender_bounded_overflow` |
| A09 | A telemetry line with noise before `$` was discarded as debug text | parser required `$` at column 0 | resynchronise at the first `$` | `test_A09_serial_resync_after_line_noise` |
| A10 | Pi GATT server could not know the laptop's MTU (BlueZ does not reliably report it to the server), risking oversize notifications | protocol gap | `CONTROL HELLO_MTU` from the central + BlueZ `WriteValue` `mtu` option; gateway re-fragments | `tests/integration::test_hello_mtu_refragments_downstream` |
| A11 | NACK lists (≤ 64 entries = 152 B) do not fit a 64-byte-MTU write | protocol gap | `fit_to_mtu` trims the NACK list; remaining gaps are NACKed next round | `tests/unit/test_link.py::test_fit_to_mtu_trims_nack` |
| A12 | Firmware queue kept pre-fragmented objects at the old payload size after an MTU change | fragmentation fixed at submit time | `TxQueue::refit()` re-fragments untransmitted objects on MTU change | `deploy/esp32_cam/tests/host_tx_queue_test.cpp` |
| A13 | Firmware TxQueue had no teardown; host test leaked under LeakSanitizer | missing API | `TxQueue::clear()` | host test (ASan/LSan clean) |
| A14 | A late `disconnected_callback` from a previous BLE connection could set the *current* connection's event and drop a healthy link (Pi central and laptop client) | lambda closed over the loop variable (found by ruff B023) | event bound per connection (`lambda _c, ev=…: ev.set()`) | `test_A14_disconnect_callbacks_bind_their_own_event` |

## 2. Validation checklist (40 items)

| # | Item | Result / evidence |
|---|---|---|
| 1 | BLE roles | camera = peripheral (NimBLE), Pi = central (Bleak) + peripheral (BlueZ D-Bus), laptop = central. Bleak is not used as a server. |
| 2 | Concurrent BLE operation | not measurable without hardware; `diagnose.sh --full` implemented; fallback = 2nd adapter. **Open risk.** |
| 3 | GATT permissions | DATA notify; CONTROL write + write-without-response; STATUS read. No encryption flags (documented). |
| 4 | MTU negotiation | camera requests 247; Pi acquires MTU via Bleak/BlueZ; laptop sends HELLO_MTU; min 64 enforced in C and Python. |
| 5 | Notification payload limits | packet ≤ MTU−3 checked before every notify (firmware) and by construction (payload_for_mtu); tested S02 for MTU 64/185/247/512. |
| 6 | Packet fragmentation | identical rules C/Python; host and unit tests. |
| 7 | Reassembly | any order, duplicates, mismatched counts, size caps, eviction, expiry — unit tests + S03–S05, S19. |
| 8 | Endianness | little-endian; byte-position test + cross-language vectors. |
| 9 | Frame IDs | u16 per (node, session, stream); session id per boot (S16). Wrap risk documented. |
| 10 | Sequence numbers | per-link u16 window with wrap handling; reset on reconnect; gap statistics. |
| 11 | Refinement association | frame id + unit ref + geometry + base CRC-32; S09. |
| 12 | Bit-plane extraction | tightly packed (C streaming packer = Python), all k, odd sizes. |
| 13 | Exact reconstruction | `base<<(8-k) | lsb` round-trip tests, S08, E4 (`exact_reconstruction_all_frames: true`). |
| 14 | Temporal references | reference id + reconstruction CRC; closed loop; S10. |
| 15 | Keyframe recovery | KEYFRAME_REQUEST relayed end-to-end; S10/S20. |
| 16 | Buffer limits | every queue bounded (camera, gateway store items/bytes/telemetry, reassembly partials, receiver frames). |
| 17 | Queue management | priority then age, explicit eviction/rejection counters; S11/S12. |
| 18 | Connection recovery | reconnect loops with back-off (Pi, laptop); in-flight reset; S06/S07/S16. |
| 19 | Packet loss | NACK + probe; loss sweep up to 30 % (SIMULATED). |
| 20 | Duplicate packets | seq + fragment + completed-key dedup; S05. |
| 21 | Memory management | firmware: ownership transfer, PSRAM/DRAM fallback, ASan/LSan host test; Python: bounded deques/dicts. |
| 22 | Camera compatibility | runtime PID detection (OV2640/OV3660/OV5640/unknown); no assumed sensor. Not hardware-tested. |
| 23 | PSRAM usage | detected; frame buffers/queue in PSRAM; DRAM fallback disables BITPLANE. Not hardware-tested. |
| 24 | MPU6050 compatibility | WHO_AM_I check (0x68, others flagged), standard register map; clones may differ. Not hardware-tested. |
| 25 | Serial protocol compatibility | Arduino formatter (C) ↔ Pi parser (Python) via vectors and a host test of the firmware's own lib copy. |
| 26 | Windows execution | install/configure/diagnose/run/stop executed on Windows 11 + PS 5.1 + Python 3.11 from a clean copy. |
| 27 | Python dependency compatibility | pinned ranges; Windows install resolved numpy 2.4, scipy 1.17, OpenCV 4.14, FastAPI 0.168, Bleak 0.22.3; OpenCV 5 incompatibility fixed (A03). |
| 28 | CUDA device selection | `select_device` requires a successful CUDA kernel; never assumed; CPU default. |
| 29 | Qwen model compatibility | capability probe (`/api/show` capabilities); image only for `vision` models; none installed here. |
| 30 | Configuration consistency | templates validated by tests and `validate_repository.py`; protocol constants generated from one JSON. |
| 31 | Installation scripts | OS/runtime/dependency checks, non-zero exit on failure, never overwrite configs. |
| 32 | Startup and shutdown | pid files, SIGTERM/stop scripts, clean task cancellation, store closed. |
| 33 | Relative paths | all scripts `cd` to their folder; Python resolves paths against the deploy dir; e2e tests run copied folders from another cwd. |
| 34 | Missing imports | every module imported by tests; ruff static analysis. |
| 35 | Security and input validation | all parsers bounds-checked; deflate bomb caps; static file path traversal test; loopback-only dashboard/Ollama. No crypto (documented). |
| 36 | Data integrity | CRC-16 per packet, CRC-32 per unit, byte-exact audit storage of received units. |
| 37 | Logging | rotating file logs (Pi, laptop); firmware serial status lines; health JSON. |
| 38 | Error handling | invalid input counted, never fatal; tasks restart with back-off. |
| 39 | Resource cleanup | BLE clients via context managers; D-Bus disconnect; thread pool shutdown; SQLite close. |
| 40 | Documentation accuracy | statuses use the five required classifications; every number in docs comes from a results file. |

## 3. Remaining risks
1. Pi 5 dual-role BLE stability (unmeasured).
2. Real BLE throughput, especially Pi→laptop pacing without flow control.
3. Camera board / sensor / pin map unverified; brown-outs under radio + camera load.
4. HOG detector unsuitable for prone/occluded people; no labelled evaluation dataset.
5. No authentication/encryption on BLE.
6. Wall-clock TTL on a Pi without RTC battery.
