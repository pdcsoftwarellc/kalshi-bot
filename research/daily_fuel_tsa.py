"""Replay two daily signals from published settlements and public Kalshi trades.

From the repository root run .venv/bin/python research/daily_fuel_tsa.py.
Every amount in the ledger is in cents except the published observations and strikes.
"""

import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import fetch, pages, save, timestamp
from research.november_rule_trials import rounded_fee
from research.public_signal_replay import at_eastern, catalog, cents, market_candles, replay_entry

DAY = timedelta(days=1)
START = date(2026, 8, 5)
HOLDOUT = date(2026, 11, 1)
END = date(2026, 11, 21)
CAP = 60
OUT = ROOT / "data/processed/daily-fuel-tsa"


@dataclass
class Board:
    value: Decimal
    published: float
    markets: list


def boards(client, series):
    result = {}
    for event, markets in catalog(client, series).items():
        if not event.startswith(series + "-26"):
            continue
        day = datetime.strptime(event.split("-")[1], "%y%b%d").date()
        values = {Decimal(m["expiration_value"].replace(",", "")) for m, _ in markets}
        if len(values) != 1:
            raise ValueError(f"Inconsistent underlying settlement for {event}")
        value = values.pop()
        for m, _ in markets:
            strike = Decimal(str(m["floor_strike"]))
            if m["strike_type"] == "greater":
                yes = value > strike
            elif m["strike_type"] == "greater_or_equal":
                yes = value >= strike
            else:
                raise ValueError(f"Unexpected strike type for {m['ticker']}")
            if (m["result"] == "yes") != yes:
                raise ValueError(f"Grade disagrees with published value for {m['ticker']}")
        result[day] = Board(value, min(timestamp(m["settlement_ts"]) for m, _ in markets), markets)
    return result


def available(boards_by_day, at):
    return {d: b.value for d, b in boards_by_day.items() if b.published < at}


def nearest(board, anchor, at):
    listed = [(m, archived) for m, archived in board.markets if timestamp(m["open_time"]) < at < timestamp(m["close_time"])]
    return min(listed, key=lambda pair: (abs(Decimal(str(pair[0]["floor_strike"])) - anchor),
                                         pair[0]["floor_strike"], pair[0]["ticker"]), default=None)


def signals(gas, diesel, tsa, gas_hour=19, gas_start=START):
    for day in sorted(gas):
        if not gas_start <= day <= END:
            continue
        yesterday = day - DAY
        two_days = day - 2 * DAY
        at = at_eastern(yesterday, gas_hour, 0)
        known = available(gas, at)
        if yesterday not in known or two_days not in known:
            continue
        anchor = known[yesterday]
        move = anchor - known[two_days]
        choice = nearest(gas[day], anchor, at)
        if not choice or not move:
            continue
        m, archived = choice
        side = "yes" if move > 0 else "no"
        forecast = anchor + move
        if (forecast > Decimal(str(m["floor_strike"]))) != (side == "yes"):
            continue
        yield day, at, m, archived, side, "gas alone", anchor, forecast
        other = available(diesel, at)
        if yesterday in other and two_days in other and move * (other[yesterday] - other[two_days]) > 0:
            yield day, at, m, archived, side, "gas + diesel", anchor, forecast

    for day in sorted(tsa):
        if day > END:
            continue
        at = at_eastern(day, 18, 0)
        known = available(tsa, at)
        week = timedelta(weeks=1)
        if day - week not in known:
            continue
        pairs = sorted((d for d in known if d < day and d - week in known), reverse=True)[:3]
        if len(pairs) < 3:
            continue
        anchor = known[day - week]
        choice = nearest(tsa[day], anchor, at)
        if not choice:
            continue
        m, archived = choice
        forecast = anchor + median(known[d] - known[d - week] for d in pairs)
        for name, predicted in [("TSA last week", anchor), ("TSA adjusted", forecast)]:
            side = "yes" if predicted >= Decimal(str(m["floor_strike"])) else "no"
            yield day, at, m, archived, side, name, anchor, predicted


def window_trades(client, ticker, at, end, cutoff):
    paths = []
    if at < cutoff:
        paths.append("/historical/trades")
    if end >= cutoff:
        paths.append("/markets/trades")
    tape = {}
    for path in paths:
        for t in pages(client, path, "trades", ticker=ticker, min_ts=at, max_ts=end, limit=1000):
            when = timestamp(t["created_time"])
            if at + 2 <= when < end and not t.get("is_block_trade") and Decimal(t["count_fp"]) >= 1:
                tape[t["trade_id"]] = t
    return sorted(tape.values(), key=lambda t: timestamp(t["created_time"]))


