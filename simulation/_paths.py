"""Make the canonical shared/python package importable from simulation scripts."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "shared" / "python"
if str(SHARED) not in sys.path:
    sys.path.insert(0, str(SHARED))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
