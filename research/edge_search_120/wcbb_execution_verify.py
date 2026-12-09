"""Verify the pinned cohort and exposure windows and optionally rebuild raw-page tape identities."""

import argparse
import gzip
import hashlib
import json
from collections import defaultdict
from research.edge_search_120.a_catalog import ROOT
from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.wcbb_execution_inventory import OUT, CACHE, sha


def files():
    sources = list((ROOT / "research/edge_search_120").glob("wcbb_execution*"))
    data = [p for p in OUT.iterdir() if p.name != "manifest.json.gz" and p.is_file()]
    return {str(p.relative_to(ROOT)): sha(p) for p in sources + data if p.is_file()}


def raw_verify():
    identities = load(OUT / "public_requests.json.gz")
    target = load(OUT / "public_inputs.json.gz")["data"]
    observed = defaultdict(set)
    counts = defaultdict(int)
    for k, v in identities.items():
        payload = gzip.decompress((CACHE / (k + ".json.gz")).read_bytes())
        if hashlib.sha256(payload).hexdigest() != v["sha256"]:
            raise ValueError("raw public response hash mismatch")
        if v["path"] not in ("/markets/trades", "/historical/trades"):
            continue
        t = v["params"]["ticker"]
        data = target[t]
        for row in json.loads(payload)["trades"]:
            counts[t] += 1
            if (
                data["earliest_mapped_arrival"]
                < stamp(row["created_time"])
                < data["upper_bound_end"]
            ):
                observed[t].add(row["trade_id"])
    unique = set()
    for t, v in target.items():
        ids = {tr[0] for tr in v["tape"]}
        if (
            ids != observed[t]
            or len(ids) != len(v["tape"])
            or counts[t] != v["source_trade_row_count"]
        ):
            raise ValueError("window IDs disagree")
        if ids & unique:
            raise ValueError("duplicate trade ID across markets")
        unique |= ids
    print(
        "verified original public pages",
        len(identities),
        "unique trade IDs",
        len(unique),
    )


def main(pin, raw):
    if pin:
        values = files()
        save(
            OUT / "manifest.json.gz",
            {
                "sha256": values,
                "actual_calibration_rows": 24,
                "original_signals": 38,
                "data_source": "SSD snapshot 169e1c8d and anonymized public Kalshi trade responses",
                "review": load(OUT / "inventory.json")["source_hashes"],
                "cohort_hash": sha(OUT / "orders.json.gz"),
            },
        )
    spec = load(OUT / "manifest.json.gz")
    for rel, digest in spec["sha256"].items():
        if sha(ROOT / rel) != digest:
            raise ValueError("portable content mismatch: " + rel)
    if raw:
        raw_verify()
    print("verified frozen code and artifacts", len(spec["sha256"]))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--pin", action="store_true")
    p.add_argument("--raw", action="store_true")
    args = p.parse_args()
    main(args.pin, args.raw)
