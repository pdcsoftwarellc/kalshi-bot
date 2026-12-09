"""Independently recompute the accepted-order audit from individual raw exchange GETs."""

import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal

from research.edge_search_120.c_public import dump, load
from research.edge_search_120.mention_live_execution import OUT, RAW


def main():
    state = {s["ticker"]: s for s in load(OUT / "orders.json.gz")}
    with (OUT / "orders.csv").open() as f:
        rows = list(csv.DictReader(f))
    requests = load(OUT / "requests.json.gz")["receipts"]
    seen = {}
    body_by_ticker = defaultdict(dict)
    pages = Counter()
    for key, h in requests.items():
        path = RAW / (key + ".json.gz")
        if (
            not path.exists()
            or hashlib.sha256(path.read_bytes()).hexdigest() != h["file_sha256"]
        ):
            path = RAW / (key + "." + h["file_sha256"] + ".json.gz")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == h["file_sha256"]
        raw = load(path)
        if h["path"] == "/historical/cutoff":
            assert load(OUT / "requests.json.gz")["cutoffs"] == raw
            continue
        assert h["path"] in ("/markets/trades", "/historical/trades")
        ticker = h["params"]["ticker"]
        pages[ticker] += 1
        for x in raw["trades"]:
            tid = x["trade_id"]
            if tid in seen:
                assert x == seen[tid]
            seen[tid] = x
            assert x["ticker"] == ticker
            body_by_ticker[ticker][tid] = x
        if raw.get("cursor"):
            next_params = dict(h["params"], cursor=raw["cursor"])
            next_key = hashlib.sha256(
                json.dumps([h["path"], next_params], sort_keys=True).encode()
            ).hexdigest()
            assert next_key in requests
    assert set(pages) == set(state) == {r["ticker"] for r in rows}
    confirmed = 0
    through = 0
    touch = 0
    before_log = 0
    public_trades_in_dated_windows = set()
    for r in rows:
        o = state[r["ticker"]]
        prior_yes, prior_total, strict, touched, strict_before_log = [Decimal(0)] * 5
        bid = Decimal(str(o["price"]))
        for tid, x in body_by_ticker[r["ticker"]].items():
            ts = datetime.fromisoformat(x["created_time"]).timestamp()
            if o["placed"] - 3600 <= ts <= o["polled"]:
                public_trades_in_dated_windows.add(tid)
            if x["is_block_trade"] is not False:
                continue
            side = x.get("taker_outcome_side") or x.get("taker_side")
            q = Decimal(x["count_fp"])
            if o["placed"] - 3600 <= ts < o["placed"]:
                assert side in {"yes", "no"}
                prior_total += q
                if side == "yes":
                    prior_yes += q
            if not (o["placed"] + 2 < ts <= o["polled"]) or side != "yes":
                continue
            no = 100 * Decimal(x["no_price_dollars"])
            if no <= bid:
                touched += q
            if no < bid:
                strict += q
                if o["fill_log_seconds"] and ts <= max(o["fill_log_seconds"]):
                    strict_before_log += q
        for col, amount in [
            ("strict_contracts", strict),
            ("touch_or_through_contracts", touched),
            ("prior_nonblock_contracts", prior_total),
            ("prior_yes_initiated_contracts", prior_yes),
        ]:
            assert Decimal(r[col]) == amount, (r["ticker"], col)
        assert (r["passed_frozen_filter"] == "True") == (
            prior_total >= 10 and 3 * prior_yes >= 2 * prior_total
        )
        assert Decimal(r["actual_cost_cents"]) == bid * Decimal(
            str(o["live"]["filled"])
        )
        assert Decimal(r["actual_fees_cents"]) == 100 * Decimal(str(o["live"]["fees"]))
        confirmed += o["live"]["filled"] == 1
        through += strict >= 1
        touch += touched >= 1
        before_log += o["live"]["filled"] == 1 and strict_before_log >= 1
    metrics = load(OUT / "summary.json")["counts"]["all"]
    assert [confirmed, through, touch, before_log] == [
        metrics[k]
        for k in [
            "actual_full_orders",
            "strict_full_support",
            "touch_or_through_full_support",
            "full_orders_strict_by_last_visible_fill_log",
        ]
    ]
    out = {
        "verified_orders": len(rows),
        "hashed_public_requests": len(requests),
        "trade_pages": sum(pages.values()),
        "distinct_raw_trade_ids": len(seen),
        "distinct_trade_ids_inside_dated_windows": len(public_trades_in_dated_windows),
        "verified_full_fills": confirmed,
        "strict_one_lot": through,
        "touch_or_through_one_lot": touch,
        "strict_by_full_fill_detection": before_log,
    }
    dump(OUT / "verification.json", out)
    print(out)


if __name__ == "__main__":
    main()
