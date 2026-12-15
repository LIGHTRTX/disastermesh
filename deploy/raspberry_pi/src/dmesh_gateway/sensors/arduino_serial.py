"""Arduino Uno (MPU6050) USB-serial receiver. Status: IMPLEMENTED BUT NOT HARDWARE-TESTED.

Parses the exact DMT/1 line format emitted by deploy/arduino_uno/src/main.cpp
(shared/c/dm_telemetry.c) using dmesh_core.telemetry, and hands valid samples to the
gateway engine. Runs pyserial in a thread; results are marshalled into the asyncio loop.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time

from dmesh_core.telemetry import LineAssembler

log = logging.getLogger("dmesh.sensors.arduino")

KNOWN_VIDS = {0x2341: "Arduino", 0x2A03: "Arduino.org", 0x1A86: "CH340 (clone)", 0x0403: "FTDI",
              0x10C4: "CP210x"}


def find_port(preferred: str = "auto") -> str | None:
    if preferred and preferred != "auto":
        return preferred
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    for p in ports:
        if p.vid in KNOWN_VIDS:
            return p.device
    for p in ports:
        if "ttyACM" in p.device or "ttyUSB" in p.device:
            return p.device
    return None


class ArduinoReader:
    def __init__(self, engine, cfg: dict, loop: asyncio.AbstractEventLoop, stop: asyncio.Event):
        self.engine = engine
        self.cfg = cfg["serial"]
        self.loop = loop
        self.stop = stop
        self.asm = LineAssembler()
        self.state = {"port": None, "connected": False, "boot": None, "calibration": None,
                      "last_error": None, "last_sample_at": None}
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="arduino-serial", daemon=True)
        self._thread.start()

    def _deliver(self, rec):
        self.engine.ingest_telemetry(rec, int(time.monotonic() * 1000))

    def handle_lines(self, items):
        for kind, val, text in items:
            if kind == "ok":
                if val.kind == "DMT":
                    self.state["last_sample_at"] = time.time()
                    self.loop.call_soon_threadsafe(self._deliver, val.record)
                elif val.kind == "DMB":
                    self.state["boot"] = {"fw": val.fields[0], "who_am_i": val.fields[1],
                                          "status": val.fields[2]}
                    log.info("Arduino boot: fw=%s WHO_AM_I=0x%02X status=%s", *val.fields)
                elif val.kind == "DMC":
                    self.state["calibration"] = val.fields
                elif val.kind == "DME":
                    self.state["last_error"] = val.fields[0]
                    log.warning("Arduino reported error code %s", val.fields[0])
            elif kind == "error":
                log.debug("bad telemetry line %r: %s", text, val)

    def _run(self):
        import serial
        while not self.stop.is_set():
            port = find_port(self.cfg["port"])
            if not port:
                self.state["connected"] = False
                time.sleep(2)
                continue
            try:
                with serial.Serial(port, int(self.cfg["baud"]), timeout=0.5) as s:
                    self.state.update(port=port, connected=True)
                    log.info("Arduino serial open on %s", port)
                    while not self.stop.is_set():
                        data = s.read(256)
                        if data:
                            self.handle_lines(self.asm.feed(data))
            except Exception as e:  # unplugged, permission denied, ...
                self.state.update(connected=False, last_error=str(e))
                log.warning("serial %s: %s", port, e)
                time.sleep(2)

    def snapshot(self):
        return dict(self.state, parser=self.asm.stats)
