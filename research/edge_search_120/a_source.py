"""Public listings, matched minute bars and exhaustive one-minute trade windows."""

from __future__ import annotations

import argparse
import gzip
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timezone

from research.edge_search_120.a_catalog import RESULT, Reader

ASOF = datetime.fromisoformat("2026-12-08T00:47:00+00:00").timestamp()
START = date(2026, 8, 1)
END = date(2026, 12, 6)
SPLIT = date(2026, 11, 19)
SERIES = {
    "a_epl": ("KXEPLTOTAL", "KXEPLSCORE"),
    "a_laliga": ("KXLALIGA1HTOTAL", "KXLALIGA1HSCORE"),
}


def stamp(str_time):
    return datetime.fromisoformat(str_time.replace("Z", "+00:00")).timestamp()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    path.write_bytes(gzip.compress(body, mtime=0) if path.suffix == ".gz" else body)


def load(path):
    body = path.read_bytes()
    return json.loads(gzip.decompress(body) if path.suffix == ".gz" else body)


def fixture_date(game):
    return datetime.strptime(game[:7], "%y%b%d").date()


def snapshot_manifest(api, group):
    save(RESULT / "a_inventory" / (group + "_requests.json.gz"), api.log)


def inventory(api):
    cutoff = api.get("/historical/cutoff", refresh=True)
    all_series = [s for pair in SERIES.values() for s in pair]
    events, markets, fees = {}, {}, {}
    for series in all_series:
        index = {}
        for event in api.pages("/events", "events", series_ticker=series, limit=200):
            game = event["event_ticker"].partition("-")[2]
            if not re.fullmatch(r"\d{2}[A-Z]{3}\d{2}[A-Z0-9]+", game):
                continue
            day = fixture_date(game)
            if START <= day <= date(2026, 12, 7):
                index[game] = {
                    key: event.get(key)
                    for key in (
                        "event_ticker",
                        "title",
                        "sub_title",
                        "fee_type_override",
                        "fee_multiplier_override",
                    )
                }
        events[series] = index
        by_game = {}
        for path in ("/markets", "/historical/markets"):
            for market in api.pages(path, "markets", series_ticker=series, limit=1000):
                game = market["event_ticker"].partition("-")[2]
                if game not in index:
                    continue
                archive = bool(
                    market.get("settlement_ts")
                    and stamp(market["settlement_ts"])
                    < stamp(cutoff["market_settled_ts"])
                )
                if (path == "/historical/markets") != archive:
                    continue
                label = market["yes_sub_title"].lower()
                desired = (
                    ("draw" in label and "0-0" in label)
                    if "SCORE" in series
                    else (
                        label in ("over 0.5 goals scored", "over 0.5 1h goals scored")
                    )
                )
                if not desired:
                    continue
                ticker = market["ticker"]
                if game in by_game and by_game[game]["ticker"] != ticker:
                    raise ValueError(f"multiple matches {ticker}")
                fields = (
                    "ticker",
                    "event_ticker",
                    "open_time",
                    "close_time",
                    "settlement_value_dollars",
                    "settlement_ts",
                    "yes_sub_title",
                    "rules_primary",
                    "rules_secondary",
                    "strike_type",
                    "floor_strike",
                    "fee_waiver_expiration_time",
                    "market_type",
                )
                by_game[game] = {key: market.get(key) for key in fields}
        markets[series] = by_game
        meta = api.get("/series/" + series)["series"]
        fees[series] = {
            k: meta.get(k) for k in ("fee_type", "fee_multiplier", "contract_terms_url")
        }
        fees[series]["changes"] = api.get(
            "/series/fee_changes", series_ticker=series, show_historical="true"
        )["series_fee_change_arr"]
        print(series, "events", len(index), "target listings", len(by_game), flush=True)
    tickers = {e["event_ticker"] for values in events.values() for e in values.values()}
    fees["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"] in tickers
    ]
    for group, (default, alt) in SERIES.items():
        fixtures = {}
        for game in sorted(set(events[default]) | set(events[alt])):
            fixtures[game] = {
                "day": fixture_date(game).isoformat(),
                "default_event": events[default].get(game),
                "alt_event": events[alt].get(game),
                "default": markets[default].get(game),
                "alt": markets[alt].get(game),
            }
        save(RESULT / group / "listings.json.gz", fixtures)
    save(
        RESULT / "a_inventory" / "cutoff_fees.json",
        {"cutoff": cutoff, "fees": fees, "asof": ASOF},
    )
    snapshot_manifest(api, "listings")


def bar_money(block, field):
    if block is None:
        return None
    dollars = block.get(field + "_dollars")
    if dollars is not None:
        return round(float(dollars) * 100, 6)
    value = block.get(field)
    if value is None:
        return None
    # The archive serializes bare OHLC strings as dollar prices; the legacy integer schema used cents.
    return round(float(value) * 100, 6) if isinstance(value, str) else float(value)


def compact_bar(b):
    bid, ask = b.get("yes_bid"), b.get("yes_ask")
    return [
        b["end_period_ts"],
        *[bar_money(m, k) for m in (bid, ask) for k in ("close", "low", "high")],
        float(b.get("volume_fp", b.get("volume", 0)) or 0),
    ]


