"""Arduino Uno / MPU6050 serial line protocol ("DMT/1") parser and formatter.

Lines are ASCII, terminated by "\\n" (an optional preceding "\\r" is ignored):

  $DMB,1,<fw_version>,<who_am_i>,<status>*XXXX          boot / sensor identification
  $DMC,1,<samples>,<ax>,<ay>,<az>,<gx>,<gy>,<gz>*XXXX   calibration offsets (raw LSB)
  $DMT,1,<seq>,<ms>,<ax>,<ay>,<az>,<gx>,<gy>,<gz>,<t>,<status>*XXXX   sample
  $DME,1,<code>*XXXX                                    error

Units in $DMT: acceleration milli-g, angular rate centi-deg/s, temperature centi-degC,
ms = Arduino millis(). XXXX = CRC-16/CCITT-FALSE (uppercase hex) of the bytes strictly
between '$' and '*'. Lines not starting with '$' are debug text and are counted, not parsed.

The same format is produced by shared/c/dm_telemetry.c (used by the Arduino firmware);
the cross-language vectors check both agree.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import constants as C
from .packet import TelemetryRecord, crc16_ccitt

PROTO = "1"
MAX_LINE = 160
I16 = (-32768, 32767)


class TelemetryParseError(ValueError):
    pass


def _checksum(body: str) -> str:
    return f"{crc16_ccitt(body.encode('ascii')):04X}"


def format_line(kind: str, fields: list[int | str]) -> str:
    body = ",".join([kind, PROTO] + [str(f) for f in fields])
    return f"${body}*{_checksum(body)}\n"


def format_sample(seq, ms, accel_mg, gyro_cdps, temp_c100, status) -> str:
    return format_line("DMT", [seq, ms, *accel_mg, *gyro_cdps, temp_c100, status])


@dataclass
class ParsedLine:
    kind: str
    fields: list[int]
    record: TelemetryRecord | None = None


def parse_line(line: str) -> ParsedLine | None:
    """Parse one line. Returns None for non-protocol (debug) lines; raises on corrupt lines."""
    line = line.rstrip("\r\n")
    if not line.startswith("$"):
        return None
    if len(line) > MAX_LINE:
        raise TelemetryParseError("line too long")
    star = line.rfind("*")
    if star < 0 or len(line) - star != 5:
        raise TelemetryParseError("missing checksum")
    body, crc = line[1:star], line[star + 1:]
    try:
        body.encode("ascii")
    except UnicodeEncodeError as e:
        raise TelemetryParseError("non-ascii") from e
    if _checksum(body) != crc.upper():
        raise TelemetryParseError("checksum mismatch")
    parts = body.split(",")
    kind, proto = parts[0], parts[1] if len(parts) > 1 else ""
    if proto != PROTO:
        raise TelemetryParseError(f"unsupported telemetry protocol {proto!r}")
    expected = {"DMB": 3, "DMC": 7, "DMT": 10, "DME": 1}
    if kind not in expected:
        raise TelemetryParseError(f"unknown sentence {kind}")
    if len(parts) - 2 != expected[kind]:
        raise TelemetryParseError(f"{kind}: expected {expected[kind]} fields, got {len(parts) - 2}")
    try:
        vals = [int(p) for p in parts[2:]]
    except ValueError as e:
        raise TelemetryParseError("non-integer field") from e
    rec = None
    if kind == "DMT":
        seq, ms, ax, ay, az, gx, gy, gz, t, st = vals
        for v in (ax, ay, az, gx, gy, gz, t):
            if not I16[0] <= v <= I16[1]:
                raise TelemetryParseError("value out of int16 range")
        if not 0 <= seq <= 0xFFFF or not 0 <= ms <= 0xFFFFFFFF or not 0 <= st <= 0xFF:
            raise TelemetryParseError("header field out of range")
        rec = TelemetryRecord(C.TSRC_MPU6050_ARDUINO, st, seq, ms, (ax, ay, az), (gx, gy, gz), t)
    return ParsedLine(kind, vals, rec)


class LineAssembler:
    """Accumulates raw serial bytes into lines, bounded against garbage input."""

    def __init__(self):
        self.buf = bytearray()
        self.stats = {"lines": 0, "debug": 0, "errors": 0, "overflows": 0}

    def feed(self, data: bytes):
        out = []
        self.buf.extend(data)
        while True:
            i = self.buf.find(b"\n")
            if i < 0:
                if len(self.buf) > MAX_LINE * 2:
                    self.buf.clear()
                    self.stats["overflows"] += 1
                break
            raw = bytes(self.buf[:i])
            del self.buf[:i + 1]
            text = raw.decode("ascii", errors="replace")
            start = text.find("$")
            if start > 0:  # resync: line noise before the sentence start
                text = text[start:]
            try:
                p = parse_line(text)
            except TelemetryParseError as e:
                self.stats["errors"] += 1
                out.append(("error", str(e), text))
                continue
            if p is None:
                self.stats["debug"] += 1
                out.append(("debug", text, text))
            else:
                self.stats["lines"] += 1
                out.append(("ok", p, text))
        return out
