"""Verify the frozen soccer extract, replay ledgers, and optional original request cache."""

import argparse
import gzip
import hashlib
import json

from research.edge_search_120.a_catalog import CACHE, RESULT, ROOT
from research.edge_search_120.a_source import SERIES, load


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory():
    files = [ROOT / "research/edge_search_120/a_protocol_20261208T0056Z.md"]
    for name in (
        "cutoff_fees.json",
        "candles_cutoff.json",
        "trades_cutoff.json",
        "previously_seen.json.gz",
        "listings_requests.json.gz",
        "candles_requests.json.gz",
        "trades_requests.json.gz",
    ):
        files.append(RESULT / "a_inventory" / name)
    for group in SERIES:
        for name in (
            "listings.json.gz",
            "minutes.json.gz",
            "trade_windows.json.gz",
            "event_ledger.csv",
            "score.json",
        ):
            files.append(RESULT / group / name)
    return {str(path.relative_to(ROOT)): sha(path) for path in files}


def verify(raw):
    pinned = json.loads((RESULT / "a_inventory" / "sha256.json").read_text())
    got = inventory()
    if got != pinned:
        raise ValueError([p for p, h in got.items() if pinned.get(p) != h])
    hashes = set()
    if raw:
        for f in (RESULT / "a_inventory").glob("*_requests.json.gz"):
            for key, record in load(f).items():
                p = CACHE / (key + ".json.gz")
                actual = hashlib.sha256(gzip.decompress(p.read_bytes())).hexdigest()
                if actual != record["sha256"]:
                    raise ValueError(f"request checksum differs: {key}")
                hashes.add(key)
    print("pinned files", len(got), "raw request hashes", len(hashes))


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("--raw-cache", action="store_true")
    verify(arg.parse_args().raw_cache)
