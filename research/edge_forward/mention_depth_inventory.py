"""Reproduce depth-only coverage inventory without reading any settlement or P&L field."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from research.edge_forward.mention_depth_capture import MAIN
from research.edge_forward.mentions_forward_public import read, write

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/edge-forward/mention-depth"


def inventory():
    frozen = read(OUT / "freeze.json")
    cut = frozen["boundary"]
    old = json.loads(
        (ROOT / "data/raw/edge-169e1c8d/data/paper/mentions.json").read_bytes()
    )
    seed = read(OUT / "placement-inventory-seed.json.gz")

    def counts(orders):
        return {
            "regular_records": len(orders),
            "events": len({r["event"] for r in orders}),
            "distinct_tickers": len({r["ticker"] for r in orders}),
            "both_entry_bid_sizes": sum(bool(r["depth_keys"]) for r in orders),
        }

    baseline = [
        {
            "event": r["event"],
            "ticker": r["ticker"],
            "depth_keys": [
                k
                for k in r
                if k
                in (
                    "yes_bid_size",
                    "no_bid_size",
                    "bid_size",
                    "ask_size",
                    "orderbook_fp",
                    "book",
                )
            ],
        }
        for r in old["orders"]
        if r["rule"] in ("mention_no", "mention_mirror")
        and r["family"] != "sports broadcasts"
        and r["ticker"].partition("-")[0] in old["non_sports_series"]
    ]
    cost = MAIN / "data/raw/cost-research-v1"
    direct = subprocess.run(
        ["rg", "-l", "-m1", '"orderbook_fp"|"orderbooks"', str(cost)],
        capture_output=True,
        check=False,
    )
    if direct.returncode not in (0, 1):
        raise RuntimeError(direct.stderr.decode())
    log = seed["quote_log"]
    result = {
        "boundary": cut,
        "source_snapshot": "169e1c8d",
        "snapshot": counts(baseline),
        "current_boundary": counts(seed["regular_records"]),
        "captured_current_source_sha256": seed["source_sha256"],
        "cost_files": sum(1 for _ in cost.glob("*.json")),
        "cost_responses_with_direct_book_fields": len(direct.stdout.splitlines()),
        "other_public_minute_candles": "quote/volume without two best-bid displayed quantities or independent pre-placement receipt",
        "regular_recorder_quote_log": log,
        "vocabulary_receipts": seed["vocabulary"],
        "historical_scored_events": 0,
        "historical_missing": "No timestamped two-sided direct book with both best bid quantities within 10 seconds before the original placements was identified.",
        "public_third_party_archive": "Previously checked commercial catalog lacks downloadable authenticated snapshots under this public-only study. A coverage date or trade-size field cannot supply a placement-time bid size.",
    }
    write(OUT / "inventory.json", result)
    return result


def seed():
    target = OUT / "placement-inventory-seed.json.gz"
    if target.exists():
        return
    source = MAIN / "data/paper/mentions.json"
    b = source.read_bytes()
    data = json.loads(b)
    frozen = read(OUT / "freeze.json")
    from datetime import datetime

    epoch = datetime.fromisoformat(frozen["boundary"]).timestamp()
    keys = []
    for o in data["orders"]:
        if (
            o["rule"] not in ("mention_mirror", "mention_no")
            or o["family"] == "sports broadcasts"
            or o["ticker"].partition("-")[0] not in data["non_sports_series"]
            or o["placed"] > epoch
        ):
            continue
        keys.append(
            {
                "ticker": o["ticker"],
                "event": o["event"],
                "placed": o["placed"],
                "rule": o["rule"],
                "depth_keys": [
                    k
                    for k in o
                    if k
                    in (
                        "yes_bid_size",
                        "no_bid_size",
                        "bid_size",
                        "ask_size",
                        "orderbook_fp",
                        "book",
                    )
                ],
            }
        )
    vocab = read(MAIN / "data/paper/vocabulary.json")["calls"]
    posted = [
        l
        for c in vocab.values()
        for l in c.get("legs", {}).values()
        if l.get("book") and l.get("checked") and l["checked"] <= epoch
    ]
    placed = {o["ticker"]: o["placed"] for o in keys}
    good = [
        l
        for l in posted
        if all(
            l["book"].get(k) is not None for k in ("bid", "ask", "bid_size", "ask_size")
        )
        and l["ticker"] in placed
        and 0 < placed[l["ticker"]] - l["checked"] <= 10
    ]
    lines = [
        s
        for s in (MAIN / "logs/mentions.log").read_text().splitlines()
        if " quote " in s
    ]
    write(
        target,
        {
            "source_sha256": hashlib.sha256(b).hexdigest(),
            "regular_records": keys,
            "vocabulary": {
                "calls_in_current_file": len(vocab),
                "posting_book_receipts": len(posted),
                "exact_timing_matches": len(good),
            },
            "quote_log": {
                "quote_lines_at_inventory": len(lines),
                "quote_lines_with_displayed_size_fields": sum(
                    bool(re.search("bid_size|ask_size|depth|contracts at", s))
                    for s in lines
                ),
            },
            "field_definition": "placement-time depth only; size_through is a later cumulative print counter",
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", action="store_true")
    if p.parse_args().seed:
        seed()
    print(inventory())
