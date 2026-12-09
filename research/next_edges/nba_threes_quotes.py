"""Acquire only the two quote minutes for structurally linked pairs and any retained trade windows."""

import argparse
from concurrent.futures import ThreadPoolExecutor

from research.edge_search_120.a_catalog import ROOT, Reader
from research.edge_search_120.a_source import compact_bar, load, save, stamp
from research.next_edges.nba_threes_history import OUT, SERIES, build, rank

CACHE = ROOT / "data/raw/nba-threes-history-quotes"


def acquire_fees(api):
    fees = {}
    for s in SERIES:
        meta = api.get("/series/" + s)["series"]
        fees[s] = {k: meta[k] for k in ("fee_type", "fee_multiplier")}
        fees[s]["changes"] = api.get(
            "/series/fee_changes", series_ticker=s, show_historical="true"
        )["series_fee_change_arr"]
    fees["overrides"] = [
        x
        for x in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if x["event_ticker"].split("-")[0] in SERIES
    ]
    save(OUT / "fees.json", fees)


def get_bars(api, game, markets, cutoff):
    tickers = sorted({p[k] for p in game["pairs"] for k in ("points", "threes")})
    first = game["decision"]
    last = game["arrival"]
    if not tickers:
        return game["game"], {}
    prepared = {t: {} for t in tickers}
    recent = []

    def record(t, body):
        for b in body:
            at = b["end_period_ts"]
            if at in (first, last):
                row = compact_bar(b)
                if at in prepared[t] and row != prepared[t][at]:
                    raise ValueError("conflicting duplicate candle")
                prepared[t][at] = row

    for t in tickers:
        settlement = markets[t].get("settlement_ts")
        if not settlement:
            raise ValueError("Missing historical market settlement timestamp " + t)
        if stamp(settlement) < cutoff:
            hist = api.get(
                f"/historical/markets/{t}/candlesticks",
                start_ts=first - 60,
                end_ts=last,
                period_interval=1,
            )
            record(t, hist["candlesticks"])
        else:
            recent.append(t)
    for i in range(0, len(recent), 60):
        group = recent[i : i + 60]
        seen = set()
        for m in api.pages(
            "/markets/candlesticks",
            "markets",
            market_tickers=",".join(group),
            start_ts=first - 60,
            end_ts=last,
            period_interval=1,
        ):
            t = m["market_ticker"]
            if t not in group or t in seen:
                raise ValueError("unexpected ticker in candle batch")
            seen.add(t)
            record(t, m["candlesticks"])
    return game["game"], {t: sorted(by.values()) for t, by in prepared.items()}


def get_prints(api, t, at, cutoff):
    keep = {}
    for path, start, end in (
        ("/historical/trades", at, min(at + 15, cutoff)),
        ("/markets/trades", max(at, cutoff), at + 15),
    ):
        if end <= start:
            continue
        for r in api.pages(
            path,
            "trades",
            ticker=t,
            min_ts=int(start) - 1,
            max_ts=int(end) + 1,
            limit=1000,
        ):
            if r["ticker"] != t:
                raise ValueError("unexpected ticker in trade history")
            when = stamp(r["created_time"])
            if not at < when < at + 15:
                continue
            rid = r["trade_id"]
            obs = {
                k: r.get(k)
                for k in (
                    "trade_id",
                    "ticker",
                    "created_time",
                    "count_fp",
                    "yes_price_dollars",
                    "taker_outcome_side",
                    "taker_side",
                    "is_block_trade",
                )
            }
            if rid in keep and obs != keep[rid]:
                raise ValueError("trade identifier conflict")
            keep[rid] = obs
    return t, sorted(keep.values(), key=lambda r: (r["created_time"], r["trade_id"]))


def acquire(mode):
    api = Reader(CACHE)
    cut = api.get("/historical/cutoff", refresh=True)
    try:
        if mode == "fees":
            acquire_fees(api)
        else:
            plans, markets = build(primary=(mode == "trades"))
            if mode == "candles":
                with ThreadPoolExecutor(3) as pool:
                    entries = pool.map(
                        lambda g: get_bars(
                            api, g, markets, stamp(cut["market_settled_ts"])
                        ),
                        plans.values(),
                    )
                    bars = {}
                    for game, rows in entries:
                        bars[game] = rows
                        if len(bars) % 20 == 0:
                            print("Candle coverage", len(bars), flush=True)
                save(OUT / "bars.json.gz", bars)
            else:
                fee = load(OUT / "fees.json")
                bars = load(OUT / "bars.json.gz")
                jobs = {}
                for game, by, options, _ in rank(plans, markets, bars, fee):
                    if not options or options[0][0] < 3:
                        continue
                    _, pair = options[0]
                    p, t = pair["points"], pair["threes"]
                    a, b = by[p]["arrival"], by[t]["arrival"]
                    if (
                        a["active"]
                        and b["active"]
                        and a["all_in"] is not None
                        and b["all_in"] is not None
                        and round(b["all_in"] - a["all_in"], 4) >= 3
                        and all(
                            stamp(markets[ticker]["close_time"]) > game["arrival"]
                            for ticker in (p, t)
                        )
                    ):
                        jobs[p] = jobs[t] = game["arrival"]
                with ThreadPoolExecutor(3) as pool:
                    records = dict(
                        pool.map(
                            lambda j: get_prints(
                                api, j[0], j[1], stamp(cut["trades_created_ts"])
                            ),
                            jobs.items(),
                        )
                    )
                save(OUT / "trades.json.gz", records)
        save(OUT / f"{mode}-requests.json.gz", {"cutoff": cut, "requests": api.log})
    finally:
        api.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["fees", "candles", "trades"])
    acquire(parser.parse_args().action)
