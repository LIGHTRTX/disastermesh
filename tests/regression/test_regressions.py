"""One regression test per defect recorded in ENGINEERING_AUDIT.md (IDs match)."""
import re

from dmesh_core import constants as C
from dmesh_core.link import fragment_unit
from dmesh_core.packet import Unit, decode_packet
from dmesh_core.receiver import ReceiverEngine
from dmesh_core.store import StoreForwardQueue


def test_A01_empty_store_not_replaced(root):
    from simulation.network.netsim import Simulation
    store = StoreForwardQueue()
    assert not store  # empty container is falsy - the original bug
    sim = Simulation(store=store)
    assert sim.store is store


def test_A02_invalid_unit_retransmission_accepted():
    rx = ReceiverEngine()
    good = Unit(C.CT_RAW_GRAY8, bytes(16), ref_frame_id=1, width=4, height=4).encode()
    bad = bytearray(good)
    bad[-1] ^= 0xFF
    seq = 0

    def send(data):
        nonlocal seq
        for p in fragment_unit(bytes(data), payload_size=200, node_id=1, session_id=1, stream_id=0,
                               frame_id=1, layer=0, priority=2):
            p.seq = seq
            seq += 1
            rx.on_bytes(p.encode(), 0)
    send(bad)
    assert not any(decode_packet(r).type == C.PT_ACK for r in rx.out)  # corrupt -> not ACKed
    send(good)  # retransmitted intact copy must be accepted, not treated as a duplicate
    assert (1, 1, 0, 1) in rx.frames


def test_A03_opencv_pinned_below_5(root):
    req = (root / "deploy/laptop_windows/requirements.txt").read_text()
    assert re.search(r"opencv-python-headless>=4\.\d+,<5", req)


def test_A04_powershell_native_calls_judged_by_exit_code(root):
    common = (root / "deploy/laptop_windows/_common.ps1").read_text()
    assert '$ErrorActionPreference = "Continue"' in common and "Test-Native" in common
    inst = (root / "deploy/laptop_windows/install.ps1").read_text()
    assert "2>$null" not in inst


def test_A05_background_start_without_redirection(root):
    run = (root / "deploy/laptop_windows/run.ps1").read_text()
    start = [l for l in run.splitlines() if "Start-Process" in l and not l.strip().startswith("#")]
    assert start and not any("RedirectStandard" in l for l in start)


def test_A06_telemetry_formatter_nul_bound(root, tmp_path):
    import shutil
    import subprocess
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        import pytest
        pytest.skip("no C compiler")
    src = tmp_path / "t.c"
    src.write_text('#include "dm_telemetry.h"\n#include <string.h>\nint main(void){char b[64];'
                   'size_t n=dm_format_error(b,sizeof b,2); if(n!=strlen("$DME,1,2*XXXX\\n")) return 1;'
                   'memset(b,0x55,sizeof b); n=dm_format_error(b,n,2); return n!=0;}\n')
    exe = tmp_path / "t"
    subprocess.run([cc, "-std=c99", "-I", str(root / "shared/c"), str(src), str(root / "shared/c/dm_telemetry.c"),
                    "-o", str(exe)], check=True)
    assert subprocess.run([str(exe)]).returncode == 0  # exact-size buffer (no room for NUL) is refused


def test_A07_store_restart_clock_documented(root):
    assert "clock" in (root / "KNOWN_LIMITATIONS.md").read_text().lower()


def test_A08_sender_overflow_evicts_oldest():
    from dmesh_core.link import ReliableSender, SenderConfig
    s = ReliableSender(SenderConfig(max_objects=2))
    mk = lambda f: fragment_unit(b"x" * 10, payload_size=100, node_id=1, session_id=1, stream_id=0,  # noqa: E731
                                 frame_id=f, layer=0, priority=2)
    s.submit(mk(1), priority=2, now=0)
    s.submit(mk(2), priority=2, now=1)
    s.submit(mk(3), priority=2, now=2)
    assert {k[3] for k in s.objects} == {2, 3}


def test_A09_serial_resync_after_line_noise():
    from dmesh_core.telemetry import LineAssembler, format_sample
    a = LineAssembler()
    out = a.feed(b"\xff\x00" + format_sample(1, 2, (0, 0, 1000), (0, 0, 0), 2500, 0).encode())
    assert [k for k, *_ in out] == ["ok"]


def test_A14_disconnect_callbacks_bind_their_own_event(root):
    """A late disconnect callback of a previous connection must not tear down the next one."""
    for f in ("deploy/raspberry_pi/src/dmesh_gateway/ble/central.py", "deploy/laptop_windows/src/dmesh_laptop/ble/client.py"):
        text = (root / f).read_text()
        assert "disconnected_callback=lambda _c, ev=" in text, f
