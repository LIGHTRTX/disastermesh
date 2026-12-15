"""Host test: the firmware's own copy of dm_telemetry (lib/) produces lines the Pi parser accepts.
Run: python -m pytest deploy/arduino_uno/tests   (needs a C compiler; skipped otherwise)."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "shared" / "python"))


def test_firmware_lines_parse(tmp_path):
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("no C compiler")
    src = tmp_path / "t.c"
    src.write_text(r'''#include <stdio.h>
#include "dm_telemetry.h"
int main(void){ char b[DM_LINE_MAX]; int16_t a[3]={-32768,0,32767}, g[3]={-25000,1,25000}, o[3]={1,2,3};
 dm_format_boot(b,sizeof b,100,0x68,4); fputs(b,stdout);
 dm_format_calibration(b,sizeof b,400,o,o); fputs(b,stdout);
 dm_format_sample(b,sizeof b,65535,4294967295UL,a,g,-4000,15); fputs(b,stdout);
 dm_format_error(b,sizeof b,3); fputs(b,stdout); return 0; }''')
    exe = tmp_path / "t"
    subprocess.run([cc, "-std=c99", "-Wall", "-I", str(HERE / "lib/dm_telemetry"), str(src),
                    str(HERE / "lib/dm_telemetry/dm_telemetry.c"), "-o", str(exe)], check=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout
    from dmesh_core.telemetry import LineAssembler
    res = LineAssembler().feed(out.encode())
    kinds = [v.kind for k, v, _ in res if k == "ok"]
    assert kinds == ["DMB", "DMC", "DMT", "DME"], res
    rec = [v for k, v, _ in res if k == "ok" and v.kind == "DMT"][0].record
    assert rec.accel_mg == (-32768, 0, 32767) and rec.status == 15 and rec.sensor_ms == 4294967295
