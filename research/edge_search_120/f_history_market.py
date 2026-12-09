"""Fetch frozen historical quotes and tape from public endpoints after opportunity selection."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from research.edge_search_120.a_catalog import Reader, ROOT
from research.edge_search_120.a_source import compact_bar, load, save, stamp
from research.edge_search_120.f_history_source import OUT, ORIGINAL

EXPECTED = "e1890aa36dcc7396843686d0444dd1afb5394ea4e8fe3f093caa283e202c8601"


PRIMARY = "e92b96d3e109f69be995fd827009d34573017c61755bc19b1facca3b20b4a587"


def acquire(primary=False):
    prefix = "primary_" if primary else ""
    source = OUT / (prefix + "opportunities.json.gz")
    actual = hashlib.sha256(source.read_bytes()).hexdigest()
    if actual != (PRIMARY if primary else EXPECTED):
        raise ValueError("first historical opportunity set changed")
    rows = load(source)
    old = load(ORIGINAL / "public-inputs.json.gz")
    api = Reader(ROOT / "data/raw/edge-search-120-f-history/kalshi")
    cut = api.get("/historical/cutoff", refresh=True)
    tc = stamp(cut["trades_created_ts"])
    mc = stamp(cut["market_settled_ts"])
    series = "KXNBAPTS"
    info = api.get("/series/" + series)["series"]
    fees = {series: {k: info[k] for k in ("fee_type", "fee_multiplier")}}
    fees[series]["changes"] = api.get(
        "/series/fee_changes", series_ticker=series, show_historical="true"
    )["series_fee_change_arr"]
    events = {r["event"] for r in rows}
    fees["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"] in events
    ]

    def one(r):
        e = r["event"]
        t = r["ticker"]
        signal = r["decision"]
        arr = r["arrival"]
        end = r["evidence_end"]
        s = next(m for m in old["nba"][e]["markets"] if m["ticker"] == t)
        exists_before = s.get("settlement_ts") and stamp(s["settlement_ts"]) < mc
        route = (
            f"/historical/markets/{t}/candlesticks"
            if exists_before
            else f"/series/{series}/markets/{t}/candlesticks"
        )
        bars = api.get(route, start_ts=signal - 60, end_ts=arr, period_interval=1)[
            "candlesticks"
        ]
        by_id = {}
        for path, l, h in (
            ("/historical/trades", arr, min(end, tc)),
            ("/markets/trades", max(arr, tc), end),
        ):
            if h <= l:
                continue
            for tr in api.pages(
                path,
                "trades",
                ticker=t,
                min_ts=int(l) - 1,
                max_ts=int(h) + 1,
                limit=1000,
            ):
                if tr["ticker"] != t:
                    raise ValueError("unrelated trade")
                if not arr < stamp(tr["created_time"]) < end:
                    continue
                fields = (
                    "trade_id",
                    "created_time",
                    "is_block_trade",
                    "yes_price_dollars",
                    "no_price_dollars",
                    "taker_outcome_side",
                    "taker_side",
                    "count_fp",
                )
                obs = {key: tr.get(key) for key in fields}
                if tr["trade_id"] in by_id and obs != by_id[tr["trade_id"]]:
                    raise ValueError("trade-ID mismatch")
                by_id[tr["trade_id"]] = obs
        return e, {
            "ticker": t,
            "bars": [
                compact_bar(b) for b in bars if b["end_period_ts"] in (signal, arr)
            ],
            "candles_complete": True,
            "tape_complete": True,
            "tape": sorted(
                by_id.values(), key=lambda o: (o["created_time"], o["trade_id"])
            ),
            "market": {
                k: s.get(k)
                for k in (
                    "ticker",
                    "event_ticker",
                    "settlement_ts",
                    "settlement_value_dollars",
                    "close_time",
                    "open_time",
                    "rules_primary",
                    "rules_secondary",
                    "fee_waiver_expiration_time",
                )
            },
            "route": route,
        }

    data = {}
    with ThreadPoolExecutor(4) as pool:
        for i, (e, v) in enumerate(
            pool.map(one, [r for r in rows if r["status"] == "cross"])
        ):
            data[e] = v
            if i % 25 == 0:
                print("fixed market windows", i + 1, flush=True)
    save(
        OUT / (prefix + "market_inputs.json.gz"),
        {"cutoff": cut, "fees": fees, "data": data, "selection_sha256": actual},
    )
    save(OUT / (prefix + "market_requests.json.gz"), api.log)
    api.close()
    print(
        "public GET identities", len(api.log), "market windows", len(data), flush=True
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--primary", action="store_true")
    acquire(parser.parse_args().primary)
