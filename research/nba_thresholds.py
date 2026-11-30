"""Replay entry and exit thresholds on the NBA late-favorite rule, one contract per game."""

import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from math import ceil, floor
from pathlib import Path
from threading import Lock
import time

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import fetch, save, timestamp
from research.daily_fuel_tsa import window_trades
from research.game_state import kalshi_games, plays, schedule
from research.public_signal_replay import cents, market_candles

OUT = ROOT / "data/processed/nba-thresholds"
OLD_END = date(2026, 6, 30)
NEW_START = date(2026, 10, 20)
END = date(2026, 11, 20)
STOPS = (95, 90, 80)
SCORE_LAG = 120


def cash(price, buy, grid=100):
    """Net cash spent buying or received selling, in cents. Round the balance change."""
    fee = 7 * (price / 100) * (1 - price / 100)
    if buy:
        return ceil((price + fee) * grid - 1e-8) / grid
    return floor((price - fee) * grid + 1e-8) / grid


def book(bar, side):
    bid, ask = cents(bar, "yes_bid"), cents(bar, "yes_ask")
    if bid is None or ask is None or not 0 <= bid <= ask <= 100:
        return None, None
    return (bid, ask) if side == "yes" else (round(100 - ask, 4), round(100 - bid, 4))


class Replay:
    def __init__(self, client, ticker, cutoff):
        self.client, self.ticker, self.cutoff = client, ticker, cutoff
        self.tapes = {}

    def trades(self, at, end):
        stop = min(at + 60, end)
        if stop <= at + 2:
            return []
        if (at, stop) not in self.tapes:
            self.tapes[at, stop] = window_trades(self.client, self.ticker, at, stop, self.cutoff)
        return self.tapes[at, stop]

    def buy(self, signal, end):
        if not signal:
            return None
        at, side, ask, lead = signal
        order = dict(at=at, side=side, ask=ask, lead=lead)
        for t in self.trades(at, end):
            taker = t.get("taker_outcome_side") or t["taker_side"]
            if taker == side and round(100 * float(t[side + "_price_dollars"]), 4) <= ask:
                return dict(order, fill=timestamp(t["created_time"]), trade=t["trade_id"])
        return order

    def exits(self, order, rows, end, thresholds, score_stop=False):
        side = order["side"]
        opposite = "no" if side == "yes" else "yes"
        decisions = {}
        for at, bar, yes_lead, _ in rows:
            if not order["fill"] < at < end:
                continue
            bid, _ = book(bar, side)
            if bid is None:
                continue
            tests = {f"bid {level}": bid <= level for level in thresholds}
            if score_stop:
                tests["lead <=3"] = yes_lead is not None and (yes_lead if side == "yes" else -yes_lead) <= 3
            for name, fire in tests.items():
                if fire:
                    decisions.setdefault(name, dict(trigger=at, bid=bid))
            waiting = [v for v in decisions.values() if "sold" not in v]
            if not waiting or bid <= 0:
                continue
            sale = next((t for t in self.trades(at, end)
                         if (t.get("taker_outcome_side") or t["taker_side"]) == opposite), None)
            if sale:
                price = min(bid, round(100 * float(sale[side + "_price_dollars"]), 4))
                for v in waiting:
                    v.update(sold=timestamp(sale["created_time"]), sale_bid=bid, sale_at=at,
                             price=price, trade=sale["trade_id"])
        return decisions


