"""Describe ask availability around the same preselected crossing; a data-coverage check only."""

import hashlib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from research.edge_search_120.a_catalog import Reader, ROOT
from research.edge_search_120.a_source import compact_bar, load, save, stamp
from research.edge_search_120.f_history_market import PRIMARY
from research.edge_search_120.f_history_replay import quote
from research.edge_search_120.f_history_source import OUT
import argparse

OFFSETS = tuple(range(-5, 3))


def fetch():
    selected = OUT / "primary_opportunities.json.gz"
    assert hashlib.sha256(selected.read_bytes()).hexdigest() == PRIMARY
    rows = load(selected)
    inputs = load(OUT / "primary_market_inputs.json.gz")
    api = Reader(ROOT / "data/raw/edge-search-120-f-history/kalshi")
    cut = api.get("/historical/cutoff", refresh=True)
    mc = stamp(cut["market_settled_ts"])
    series = "KXNBAPTS"

    def one(r):
        event = r["event"]
        t = r["ticker"]
        base = int(r["wall_ts"] // 60) * 60
        settled = inputs["data"][event]["market"]["settlement_ts"]
        route = (
            f"/historical/markets/{t}/candlesticks"
            if settled and stamp(settled) < mc
            else f"/series/{series}/markets/{t}/candlesticks"
        )
        bars = api.get(
            route,
            start_ts=base + (min(OFFSETS) - 1) * 60,
            end_ts=base + max(OFFSETS) * 60,
            period_interval=1,
        )["candlesticks"]
        return event, [
            compact_bar(b) for b in bars if (b["end_period_ts"] - base) // 60 in OFFSETS
        ]

    with ThreadPoolExecutor(3) as pool:
        data = dict(pool.map(one, rows))
    save(
        OUT / "liquidity_inputs.json.gz",
        {"cutoff": cut, "data": data, "selection_sha256": PRIMARY},
    )
    save(OUT / "liquidity_requests.json.gz", api.log)
    api.close()


def summarize():
    inp = load(OUT / "liquidity_inputs.json.gz")
    market = load(OUT / "primary_market_inputs.json.gz")
    r = load(OUT / "primary_opportunities.json.gz")
    fees = market["fees"]
    counts = defaultdict(Counter)
    rows = []
    for row in r:
        e = row["event"]
        m = market["data"][e]["market"]
        bars = {b[0]: b for b in inp["data"][e]}
        base = int(row["wall_ts"] // 60) * 60
        for off in OFFSETS:
            ts = base + 60 * off
            q = quote(m, fees, ts, bars.get(ts))
            open_now = stamp(m["open_time"]) <= ts < stamp(m["close_time"])
            counts[off]["events"] += 1
            counts[off]["open_at_minute_end"] += int(open_now)
            counts[off]["open_with_candle"] += int(open_now and bool(bars.get(ts)))
            counts[off]["open_with_ask_below_100"] += int(
                open_now and q["ask"] is not None and 0 < q["ask"] < 100
            )
            counts[off]["open_with_capped_ask"] += int(open_now and q["ask_within_cap"])
            counts[off]["open_with_active_two_sided_capped_ask"] += int(
                open_now and q["active"] and q["ask_within_cap"]
            )
            rows.append(
                {
                    "event": e,
                    "ticker": row["ticker"],
                    "relative_minute": off,
                    "calendar_minute_end_ts": ts,
                    "seconds_after_play": ts - row["wall_ts"],
                    "open": open_now,
                    **q,
                }
            )
    save(OUT / "liquidity_panel.json.gz", rows)
    save(
        OUT / "liquidity_summary.json", {str(off): dict(counts[off]) for off in OFFSETS}
    )
    print({k: dict(v) for k, v in counts.items()})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    args = ap.parse_args()
    if args.fetch:
        fetch()
    summarize()
