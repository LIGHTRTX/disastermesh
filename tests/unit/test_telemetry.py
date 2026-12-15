import pytest

from dmesh_core.telemetry import LineAssembler, TelemetryParseError, format_line, format_sample, parse_line


def test_sample_roundtrip():
    line = format_sample(7, 1234, (1, -2, 1000), (10, -20, 30), 2531, 0)
    p = parse_line(line)
    assert p.kind == "DMT" and p.record.accel_mg == (1, -2, 1000) and p.record.temp_c100 == 2531


@pytest.mark.parametrize("bad", [
    "$DMT,1,1,2,3,4,5,6,7,8,9,0*0000",          # wrong checksum
    "$DMT,1,1,2,3*",                           # truncated checksum
    format_line("DMT", [1, 2, 3]).strip(),     # wrong field count
    format_line("DMX", [1]).strip(),           # unknown sentence
    format_line("DMT", [1, 2, 99999, 0, 0, 0, 0, 0, 0, 0]).strip(),  # int16 overflow
    "$DMT,2,1*" + "0000",                      # protocol version
])
def test_rejects(bad):
    with pytest.raises(TelemetryParseError):
        parse_line(bad)


def test_debug_lines_ignored():
    assert parse_line("hello from arduino") is None


def test_assembler_handles_split_garbage_and_overflow():
    a = LineAssembler()
    line = format_sample(1, 2, (0, 0, 1000), (0, 0, 0), 2500, 0).encode()
    out = a.feed(b"noise\r\n" + line[:10]) + a.feed(line[10:]) + a.feed(b"\xff\xfe$DMT,broken\n")
    out += a.feed(b"\x00\x13" + line)  # junk before '$' -> resynchronised and parsed
    kinds = [k for k, *_ in out]
    assert kinds == ["debug", "ok", "error", "ok"]
    a.feed(b"x" * 1000)
    assert a.stats["overflows"] == 1 and not a.buf
