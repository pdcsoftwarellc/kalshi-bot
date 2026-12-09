"""Coordinate uncached historical Kalshi GETs from simultaneous study workers."""

import fcntl
import time
from pathlib import Path

CLOCK = Path(__file__).resolve().parents[2] / "data/raw/edge-search-120-global-read-clock"


def before_public_get():
    CLOCK.parent.mkdir(parents=True, exist_ok=True)
    with CLOCK.open("a+") as clock:
        fcntl.flock(clock, fcntl.LOCK_EX)
        clock.seek(0)
        last = float(clock.read() or 0)
        time.sleep(max(0, min(0.70, last + 0.70 - time.monotonic())))
        clock.seek(0)
        clock.truncate()
        clock.write(str(time.monotonic()))
        clock.flush()