def candles(api):
    pinned = load(RESULT / "a_inventory" / "cutoff_fees.json")["cutoff"]
    # Refresh routing for a restored acquisition. Keep the exact routing cutoff in its own manifest.
    cutoff = api.get("/historical/cutoff", refresh=True)
    save(RESULT / "a_inventory" / "candles_cutoff.json", cutoff)
    boundaries = defaultdict(list)
    groups = {}
    for group in SERIES:
        events = load(RESULT / group / "listings.json.gz")
        for event in events.values():
            day = date.fromisoformat(event["day"])
            if day > END:
                continue
            start = (
                int(datetime.combine(day, time(10), tzinfo=timezone.utc).timestamp())
                - 60
            )
            end = start + 60 * 602
            for entry in ("default", "alt"):
                m = event[entry]
                if not m:
                    continue
                ticker = m["ticker"]
                archived = bool(
                    m.get("settlement_ts")
                    and stamp(m["settlement_ts"]) < stamp(cutoff["market_settled_ts"])
                )
                boundaries[(start, end, archived)].append(ticker)
                groups[ticker] = group
    jobs = []
    for (start, end, archived), tickers in boundaries.items():
        stride = 1 if archived else 14
        for i in range(0, len(tickers), stride):
            jobs.append((start, end, archived, sorted(tickers)[i : i + stride]))

    def get_bars(job):
        start, end, archived, tickers = job
        params = dict(start_ts=start, end_ts=end, period_interval=1)
        if archived:
            t = tickers[0]
            rows = {
                t: api.get(f"/historical/markets/{t}/candlesticks", **params)[
                    "candlesticks"
                ]
            }
        else:
            answer = api.get(
                "/markets/candlesticks", market_tickers=",".join(tickers), **params
            )["markets"]
            rows = {item["market_ticker"]: item["candlesticks"] for item in answer}
            assert set(rows) <= set(tickers)
        return {t: [compact_bar(b) for b in rows.get(t, [])] for t in tickers}

    by_group = defaultdict(dict)
    with ThreadPoolExecutor(4) as pool:
        for i, found in enumerate(pool.map(get_bars, jobs)):
            for ticker, bars in found.items():
                by_group[groups[ticker]][ticker] = bars
            if i % 40 == 0:
                print("candles", i + 1, "/", len(jobs), flush=True)
    for group, values in by_group.items():
        save(RESULT / group / "minutes.json.gz", values)
    snapshot_manifest(api, "candles")
    print(
        "routing: initial",
        pinned["market_settled_ts"],
        "current",
        cutoff["market_settled_ts"],
        flush=True,
    )


def trades(api):
    from research.edge_search_120.a_replay import build_intents

    cutoff = api.get("/historical/cutoff", refresh=True)
    save(RESULT / "a_inventory" / "trades_cutoff.json", cutoff)
    tc = stamp(cutoff["trades_created_ts"])
    jobs = []
    for group in SERIES:
        for row in build_intents(group):
            if not row["eligible"]:
                continue
            for ticker in {row["default_ticker"], row["selected_ticker"]}:
                jobs.append((group, ticker, row["decision"]))

    def get_trades(job):
        group, ticker, decision = job
        start = decision + 2
        end = decision + 60
        by_id = {}
        for path, lo, hi in (
            ("/historical/trades", start, min(end, tc)),
            ("/markets/trades", max(start, tc), end),
        ):
            if lo >= hi:
                continue
            for r in api.pages(
                path,
                "trades",
                ticker=ticker,
                min_ts=int(lo) - 1,
                max_ts=int(hi) + 1,
                limit=1000,
            ):
                ts = stamp(r["created_time"])
                if not start <= ts < end:
                    continue
                assert ticker == r["ticker"]
                x = {
                    k: r.get(k)
                    for k in (
                        "trade_id",
                        "created_time",
                        "taker_outcome_side",
                        "taker_side",
                        "count_fp",
                        "yes_price_dollars",
                        "no_price_dollars",
                        "is_block_trade",
                    )
                }
                if r["trade_id"] in by_id and x != by_id[r["trade_id"]]:
                    raise ValueError("conflicting duplicated print")
                by_id[r["trade_id"]] = x
        return (
            group,
            ticker,
            list(
                sorted(by_id.values(), key=lambda x: (x["created_time"], x["trade_id"]))
            ),
        )

    found = defaultdict(dict)
    with ThreadPoolExecutor(4) as pool:
        for i, (group, ticker, prints) in enumerate(pool.map(get_trades, jobs)):
            found[group][ticker] = prints
            if i % 50 == 0:
                print("trades", i + 1, "/", len(jobs), flush=True)
    for group in SERIES:
        save(RESULT / group / "trade_windows.json.gz", found[group])
    snapshot_manifest(api, "trades")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["inventory", "candles", "trades"])
    args = parser.parse_args()
    reader = Reader()
    try:
        {"inventory": inventory, "candles": candles, "trades": trades}[args.phase](
            reader
        )
    finally:
        reader.close()
