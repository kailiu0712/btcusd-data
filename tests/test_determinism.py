import runpy
from pathlib import Path

MAIN_FILE = Path(__file__).resolve().parents[1] / "main.py"


def run_tape():
    return runpy.run_path(str(MAIN_FILE))["exchange"].tape


def test_fixed_seed_gives_identical_tape():
    tape1 = run_tape()
    tape2 = run_tape()

    assert tape1, "Simulation produced no events to compare"
    assert tape1 == tape2
