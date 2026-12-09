"""Measure the gap between a nominal AAA update and actual trading, without scoring P&L."""

import argparse
import csv
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from research.edge_discovery.rules import fee
from research.edge_search_120.c1_backfill import trades
from research.edge_search_120.c_public import ASOF, Public, dump, load, timestamp
from research.edge_search_120.d_data import fixture_day
from research.edge_search_120.e_gas import DATA, OUT


def acquire():
    inp = load(OUT / "markets.json.gz")
    api = Public(DATA / "requests")
    windows = {}
    for e, ms in inp["markets"].items():
        # Select the actually settled winner purely to bound prices bought by anyone after 03:00.
        winners = [
            m
            for m in ms
            if m["settlement_value_dollars"] is not None and float(m["settlement_value_dollars"]) == 1
        ]
        if len(winners) != 1:
            continue
        m = winners[0]
        start = datetime.combine(fixture_day(e), time(3), tzinfo=ZoneInfo("America/New_York")).timestamp()
        end = min(timestamp(m["close_time"]), ASOF)
        if start >= end:
            windows[e] = {"start": start, "end": end, "winner": m["ticker"], "trades": []}
            continue
        tape = trades(api, m["ticker"], start - 0.001, end)
        windows[e] = {"start": start, "end": end, "winner": m["ticker"], "trades": tape}
    dump(OUT / "oracle_windows.json.gz", {"windows": windows, "requests": api.refs, "cutoff": api.cut})


def replay():
    w = load(OUT / "oracle_windows.json.gz")["windows"]
    inv = load(OUT / "markets.json.gz")
    receipts = load(OUT / "receipts_v3.json.gz")["by_date"]
    rows = []
    for e, r in sorted(w.items(), key=lambda kv: fixture_day(kv[0])):
        d = fixture_day(e).isoformat()
        stamp = r["start"]
        prints = [
            x
            for x in r["trades"]
            if x["block"] is False and x["side"] == "yes" and stamp <= x["ts"] < r["end"]
        ]
        cheap = []
        all_sizes = []
        for t in prints:
            charge = fee(inv["fees"], e, t["ts"], t["yes"], False)
            if charge is not None and t["yes"] + charge <= 98 + 1e-8:
                all_sizes.append(t)
                if Decimal(t["size"]) >= 1:
                    cheap.append(t)
        rolling_sufficient = [
            t["ts"]
            for t in all_sizes
            if sum(Decimal(x["size"]) for x in all_sizes if t["ts"] - 15 < x["ts"] <= t["ts"]) >= 1
        ]
        sources = receipts.get(d, {})
        known = [
            timestamp(v["receipt_utc"])
            for k in ("chronological_official",)
            if (v := sources.get(k)) and v["same_et_day"]
        ]
        receipt = min(known, default=None)
        last = max((x["ts"] for x in cheap), default=None)
        rows.append(
            {
                "event": e,
                "date": d,
                "winning_ticker_used_in_hindsight": r["winner"],
                "nominal_03_et": stamp,
                "market_close": r["end"],
                "window_minutes": (r["end"] - stamp) / 60,
                "buyer_prints": len(prints),
                "last_15s_cumulative_one_lot_within_cap": max(rolling_sufficient, default=None),
                "single_prints_at_least_one_within_oracle_cap": len(cheap),
                "last_qualifying_print": last,
                "latest_confirmed_source_for_rule": receipt,
                "receipt_minus_last_print_minutes": (receipt - last) / 60 if receipt and last else None,
            }
        )
    with (OUT / "timing_bound.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    out = {
        "events": len(rows),
        "at_least_one_print_with_fees_in_hindsight": sum(
            bool(r["single_prints_at_least_one_within_oracle_cap"]) for r in rows
        ),
        "known_receipt_preceding_last_cheap_one_contract_print": sum(
            r["receipt_minus_last_print_minutes"] is not None and r["receipt_minus_last_print_minutes"] < 0
            for r in rows
        ),
    }
    comparable = [r for r in rows if r["last_15s_cumulative_one_lot_within_cap"] is not None]
    timed = [r for r in comparable if r["latest_confirmed_source_for_rule"] is not None]
    out["hindsight_cumulative_one_contract_dates"] = len(comparable)
    out["cumulative_dates_with_receipt"] = len(timed)
    out["receipt_precedes_last_cumulative_one_contract_window"] = sum(
        r["latest_confirmed_source_for_rule"] < r["last_15s_cumulative_one_lot_within_cap"] for r in timed
    )
    dump(OUT / "timing_bound.json", out)
    print(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--acquire", action="store_true")
    args = p.parse_args()
    if args.acquire:
        acquire()
    replay()
