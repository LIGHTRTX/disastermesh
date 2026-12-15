"""Cross-language protocol validation: Python <-> C (shared/c) byte-for-byte."""
import json
import shutil
import subprocess
import sys

import pytest

from dmesh_core.packet import Packet, ProtocolError, decode_packet
from dmesh_core.telemetry import format_line, parse_line


def vectors(root):
    return json.loads((root / "shared/test_vectors/mve_ble_v1_vectors.json").read_text())


def test_generated_files_current(root):
    for script in ("gen_constants.py", "gen_vectors.py"):
        r = subprocess.run([sys.executable, str(root / "tools/protocol_validator" / script), "--check"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr


def test_python_matches_vectors(root):
    v = vectors(root)
    for p in v["packets"]:
        fields = {k: p[k] for k in ("version", "type", "flags", "node_id", "stream_id", "layer", "session_id",
                                    "frame_id", "seq", "frag_index", "frag_count", "timestamp_ms")}
        assert Packet(**fields, payload=bytes.fromhex(p["payload"])).encode().hex() == p["encoded"]
        d = decode_packet(bytes.fromhex(p["encoded"]))
        assert d.frame_id == p["frame_id"] and d.payload.hex() == p["payload"]
    for b in v["invalid"]:
        with pytest.raises(ProtocolError) as e:
            decode_packet(bytes.fromhex(b["data"]))
        assert e.value.code == b["code"]
    for t in v["telemetry_lines"]:
        assert format_line(t["kind"], t["fields"]).rstrip("\n") == t["line"]
        assert parse_line(t["line"]).fields == t["fields"]


@pytest.mark.toolchain
def test_c_harness(root, tmp_path):
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        pytest.skip("no C compiler")
    exe = tmp_path / "harness"
    srcs = [str(p) for p in sorted((root / "shared/c").glob("*.c"))]
    flags = ["-std=c99", "-Wall", "-Wextra", "-Werror", "-O1"]
    if sys.platform.startswith("linux"):
        flags += ["-fsanitize=address,undefined"]
    subprocess.run([cc, *flags, "-I", str(root / "shared/c"), *srcs,
                    str(root / "tests/cross_language/c_harness.c"), "-o", str(exe)], check=True)
    r = subprocess.run([str(exe), str(root / "shared/test_vectors/mve_ble_v1_vectors.txt")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 failed" in r.stdout


@pytest.mark.toolchain
def test_firmware_txqueue_host(root, tmp_path):
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no C++ compiler")
    fw = root / "deploy/esp32_cam"
    exe = tmp_path / "txq"
    flags = ["-std=c++17", "-Wall", "-Wextra", "-Werror"]
    if sys.platform.startswith("linux"):
        flags += ["-fsanitize=address,undefined"]
    subprocess.run([cxx, *flags, "-I", str(fw / "firmware/include"), "-I", str(fw / "firmware/lib/mve_ble"),
                    str(fw / "tests/host_tx_queue_test.cpp"), str(fw / "firmware/src/tx_queue.cpp"),
                    str(fw / "firmware/lib/mve_ble/mve_ble.c"), str(fw / "firmware/lib/mve_ble/mve_bitplane.c"),
                    "-o", str(exe)], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    assert r.returncode == 0 and "all checks passed" in r.stdout, r.stdout + r.stderr


def test_shared_copies_in_sync(root):
    r = subprocess.run([sys.executable, str(root / "scripts/sync_shared.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
