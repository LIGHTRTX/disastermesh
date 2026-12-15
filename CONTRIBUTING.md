# Contributing

## Ground rules
- **Honesty of claims.** Use the five status labels exactly: IMPLEMENTED AND TESTED,
  IMPLEMENTED BUT NOT HARDWARE-TESTED, SIMULATED, NOT IMPLEMENTED, ADDITIONAL HARDWARE REQUIRED.
  Every number in documentation must come from a results file. Never report simulated results as
  physical, and never invent pin maps, sensor models or throughput figures.
- **BLE only** for visual data. No Wi-Fi/IP fallback, silent or otherwise.
- **Provenance.** Any new reconstruction path must set a provenance label; estimated content is
  never labelled ORIGINAL_RECEIVED.
- No secrets, personal data, datasets or model weights in Git.

## Protocol changes
1. Edit `shared/protocol/mve_ble_v1.json` and `shared/protocol/MVE-BLE-1.md`.
2. `python tools/protocol_validator/gen_constants.py` and `gen_vectors.py`.
3. Update both `shared/c` and `shared/python/dmesh_core`; the C harness must pass the vectors.
4. `python scripts/sync_shared.py` (copies into device folders). Never edit the copies in `deploy/`.
5. Header/semantic changes require a new protocol version.

## Workflow
```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
python scripts/run_all_tests.py --quick     # before every commit
python scripts/run_all_tests.py             # before a PR (includes e2e + firmware builds)
```
Each bug fix gets a regression test (`tests/regression`) and an entry in ENGINEERING_AUDIT.md.
Style: `ruff check .`; C99 / C++17 with `-Wall -Wextra`; PowerShell scripts ASCII-only and
compatible with Windows PowerShell 5.1; shell scripts `set -euo pipefail` and `cd` to their folder.
