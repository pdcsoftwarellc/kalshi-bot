"""Anonymous GET-only backfill for the fixed 24 college order lifetimes."""

from __future__ import annotations
import hashlib
from concurrent.futures import ThreadPoolExecutor
from research.edge_search_120.a_catalog import Reader
from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.wcbb_execution_inventory import OUT, CACHE

EXPECTED = "c69e9423310f123334d6177b8d8f97601911485dc54c2c3d6bc5d400088b7ca2"


def collect():
    src = OUT / "orders.json.gz"
    if hashlib.sha256(src.read_bytes()).hexdigest() != EXPECTED:
        raise ValueError("accepted-order extract changed")
    rows = [r for r in load(src) if r["acknowledged"]]
    a = Reader(CACHE)
    cut = a.get("/historical/cutoff", refresh=True)
    market_cut = stamp(cut["market_settled_ts"])
    trade_cut = stamp(cut["trades_created_ts"])
    market = {}
    recent = [r["ticker"] for r in rows if r["settled_ts"] >= market_cut]
    older = [r["ticker"] for r in rows if r["settled_ts"] < market_cut]
    if recent:
        for m in a.pages(
            "/markets", "markets", tickers=",".join(sorted(recent)), limit=1000
        ):
            if m["ticker"] not in recent:
                raise ValueError("unrelated market from GET")
            market[m["ticker"]] = m
    for t in older:
        market[t] = a.get("/historical/markets/" + t)["market"]
    for t in recent:
        if t not in market:
            market[t] = a.get("/markets/" + t)["market"]
    ser = "KXNCAAWBGAME"
    s = a.get("/series/" + ser)["series"]
    fees = {ser: {k: s[k] for k in ("fee_type", "fee_multiplier")}}
    fees[ser]["changes"] = a.get(
        "/series/fee_changes", series_ticker=ser, show_historical="true"
    )["series_fee_change_arr"]
    events = {r["event"] for r in rows}
    fees["overrides"] = [
        o
        for o in a.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if o["event_ticker"] in events
    ]
    fields = (
        "ticker",
        "event_ticker",
        "open_time",
        "close_time",
        "settlement_ts",
        "settlement_value_dollars",
        "fee_waiver_expiration_time",
        "rules_primary",
    )

    def one(r):
        t = r["ticker"]
        m = market[t]
        if m["event_ticker"] != r["event"]:
            raise ValueError("wrong matching event")
        if abs(stamp(m["settlement_ts"]) - r["settled_ts"]) >= 2:
            raise ValueError("snapshot/public exchange settlement clock discrepancy")
        if float(m["settlement_value_dollars"]) * 100 != (
            r["payout_cents"] if r["side"] == "yes" else 100 - r["payout_cents"]
        ):
            raise ValueError("settlement mismatch")
        market_end = stamp(m["close_time"])
        end = (
            min(market_end, r["early_cancel_row_time"])
            if r["early_cancel_row_time"]
            else market_end
        )
        l = r["loop"] + 2
        seen = {}
        raw_n = 0
        for route, start, stop in (
            ("/historical/trades", l, min(end, trade_cut)),
            ("/markets/trades", max(l, trade_cut), end),
        ):
            if stop <= start:
                continue
            for trade in a.pages(
                route,
                "trades",
                ticker=t,
                min_ts=int(start) - 1,
                max_ts=int(stop) + 1,
                limit=1000,
            ):
                raw_n += 1
                ts = stamp(trade["created_time"])
                if not l < ts < end:
                    continue
                if trade["ticker"] != t:
                    raise ValueError("misrouted traded symbol")
                trade_id = trade["trade_id"]
                dat = [
                    trade_id,
                    trade["created_time"],
                    trade.get("taker_outcome_side") or trade.get("taker_side"),
                    trade.get("is_block_trade"),
                    trade.get("yes_price_dollars"),
                    trade.get("no_price_dollars"),
                    trade.get("count_fp"),
                ]
                if trade_id in seen and seen[trade_id] != dat:
                    raise ValueError("duplicate inconsistent trade")
                seen[trade_id] = dat
        return t, {
            "market": {k: m.get(k) for k in fields},
            "earliest_mapped_arrival": l,
            "upper_bound_end": end,
            "tape_complete": True,
            "source_trade_row_count": raw_n,
            "tape": sorted(seen.values(), key=lambda tr: (tr[1], tr[0])),
        }

    data = {}
    with ThreadPoolExecutor(3) as pool:
        for i, (t, d) in enumerate(pool.map(one, rows)):
            data[t] = d
            if i % 7 == 0:
                print("market windows", i + 1, "of", len(rows), flush=True)
    save(
        OUT / "public_inputs.json.gz",
        {
            "selection_sha256": EXPECTED,
            "cutoff": cut,
            "fees": fees,
            "data": data,
            "tape_columns": [
                "trade_id",
                "created_time",
                "aggressor_outcome",
                "is_block_trade",
                "yes_price_dollars",
                "no_price_dollars",
                "count_fp",
            ],
        },
    )
    save(OUT / "public_requests.json.gz", a.log)
    a.close()
    print("requests", len(a.log), flush=True)


if __name__ == "__main__":
    collect()
