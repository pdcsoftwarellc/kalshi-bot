"""Replay one-lot intraday orders on daily national gasoline and diesel markets."""

import json
import sys
from collections import Counter, defaultdict
from datetime import date
from math import exp, log
from pathlib import Path
from statistics import mean

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.api_cost import fetch, save, timestamp
from research.daily_fuel_tsa import DAY, at_eastern, boards, window_trades
from research.november_rule_trials import bars, on_side, rounded_fee
from research.public_signal_replay import cents, market_candles

ARCHIVE_START = date(2026, 8, 1)
START = date(2026, 9, 24)
SPLIT = date(2026, 11, 1)
END = date(2026, 11, 21)
SERIES = ("KXAAAGASD", "KXDIESELD")
RULES = ("favorite", "30-minute move", "neighbor discount")
OUT = ROOT / "data/processed/fuel-offer-discovery"


def latest(tape, at, age_minutes):
    # A newer invalid or one-sided quote supersedes an older tight quote.
    for ago in range(age_minutes + 1):
        ts = at - ago * 60
        if ts in tape:
            bid, ask = cents(tape[ts], "yes_bid"), cents(tape[ts], "yes_ask")
            return (ts, (bid, ask)) if bid is not None and ask is not None and 0 < bid <= ask < 100 else None
    return None


def neighbor_estimate(neighbors, strikes, index, yes):
    if not 0 < index < len(neighbors) - 1:
        return None
    left, right = neighbors[index - 1], neighbors[index + 1]
    if not left or not right:
        return None
    if any(book[1] - book[0] > 10 for _, book in (left, right)) or mean(left[1]) < mean(right[1]):
        return None
    # Interpolate log odds between conservative same-side neighbor bids.
    p, q = (on_side(entry[1], yes)[0] / 100 for entry in (left, right))
    weight = (strikes[index] - strikes[index - 1]) / (strikes[index + 1] - strikes[index - 1])
    odds = (1 - weight) * log(p / (1 - p)) + weight * log(q / (1 - q))
    return 100 / (1 + exp(-odds))


def select(markets, tapes, start, *, scans=9):
    selected = {}
    seen = Counter()
    for step in range(scans):
        at = start + step * 900
        listed = [m for m in markets if timestamp(m["open_time"]) < at and at + 300 <= timestamp(m["close_time"])]
        strikes = [m["floor_strike"] for m in listed]
        neighbors = [latest(tapes[m["ticker"]], at, 5) for m in listed]
        candidates = defaultdict(list)
        for i, m in enumerate(listed):
            ticker = m["ticker"]
            now = neighbors[i]
            if not now or now[0] < at - 120:
                continue
            quote_at, book = now
            bid, ask = book
            if ask - bid > 6:
                continue
            earlier = latest(tapes[ticker], at - 1800, 2)
            mid = mean(book)
            for yes in (True, False):
                direction = "yes" if yes else "no"
                _, offer = on_side(book, yes)
                if not 20 <= offer <= 80:
                    continue
                seen["offer_observations"] += 1
                record = dict(ticker=ticker, side=direction, at=at, quote_at=quote_at,
                              yes_bid=bid, yes_ask=ask, ask=offer)
                favorite = yes == (mid >= 50)
                if favorite:
                    candidates["favorite"].append((abs(mid - 50), record))
                if earlier:
                    change = (mid - mean(earlier[1])) * (1 if yes else -1)
                    if change >= 5:
                        candidates["30-minute move"].append((-change, dict(record, move=change,
                                                                         earlier_at=earlier[0], earlier_book=earlier[1])))
                estimate = neighbor_estimate(neighbors, strikes, i, yes)
                if estimate is not None:
                    edge = estimate - offer - rounded_fee(offer)
                    if edge >= 3:
                        candidates["neighbor discount"].append(
                            (-edge, dict(record, estimate=estimate, edge=edge, neighbors=[
                                (listed[j]["ticker"], *neighbors[j]) for j in (i - 1, i + 1)])))
        for rule, orders in candidates.items():
            if rule not in selected:
                _, selected[rule] = min(orders, key=lambda x: (x[0], x[1]["ticker"], x[1]["side"]))
    return selected, seen


def execute(order, tape, market):
    side, at, ask = order["side"], order["at"], order["ask"]
    trade = next((t for t in tape if (t.get("taker_outcome_side") or t.get("taker_side")) == side
                  and 100 * float(t[side + "_price_dollars"]) <= ask + 1e-8), None)
    opposite = "no" if side == "yes" else "yes"
    through = next((t for t in tape if (t.get("taker_outcome_side") or t.get("taker_side")) == opposite
                    and 100 * float(t[side + "_price_dollars"]) < ask - 1e-8), None)
    payout = 100 * float(market["settlement_value_dollars"])
    if side == "no":
        payout = 100 - payout
    fee = rounded_fee(ask)
    net = round(payout - ask - fee, 4)
    return dict(order, id=trade["trade_id"] if trade else None,
                through_id=through["trade_id"] if through else None, through_pnl=net if through else 0,
                delay=timestamp(trade["created_time"]) - at if trade else None, fee=fee,
                won=market["result"] == side, pnl=net if trade else 0)


