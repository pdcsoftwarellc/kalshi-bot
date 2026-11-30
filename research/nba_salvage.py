"""Test late-game stop-limits on the fixed entries from nba_thresholds.py."""

import json
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from math import floor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import fetch, save, timestamp
from research.daily_fuel_tsa import window_trades
from research.nba_thresholds import (
    NEW_START, OUT, SCORE_LAG, book, cash, kalshi_games, market_candles, paced_client, plays, pnl,
)

LEVELS = (10, 15, 20)
SCOPES = ("since entry", "last two minutes")
SOURCES = ("last trade", "minute bid")


def rules(ask):
    return {**{f"{n}c remaining": n for n in LEVELS},
            **{f"{n}% loss": floor(ask * (100 - n) / 100) for n in LEVELS}}


def possible_low(bar, side):
    """OHLC only screens which raw tape to fetch. Actual trades set the trigger."""
    if bar is None:
        return 0
    field = "low" if side == "yes" else "high"
    price = bar.get("price") or {}
    value = price.get(field + "_dollars", price.get(field))
    if value is None:
        return 0 if float(bar.get("volume_fp") or bar.get("volume") or 0) else 100
    yes = round(100 * float(value), 4)
    return yes if side == "yes" else round(100 - yes, 4)


def replay(client, game, record, cutoff):
    order, end = record["orders"]["6"], record["end"]
    side, levels = order["side"], rules(order["ask"])
    log = plays(client, "nba", record["espn"])
    play_times = [p[0] for p in log]
    late = [p[0] for p in log if p[1] >= 4]
    bars = market_candles(client, game["ticker"], game["archived"], (min(late) // 60 - 2) * 60,
                          (min(max(late), game["settle"]) // 60 + 1) * 60)
    bars = {b["end_period_ts"]: b for b in bars}
    bids, starts = [], []
    for start in range(int(order["fill"]) // 60 * 60, end, 60):
        at = start + 60
        bar = bars.get(at)
        bid = book(bar, side)[0] if bar and at < end else None
        if bid is not None and bid <= max(levels.values()):
            bids.append((at, bid, None))
        if possible_low(bar, side) <= max(levels.values()) or (bid is not None and bid <= max(levels.values())):
            starts.append(start)

    result = dict(event=record["event"], day=record["day"], end=end, order=order, decisions=[])
    if not starts:
        return result
    # Include the adjacent boundary second. window_trades itself enforces a two-second offset.
    begin = max(int(order["fill"]), min(starts) - 1)
    tape = window_trades(client, game["ticker"], begin - 2, end, cutoff)
    trades, buys = [], []
    for t in tape:
        at = timestamp(t["created_time"])
        if at <= order["fill"]:
            continue
        price = round(100 * float(t[side + "_price_dollars"]), 4)
        tick = (at, price, t["trade_id"])
        trades.append(tick)
        if (t.get("taker_outcome_side") or t["taker_side"]) == side:
            buys.append(tick)
    buy_times = [t[0] for t in buys]

    def game_clock(at):
        i = bisect_right(play_times, at - SCORE_LAG) - 1
        return log[i][1:3] if i >= 0 else (0, 0)

    for source, observations in zip(SOURCES, (trades, bids)):
        for scope in SCOPES:
            pending = levels.copy()
            for at, price, evidence in observations:
                if price > max(pending.values()):
                    continue
                period, left = game_clock(at)
                if scope == "last two minutes" and not (period >= 4 and 0 < left <= 120):
                    continue
                for rule, level in list(pending.items()):
                    if price > level:
                        continue
                    del pending[rule]
                    for room in (0, 5):
                        limit = level - room
                        decision = dict(source=source, scope=scope, rule=rule, room=room, limit=limit,
                                        trigger=at, trigger_price=price, trigger_trade=evidence,
                                        period=period, clock=left)
                        first = bisect_left(buy_times, at + 2)
                        for j in range(first, len(buys)):
                            sold, traded, trade_id = buys[j]
                            if traded > limit:
                                decision.update(sold=sold, trade=trade_id, traded=traded)
                                break
                        result["decisions"].append(decision)
                if not pending:
                    break
    return result


def summary(rows):
    totals = defaultdict(Counter)
    for r in rows:
        o = r["order"]
        for d in r["decisions"]:
            key = (d["source"], d["scope"], d["rule"], d["room"])
            t = totals[key]
            t["triggered"] += 1
            t["triggered_losses"] += o["payout"] == 0
            if "sold" not in d:
                continue
            assert o["fill"] < d["trigger"] <= d["sold"] - 2 < r["end"] - 2
            assert d["traded"] > d["limit"]
            delta = cash(d["limit"], False) - o["payout"]
            t["sold"] += 1
            t["sold_losses"] += o["payout"] == 0
            t["sold_winners"] += o["payout"] == 100
            t["delta_cents"] += delta
            t["latest_delta_cents"] += delta if r["day"] >= str(NEW_START) else 0
            t["confirming_price_delta_cents"] += cash(d["traded"], False) - o["payout"]
    return dict(entries=len(rows), losses=sum(r["order"]["payout"] == 0 for r in rows),
                hold_cents=round(sum(pnl(r["order"]) for r in rows), 4),
                arms=[dict(source=k[0], scope=k[1], rule=k[2], room=k[3],
                           **{f: round(n, 4) for f, n in v.items()}) for k, v in sorted(totals.items())])


def main():
    rows = [r for r in json.loads((OUT / "games.json").read_text())
            if (r.get("orders", {}).get("6") or {}).get("fill")]
    with paced_client() as client, ThreadPoolExecutor(3) as pool:
        cutoff = timestamp(fetch(client, "/historical/cutoff", {})["trades_created_ts"])
        games = {g["event"]: g for g in kalshi_games(client, "KXNBAGAME")}
        results = []
        for row in pool.map(lambda r: replay(client, games[r["event"]], r, cutoff), rows):
            results.append(row)
            if len(results) % 100 == 0:
                print(len(results), "of", len(rows), flush=True)
    save(OUT / "salvage-games.json", results)
    save(OUT / "salvage-summary.json", summary(results))


if __name__ == "__main__":
    main()
