"""Mock Arduino Uno + MPU6050: produces the same DMT/1 byte stream as the firmware (SIMULATED)."""
import math
import random

from dmesh_core.telemetry import format_sample


class MockArduino:
    def __init__(self, seed=1, rate_hz=20.0, noise=0.01):
        self.rng = random.Random(seed)
        self.rate_hz, self.noise, self.seq, self.t_ms = rate_hz, noise, 0, 0

    def boot_lines(self):
        from dmesh_core.telemetry import format_line
        return (format_line("DMB", [100, 0x68, 4]) + format_line("DMC", [400, 0, 0, 0, 0, 0, 0])).encode()

    def read(self, seconds):
        out = []
        for _ in range(int(seconds * self.rate_hz)):
            self.t_ms += int(1000 / self.rate_hz)
            sway = math.sin(self.t_ms / 1000.0)
            acc = tuple(int(v * 1000 + self.rng.gauss(0, self.noise * 1000)) for v in (0.05 * sway, 0.0, 1.0))
            gyr = tuple(int(self.rng.gauss(0, 30)) for _ in range(3))
            out.append(format_sample(self.seq & 0xFFFF, self.t_ms, acc, gyr, 2500, 0))
            self.seq += 1
        return "".join(out).encode()
