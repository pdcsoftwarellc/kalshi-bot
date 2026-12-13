"""Replay the three conditions in the December 9 coverage ledger, one contract per game."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
import json
import math

import numpy as np

from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import ROOT, dt, dump, read, sha
from research.edge_discovery.rules import fee

RESULTS = ROOT / "research/results"
SOURCE = RESULTS / "2026-12-09-unused-fact-coverage.jsonl"
OUT = RESULTS / "2026-12-09-three-signal-backtest"
CACHE = ROOT / "data/raw/three-signal-backtest-20261209"
SOURCE_HASH = "bd9160c7adfa7faab5ebfc02c7a451cc5d7518e5b1da130d4001b804c213b4c0"
SPLIT = "2026-12-01"
ARMS = ("selected", "opposite")
QKEYS = ("yes_bid_dollars", "yes_ask_dollars", "yes_bid_size_fp", "yes_ask_size_fp")


def recorded_quotes(events):
    indices = defaultdict(dict)
    for event in events:
        if not event.get("quote_row") or event["quote_ts"]-event["signal_ts"] > 30:
            continue
        name, index = event["quote_row"].split(":")
        indices[name][int(index)] = event
    result = {}
    for name, refs in indices.items():
        last = max(refs)
        with (ROOT / "data/raw/live-games" / name).open("rb") as f:
            for i, line in enumerate(f, 1):
                if i in refs:
                    row, frozen = json.loads(line), refs[i]
                    assert row["event"] == frozen["event"] and row["quote_ts"] == frozen["quote_ts"]
                    assert frozen["signal_ts"] < row["quote_ts"] <= row["ts"]
                    result[row["event"]] = [listing for listing in (row, row.get("other")) if listing]
                if i == last:
                    break
    assert len(result) == sum(map(len, indices.values()))
    return result


def tape(api, ticker, start, end, ask):
    cutoff = dt(api.cut["trades_created_ts"])
    trades = {}
    for route, lo, hi in (("/historical/trades", start, min(cutoff, end)),
                          ("/markets/trades", max(cutoff, start), end)):
        if lo >= hi:
            continue
        for t in api.pages(route, "trades", ticker=ticker, min_ts=math.floor(lo)-1,
                           max_ts=math.ceil(hi)+1, limit=1000):
            assert t["ticker"] == ticker
            when = dt(t["created_time"])
            side = t.get("taker_outcome_side") or t.get("taker_side")
            if (start < when <= end and not t["is_block_trade"] and side == "yes"
                    and Decimal(t["yes_price_dollars"]) <= ask):
                trades[t["trade_id"]] = (when, t["count_fp"], t["yes_price_dollars"])
    volume = sum((Decimal(x[1]) for x in trades.values()), Decimal(0))
    return {"quantity": str(volume), "prints": len(trades), "supported": volume >= 1,
            "first_trade_id": min(trades, key=trades.get) if trades else None}


def grade_arm(api, row, market, book, fees, asof):
    q = {key: book.get(key) for key in QKEYS}
    arm = {"ticker": market["ticker"], "quote": q}
    try:
        bid, ask, bid_size, ask_size = [Decimal(q[k] or "0") for k in QKEYS]
        usable = all(v.is_finite() for v in (bid, ask, bid_size, ask_size)) and 0 < bid < ask < 1 and bid_size > 0 and ask_size >= 1
    except InvalidOperation:
        usable = False
    if not usable:
        return {**arm, "status": "invalid book"}
    at = row["quote_ts"]
    opened, closed = dt(market["open_time"]), dt(market["close_time"])
    if not opened <= at < closed:
        return {**arm, "status": "outside trading hours"}
    waiver = market.get("fee_waiver_expiration_time")
    fee_cents = 0 if waiver and at < dt(waiver) else fee(fees, row["event"], at, 100*ask, False)
    assert fee_cents is not None, f"Missing fee at {at} for {market['ticker']}"
    cost = int(ask * 10000) + int(Decimal(str(fee_cents)) * 100)
    assert Decimal(cost) == (ask + Decimal(str(fee_cents))/100) * 10000
    proof = tape(api, market["ticker"], at, min(at+15, asof, math.nextafter(closed, -math.inf)), ask)
    arm.update(cost=cost, fee=cost-int(ask*10000), tape=proof)
    settled = market.get("settlement_ts")
    if not settled or dt(settled) > asof or market.get("status") not in ("settled", "finalized"):
        return {**arm, "status": "pending"}
    assert dt(settled) > at
    value = Decimal(market["settlement_value_dollars"]) * 10000
    assert value == int(value) and 0 <= value <= 10000
    return {**arm, "status": "settled", "payout": int(value), "net": int(value)-cost,
            "settled_at": settled}


def grade_event(api, raw, recordings, fees, asof):
    event = raw["event"]
    row = {k: raw.get(k) for k in ("event", "kind", "series", "date", "signal_row", "signal_ts", "quote_row", "quote_ts", "disposition")}
    row["selected_ticker"] = raw["ticker"]
    if event not in recordings:
        assert raw["disposition"] != "usable"
        return {**row, **{arm: {"status": "no timely quote"} for arm in ARMS}}
    data = api.get("/events/"+event, with_nested_markets="true")["event"]
    assert data["event_ticker"] == event
    markets = {m["ticker"]: m for m in data["markets"]}
    assert len(markets) == 2 and set(markets) == set(raw.get("listed_at_signal", raw.get("listed", {})))
    for key in ("fee_type_override", "fee_multiplier_override"):
        # Non-null current overrides must be tied to the dated event history.
        if data.get(key) is not None:
            assert any(x["event_ticker"] == event and x.get(key) == data[key] for x in fees["overrides"])
    listed = {listing["ticker"]: listing["quote"] for listing in recordings[event]}
    for ticker, market in markets.items():
        assert market["event_ticker"] == event
        arm = "selected" if ticker == raw["ticker"] else "opposite"
        if ticker not in listed:
            row[arm] = {"ticker": ticker, "status": "missing quote"}
            continue
        if arm == "selected":
            assert all(listed[ticker].get(k) == (raw["selected_quote"] or {}).get(k) for k in QKEYS)
        row[arm] = grade_arm(api, raw, market, listed[ticker], fees, asof)
    assert (row["selected"]["status"] in ("settled", "pending")) == (raw["disposition"] == "usable")
    if all(row[k]["status"] == "settled" for k in ARMS):
        assert sum(row[k]["payout"] for k in ARMS) == 10000
    return row


def collect(source=SOURCE, source_hash=SOURCE_HASH, output=OUT, cache=CACHE):
    assert sha(source) == source_hash
    records = [json.loads(line) for line in source.read_text().splitlines()]
    asof = dt(records[0]["cutoff_exclusive_utc"])
    events = [dict(r, kind=r.get("fact", r["kind"])) for r in records if r["record"] == "event"]
    groups = defaultdict(list)
    for r in events:
        groups[r["kind"]].append(r)
    assert len(events) == len({(r["kind"], r["event"]) for r in events})
    assert Counter(r["kind"] for r in events) == {
        s.get("fact") or s["kind"]: s.get("distinct_events", s.get("distinct_matches"))
        for s in records if s["record"] == "summary"}
    api = Public(cache)
    try:
        fees = {}
        for series in sorted({r["series"] for r in events}):
            desc = api.get("/series/"+series)["series"]
            changes = list(api.pages("/series/fee_changes", "series_fee_change_arr",
                                     series_ticker=series, show_historical="true"))
            fees[series] = {k: desc[k] for k in ("fee_type", "fee_multiplier")}
            fees[series]["changes"] = changes
        ids = {r["event"] for r in events}
        fees["overrides"] = [x for x in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
                             if x["event_ticker"] in ids]
        rows = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            for group in groups.values():
                # The same match can have different signal times and books in separate studies.
                recordings = recorded_quotes(group)
                rows.extend(pool.map(lambda r: grade_event(api, r, recordings, fees, asof), group))
        dump(output/"events.json", {"source_sha256": source_hash, "cutoff_utc": records[0]["cutoff_exclusive_utc"],
                                 "cash_unit": "$0.0001", "fees": fees, "rows": rows})
        dump(output/"public-requests.json", api.requests)
    finally:
        api.client.close()


def filled(arm, tape_only):
    return arm["status"] == "settled" and (not tape_only or arm["tape"]["supported"])


def cash_stats(arms, opportunities):
    count = len(arms)
    cost = sum(a["cost"] for a in arms)
    net = sum(a["net"] for a in arms)
    wins = sum(a["payout"] == 10000 for a in arms)
    stress = count * 100  # one cent per contract in $0.0001 units
    return {"entries": count, "opportunities": opportunities, "wins": wins,
            "fractional_settlements": sum(0 < a["payout"] < 10000 for a in arms),
            "cost_usd": cost/10000, "net_usd": net/10000,
            "roi_pct": 100*net/cost if cost else None,
            "net_cents_per_opportunity": net/100/opportunities if opportunities else None,
            "net_usd_extra_cent": (net-stress)/10000,
            "roi_pct_extra_cent": 100*(net-stress)/(cost+stress) if cost else None,
            "net_usd_without_best_entry": (net-max(a["net"] for a in arms))/10000 if count else None}


def date_ranges(daily):
    values = np.array(list(daily.values()), dtype=float)
    rng = np.random.default_rng(1209)
    totals = values[rng.integers(len(values), size=(50000, len(values)))].sum(axis=1)
    rates = totals[:, 1:] / totals[:, [0]] / 100  # cents per eligible game
    q = np.quantile(rates, [.025, .975, .05/12, 1-.05/12], axis=0).T
    return {k: {"95pct": v[:2].tolist(), "99.17pct": v[2:].tolist()}
            for k, v in zip(("selected", "opposite", "selected_minus_opposite"), q)}


def compare(rows, tape_only):
    arms = {}
    for arm in ARMS:
        entered = [r for r in rows if filled(r[arm], tape_only)]
        arms[arm] = cash_stats([r[arm] for r in entered], len(rows))
        arms[arm]["entry_dates"] = len({r["date"] for r in entered})
        arms[arm]["periods"] = {}
        for period, before in (("november", True), ("december", False)):
            group = [r for r in rows if (r["date"] < SPLIT) == before]
            arms[arm]["periods"][period] = cash_stats(
                [r[arm] for r in group if filled(r[arm], tape_only)], len(group))
    both = [r for r in rows if all(filled(r[arm], tape_only) for arm in ARMS)]
    arms["both_sides_entered"] = {arm: cash_stats([r[arm] for r in both], len(both)) for arm in ARMS}
    days = defaultdict(lambda: np.zeros(4))
    for row in rows:
        high, low = [row[arm]["net"] if filled(row[arm], tape_only) else 0 for arm in ARMS]
        days[row["date"]] += [1, high, low, high-low]
    arms["cents_per_eligible_game_intervals"] = date_ranges(days)
    for i, arm in enumerate(ARMS, start=1):
        arms[arm]["net_usd_without_best_date"] = (sum(d[i] for d in days.values()) -
                                                   max(d[i] for d in days.values()))/10000
    return arms


def report_metrics(source=SOURCE, source_hash=SOURCE_HASH, output=OUT):
    data = read(output/"events.json")
    assert sha(source) == data["source_sha256"] == source_hash
    by_kind = defaultdict(list)
    for r in data["rows"]:
        by_kind[r["kind"]].append(r)
    result = {}
    for kind, rows in by_kind.items():
        status = {arm: dict(Counter(r[arm]["status"] for r in rows)) for arm in ARMS}
        # Only settled periods can be measured as cash. Avoid treating an open bet as a miss.
        closed = [r for r in rows if all(r[arm]["status"] != "pending" for arm in ARMS)]
        result[kind] = {"eligible": len(rows), "dates": len({r["date"] for r in rows}),
                        "pending_game_count": len(rows)-len(closed), "status": status,
                        "quote": compare(closed, False), "tape": compare(closed, True)}
    dump(output/"metrics.json", result)
    for kind, bundle in result.items():
        print(kind, bundle["status"])
        for mode in ("quote", "tape"):
            for arm in ARMS:
                s = bundle[mode][arm]
                p = s["periods"]
                print(mode, arm, s["wins"], "/", s["entries"], "net", s["net_usd"],
                      "cost", s["cost_usd"], "ROI", round(s["roi_pct"], 2),
                      "Nov/Dec", p["november"]["net_usd"], p["december"]["net_usd"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="Rebuild exchange and raw-recording joins.")
    if parser.parse_args().collect:
        collect()
    report_metrics()