def run(client, gas_hour=19):
    gas, diesel, tsa = (boards(client, s) for s in ("KXAAAGASD", "KXDIESELD", "KXTSAD"))
    cutoff = timestamp(fetch(client, "/historical/cutoff", {})["trades_created_ts"])
    rows = []
    tapes = {}
    quotes = {}
    for day, at, m, archived, side, rule, anchor, forecast in signals(gas, diesel, tsa, gas_hour):
        if gas_hour != 19 and rule.startswith("TSA"):
            continue
        ticker = m["ticker"]
        end = min(at + 7200, int(timestamp(m["close_time"])))
        if ticker not in tapes:
            tapes[ticker] = window_trades(client, ticker, at, end, cutoff)
        tape = tapes[ticker]
        prices = [float(t[side + "_price_dollars"]) * 100 for t in tape]
        opposite = "yes" if side == "no" else "no"
        through = next((t for t in tape if (t.get("taker_outcome_side") or t.get("taker_side")) == opposite
                        and Decimal(t[side + "_price_dollars"]) * 100 < CAP), None)
        won = m["result"] == side
        payout = 100 * float(m["settlement_value_dollars"])
        if side == "no":
            payout = 100 - payout
        if (ticker, side) not in quotes:
            quotes[ticker, side] = replay_entry(client, m, archived, at, side, CAP + rounded_fee(CAP))
        quote = quotes[ticker, side]
        rows.append(dict(rule=rule, day=day.isoformat(), at=at, end=end, ticker=ticker, side=side,
                         strike=m["floor_strike"], anchor=float(anchor), forecast=float(forecast), won=won,
                         trades=len(tape), window_low=min(prices, default=None), window_high=max(prices, default=None),
                         fill_id=through["trade_id"] if through else None,
                         fill_time=through["created_time"] if through else None,
                         pnl=payout - CAP - rounded_fee(CAP) if through else 0, immediate=quote))
    return rows


def summarize(rows):
    summary = []
    for rule in sorted({r["rule"] for r in rows}):
        for period, holdout in [("development", False), ("November", True)]:
            part = [r for r in rows if r["rule"] == rule and (r["day"] >= HOLDOUT.isoformat()) == holdout]
            fills = [r for r in part if r["fill_id"]]
            immediate = [r for r in part if r["immediate"]["filled"]]
            summary.append(dict(rule=rule, period=period, signals=len(part), correct=sum(r["won"] for r in part),
                                active=sum(r["trades"] > 0 for r in part), fills=len(fills),
                                wins=sum(r["won"] for r in fills), pnl=sum(r["pnl"] for r in fills),
                                immediate_fills=len(immediate), immediate_wins=sum(r["won"] for r in immediate),
                                immediate_pnl=round(sum(r["immediate"]["pnl"] for r in immediate), 4),
                                immediate_status=dict(Counter(r["immediate"]["status"] for r in part))))
    return summary


def disagreements(client):
    """Separate check of the market side when the gas trend faces a tradable favorite."""
    gas = boards(client, "KXAAAGASD")
    rows = []
    for day, at, m, archived, trend_side, _, _, _ in signals(gas, {}, {}, gas_start=date(2026, 3, 1)):
        if date(2026, 8, 1) <= day < START:
            continue
        side = "no" if trend_side == "yes" else "yes"
        bar = next((b for b in market_candles(client, m["ticker"], archived, at - 60, at)
                    if b["end_period_ts"] == at), {})
        bid, ask = cents(bar, "yes_bid"), cents(bar, "yes_ask")
        if bid is None or ask is None:
            continue
        if side == "no":
            bid, ask = 100 - ask, 100 - bid
        if not 50 < bid <= ask <= 90:
            continue
        order = replay_entry(client, m, archived, at, side, 90 + rounded_fee(90))
        rows.append(dict(day=day.isoformat(), ticker=m["ticker"], at=at, side=side, bid=bid,
                         ask=ask, won=m["result"] == side, order=order))
    return rows


if __name__ == "__main__":
    with httpx.Client(timeout=30) as client:
        ledger = run(client)
        morning = run(client, gas_hour=10)
        contrary = disagreements(client)
    summary = summarize(ledger)
    save(OUT / "ledger.json", ledger)
    save(OUT / "summary.json", summary)
    save(OUT / "morning-gas-ledger.json", morning)
    save(OUT / "morning-gas-summary.json", summarize(morning))
    save(OUT / "gas-disagreement-ledger.json", contrary)
    print(json.dumps(summary, indent=2))
    print("10 a.m. gas timing sensitivity", json.dumps(summarize(morning), indent=2))
    for start, end in [("2026-03", "2026-08"), ("2026-08-05", "2026-11"), ("2026-11", "2026-12")]:
        candidates = [r for r in contrary if start <= r["day"] < end]
        filled = [r for r in candidates if r["order"]["filled"]]
        print("Disagreement", start, end, len(candidates), "signals", len(filled), "fills",
              sum(r["won"] for r in filled), "wins", sum(r["order"]["pnl"] for r in filled), "cents")