def historical(client, g, slate, cutoff):
    record = dict(event=g["event"], day=str(g["day"]), ticker=g["ticker"])
    matches = [e for e in slate if set(e["teams"].values()) == g["teams"] and e["status"] == "STATUS_FINAL"]
    if len(matches) != 1:
        return dict(record, skip="no unique ESPN final")
    e = matches[0]
    log = plays(client, "nba", e["id"])
    late = [p for p in log if p[1] >= 4]
    if not late:
        return dict(record, skip="no fourth-quarter score history")
    home_yes = e["teams"]["home"] == g["yes"]
    if (log[-1][3] > log[-1][4]) != ((g["outcome"] == 1) == home_yes):
        return dict(record, skip="winner mismatch")
    last_period = max(p[1] for p in late)
    whistles = [p[0] for p in late if p[1] == last_period and p[2] == 0]
    if not whistles:
        return dict(record, skip="missing final clock")
    end = min(min(whistles), g["settle"])
    start = (min(p[0] for p in late) // 60 - 2) * 60
    until = (min(max(p[0] for p in late), g["settle"]) // 60 + 1) * 60
    if end <= start:
        return dict(record, skip="inconsistent clocks")
    bars = market_candles(client, g["ticker"], g["archived"], start, until)
    if not bars:
        return dict(record, skip="no minute quotes")
    times = [p[0] for p in log]
    rows, signals = [], {}
    for bar in sorted(bars, key=lambda b: b["end_period_ts"]):
        at = bar["end_period_ts"]
        if at >= end:
            break
        i = bisect_right(times, at - SCORE_LAG) - 1
        if i < 0 or log[i][1] < 4:
            continue
        _, _, left, home, away = log[i]
        lead = (home - away) if home_yes else (away - home)
        rows.append((at, bar, lead, left))
        if left <= 0 or abs(lead) < 6:
            continue
        side = "yes" if lead > 0 else "no"
        _, ask = book(bar, side)
        if ask is not None and 97 <= ask <= 99:
            for minimum in (6, 10):
                if abs(lead) >= minimum:
                    signals.setdefault(minimum, (at, side, ask, abs(lead)))

    replay = Replay(client, g["ticker"], cutoff)
    orders = {str(n): replay.buy(signals.get(n), end) for n in (6, 10)}
    for order in orders.values():
        if order:
            order["payout"] = 100 * (g["outcome"] if order["side"] == "yes" else 1 - g["outcome"])
    order = orders["6"]
    stops = replay.exits(order, rows, end, STOPS, score_stop=True) if order and "fill" in order else {}
    return dict(record, orders=orders, exits=stops, end=end, espn=e["id"])


def pnl(order, sale=None, grid=100):
    if not order or "fill" not in order:
        return 0
    received = cash(sale["price"], False, grid) if sale and "sold" in sale else order["payout"]
    return round(received - cash(order["ask"], True, grid), 4)


def summarize(rows):
    totals = defaultdict(Counter)
    by_day = defaultdict(Counter)
    for r in rows:
        if "orders" not in r:
            continue
        order = r["orders"]["6"]
        selections = {"hold": order, "wait for 10": r["orders"]["10"],
                      "skip first ask >98": order if order and order["ask"] <= 98 else None}
        for key in [*(f"bid {n}" for n in STOPS), "lead <=3"]:
            selections[key] = order
        for name, chosen in selections.items():
            t = totals[name]
            exit_order = r["exits"].get(name)
            filled = bool(chosen and "fill" in chosen)
            t["games"] += 1
            t["signals"] += bool(chosen)
            t["fills"] += filled
            t["held_losses"] += filled and chosen["payout"] == 0
            t["triggered"] += bool(exit_order)
            sold = bool(exit_order and "sold" in exit_order)
            t["sold"] += sold
            t["sold_losers"] += sold and chosen["payout"] == 0
            t["sold_winners"] += sold and chosen["payout"] == 100
            t["net"] += pnl(chosen, exit_order)
            t["whole_cent_net"] += pnl(chosen, exit_order, 1)
            change = pnl(chosen, exit_order) - pnl(order)
            t["delta"] += change
            by_day[name][r["day"]] += change
    result = {k: {a: round(b, 4) for a, b in v.items()} for k, v in totals.items()}
    for name, days in by_day.items():
        values = np.array([days[d] for d in sorted(days)])
        rng = np.random.default_rng(1121)
        resampled = rng.choice(values, size=(5000, len(values)), replace=True).sum(axis=1)
        result[name]["paired_95_total_cents"] = np.quantile(resampled, [0.025, 0.975]).round(2).tolist()
    return result


def paper_check(client, cutoff):
    records = []
    market_cutoff = timestamp(fetch(client, "/historical/cutoff", {})["market_settled_ts"])
    ledger_as_of = timestamp("2026-11-21T19:47:00-06:00")
    orders = json.loads((ROOT / "data/paper/state.json").read_text())["orders"]
    for o in orders:
        family = o["rule"]
        if family not in ("nba_take", "cbb_dip", "wcbb_dip") or o["tier"] != "validated" or o["status"] != "settled":
            continue
        if o["settled_at"] > ledger_as_of:
            continue
        at, end = int(o["filled_at"]), int(o["settled_at"])
        bars = market_candles(client, o["ticker"], end < market_cutoff, at, end)
        rows = [(b["end_period_ts"], b, None, None) for b in sorted(bars, key=lambda b: b["end_period_ts"])]
        order = dict(side=o["side"], ask=o["price"], fill=o["filled_at"], payout=100 * o["payout"])
        stops = STOPS if family == "nba_take" else (65,)
        exits = Replay(client, o["ticker"], cutoff).exits(order, rows, end, stops)
        records.append(dict(rule=family, event=o["event"], ticker=o["ticker"], order=order, exits=exits))
    return records


def paced_client():
    # Leave public-read capacity for the forward traders on the same machine.
    lock = Lock()
    next_request = 0.

    def pace(request):
        nonlocal next_request
        if "kalshi." in request.url.host:
            with lock:
                delay = max(0, next_request - time.monotonic())
                next_request = time.monotonic() + delay + .52
            time.sleep(delay)

    def backoff(response):
        nonlocal next_request
        if "kalshi." in response.request.url.host and int(response.headers.get("x-ratelimit-remaining", 999)) < 100:
            with lock:
                next_request = max(next_request, time.monotonic() + float(response.headers.get("x-ratelimit-reset", 1)))

    return httpx.Client(timeout=35, event_hooks={"request": [pace], "response": [backoff]})


def main():
    with paced_client() as client, ThreadPoolExecutor(4) as pool:
        cutoff = timestamp(fetch(client, "/historical/cutoff", {})["trades_created_ts"])
        games = [g for g in kalshi_games(client, "KXNBAGAME")
                 if g["day"] <= OLD_END or NEW_START <= g["day"] <= END]
        days = sorted({g["day"] for g in games})
        slates = dict(zip(days, pool.map(lambda d: schedule(client, "nba", d), days)))
        rows = []

        def run_game(g):
            try:
                return historical(client, g, slates[g["day"]], cutoff)
            except RuntimeError as exc:
                print("Deferred", g["event"], str(exc), flush=True)
                return None

        for recent in (True, False):
            group = sorted((g for g in games if (g["day"] >= NEW_START) == recent), key=lambda g: g["day"])
            pending = []
            for g, record in zip(group, pool.map(run_game, group)):
                if record is None:
                    pending.append(g)
                else:
                    rows.append(record)
                if len(rows) and len(rows) % 100 == 0:
                    print(len(rows), "of", len(games), flush=True)
            for g in pending:
                rows.append(historical(client, g, slates[g["day"]], cutoff))
            if recent:
                save(OUT / "latest-games.json", rows)
        forward = paper_check(client, cutoff)
    save(OUT / "games.json", rows)
    save(OUT / "forward.json", forward)
    report = {k: summarize([r for r in rows if (r["day"] >= str(NEW_START)) == recent])
              for k, recent in [("earlier", False), ("latest", True)]}
    save(OUT / "summary.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
