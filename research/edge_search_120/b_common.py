"""Frozen B weather study constants and local input helpers."""

import gzip
import hashlib
import json
import os
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from research.edge_discovery.inventory import ROOT

FIRST, LAST, SPLIT = date(2026, 10, 9), date(2026, 12, 5), date(2026, 11, 22)
CACHE = Path(os.environ.get("KALSHI_B_RESEARCH_CACHE", ROOT / "data/raw/edge-search-b"))
OUT = Path(
    os.environ.get(
        "KALSHI_B_RESEARCH_OUTPUT", ROOT / "research/results/edge-search-120/b_weather"
    )
)
SOURCE = "https://madis-data.ncep.noaa.gov/madisPublic1/data/archive"
AFOS = "https://mesonet.agron.iastate.edu/cgi-bin/afos/retrieve.py"
HIGH = {
    "KXHIGHCHI": "MDW",
    "KXHIGHMIA": "MIA",
    "KXHIGHAUS": "AUS",
    "KXHIGHLAX": "LAX",
    "KXHIGHDEN": "DEN",
    "KXHIGHPHIL": "PHL",
    "KXHIGHTBOS": "BOS",
}
LOW = {"KXLOWTMIA": "MIA", "KXLOWTPHIL": "PHL", "KXLOWTBOS": "BOS", "KXLOWTATL": "ATL"}
SERIES = HIGH | LOW
TZ = {
    s: ZoneInfo("America/" + tz)
    for s, tz in {
        "MDW": "Chicago",
        "MIA": "New_York",
        "AUS": "Chicago",
        "LAX": "Los_Angeles",
        "DEN": "Denver",
        "PHL": "New_York",
        "BOS": "New_York",
        "ATL": "New_York",
    }.items()
}
ABBR = {
    "EST": -5,
    "EDT": -4,
    "CST": -6,
    "CDT": -5,
    "MST": -7,
    "MDT": -6,
    "PST": -8,
    "PDT": -7,
}
PREFIX = re.compile(
    rb"(" + b"|".join(s.encode() for s in SERIES) + rb")-(\d\d[A-Z]{3}\d\d)\b"
)


def days():
    for i in range((LAST - FIRST).days + 1):
        yield FIRST + timedelta(days=i)


def event(series, day):
    return series + "-" + day.strftime("%y%b%d").upper()


def sha(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dump(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    b = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if p.suffix == ".gz":
        b = gzip.compress(b, mtime=0)
    tmp = p.with_suffix(".part")
    tmp.write_bytes(b)
    tmp.replace(p)


def load(p):
    b = p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix == ".gz" else b)


def utc(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat()