def replay_board(client, board, day, cutoff):
    by_ticker = {m["ticker"]: m for m, _ in board.markets}
    keys = sorted(by_ticker)
    start = at_eastern(day - DAY, 13, 0)
    tapes = {}
    recent = sorted(m["ticker"] for m, archived in board.markets if not archived)
    for i in range(0, len(recent), 45):
        batch = recent[i:i + 45]
        received = bars(client, batch, start - 36 * 60, start + 7200, 1)
        if set(received) != set(batch):
            raise ValueError(f"Incomplete candle batch on {day}")
        tapes.update(received)
    for m, archived in board.markets:
        if archived:
            raw = market_candles(client, m["ticker"], True, start - 36 * 60, start + 7200)
            tapes[m["ticker"]] = {b["end_period_ts"]: b for b in raw}
    markets = sorted(by_ticker.values(), key=lambda m: m["floor_strike"])
    picks, seen = select(markets, tapes, start)
    tape_cache = {}
    orders = {}
    for rule, order in picks.items():
        ticker, at = order["ticker"], order["at"]
        if (ticker, at) not in tape_cache:
            tape_cache[ticker, at] = window_trades(client, ticker, at, at + 300, cutoff)
        prints = tape_cache[ticker, at]
        m = by_ticker[ticker]
        scored = execute(order, prints, m)
        # Apply the same spread, price and execution gates to a same-time favorite control.
        yes = (order["yes_bid"] + order["yes_ask"]) / 2 >= 50
        _, ask = on_side((order["yes_bid"], order["yes_ask"]), yes)
        matched = None
        if 20 <= ask <= 80:
            matched = execute(dict(order, side="yes" if yes else "no", ask=ask), prints, m)
        orders[rule] = dict(scored, matched_favorite_pnl=matched["pnl"] if matched else 0,
                            matched_favorite_fill=bool(matched and matched["id"]))
    return dict(contracts=len(keys), offers=seen["offer_observations"], orders=orders)


def summarize(rows):
    results = []
    for series in SERIES:
        for period, first, last in (("development", START, SPLIT), ("November", SPLIT, END + DAY),
                                    ("earlier check", ARCHIVE_START, START)):
            group = [r for r in rows if r["series"] == series and first.isoformat() <= r["day"] < last.isoformat()]
            if not group:
                continue
            for rule in RULES:
                orders = [r["orders"][rule] for r in group if rule in r["orders"]]
                filled = [o for o in orders if o["id"]]
                daily = [r["orders"].get(rule, {}).get("pnl", 0) for r in group]
                # Moving blocks retain short runs of the same underlying market conditions.
                n = len(daily)
                x = np.asarray(daily)
                length = min(5, n)
                rng = np.random.default_rng(1121)
                starts = rng.integers(n, size=(5000, (n + length - 1) // length))
                idx = ((starts[:, :, None] + np.arange(length)) % n).reshape(5000, -1)[:, :n]
                ci = np.quantile(x[idx].mean(axis=1), [0.025, 0.975]).round(2).tolist()
                pnl = round(sum(daily), 4)
                results.append(dict(series=series, period=period, rule=rule, days=n, signals=len(orders),
                                    fills=len(filled), wins=sum(o["won"] for o in filled), pnl=pnl,
                                    stress_2c=round(sum(o["pnl"] - 2 - rounded_fee(o["ask"] + 2)
                                                        + o["fee"] for o in filled), 4),
                                    within_60s=round(sum(o["pnl"] for o in filled if o["delay"] <= 60), 4),
                                    fills_60s=sum(o["delay"] <= 60 for o in filled),
                                    through_fills=sum(bool(o["through_id"]) for o in orders),
                                    through_pnl=round(sum(o["through_pnl"] for o in orders), 4),
                                    matched_favorite=round(sum(o["matched_favorite_pnl"] for o in orders), 4),
                                    ci_per_day=ci))
    return results


def main():
    rows = []
    with httpx.Client(timeout=40) as client:
        cutoff = timestamp(fetch(client, "/historical/cutoff", {})["trades_created_ts"])
        for series in SERIES:
            for day, board in sorted(boards(client, series).items()):
                first = ARCHIVE_START if series == SERIES[0] else START
                if first <= day <= END:
                    rows.append(dict(day=str(day), series=series, **replay_board(client, board, day, cutoff)))
    summary = summarize(rows)
    save(OUT / "decisions.json", rows)
    save(OUT / "summary.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
