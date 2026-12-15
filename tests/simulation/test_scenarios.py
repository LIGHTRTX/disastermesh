import pytest

from simulation.scenarios.scenarios import SCENARIOS, run


@pytest.mark.slow
@pytest.mark.parametrize("sid", sorted(SCENARIOS))
def test_scenario(sid):
    r = run(sid)
    failed = [c for c in r["checks"] if not c["passed"]]
    assert r["passed"], f"{sid}: {r.get('error') or failed}"


def test_mock_arduino_stream_parses():
    from dmesh_core.telemetry import LineAssembler
    from simulation.hardware_mocks.arduino import MockArduino
    m = MockArduino()
    out = LineAssembler().feed(m.boot_lines() + m.read(2.0))
    kinds = [v.kind for k, v, _ in out if k == "ok"]
    assert kinds[:2] == ["DMB", "DMC"] and kinds.count("DMT") == 40
