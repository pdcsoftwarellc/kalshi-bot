"""Forward one-contract paper trial for 30-minute U.S. gasoline price momentum."""

import argparse
from collections import Counter
from datetime import datetime, time as wall_time, timedelta
import json
from pathlib import Path
import time
from zoneinfo import ZoneInfo

import httpx

from paper.ledger import ledger_writer
from paper.trader import Api, OUT, stamp
from paper.vocabulary import pages, posting_book, window_trades
from research.api_cost import save
from research.fuel_offer_discovery import select
from research.november_rule_trials import on_side, rounded_fee

ET = ZoneInfo("America/New_York")
SERIES = "KXAAAGASD"
GRACE = 30
REVIEW = 30
DAY = timedelta(days=1)


def opening(day):
    return int(datetime.combine(day, wall_time(13), ET).timestamp())


def event_at(at):
    day = datetime.fromtimestamp(at, ET).date() + DAY
    return f"{SERIES}-{day:%y%b%d}".upper()


def signal(api, event, at):
    markets = sorted(
        (m for m in pages(api, "/markets", "markets", event_ticker=event, limit=1000)
         if m["event_ticker"] == event and m["status"] in ("active", "open")
         and stamp(m["open_time"]) < at and stamp(m["close_time"]) >= at + 300),
        key=lambda m: m["floor_strike"],
    )
    tapes = {}
    for i in range(0, len(markets), 45):
        tickers = [m["ticker"] for m in markets[i:i + 45]]
        data = api.get("/markets/candlesticks", market_tickers=",".join(tickers), period_interval=1,
                       start_ts=at - 36 * 60, end_ts=at)
        batch = {m["market_ticker"]: {b["end_period_ts"]: b for b in m["candlesticks"]} for m in data["markets"]}
        if set(batch) != set(tickers):
            raise ValueError("Incomplete gasoline candle batch")
        tapes.update(batch)
    candidates, _ = select(markets, tapes, at, scans=1)
    pick = candidates.get("30-minute move")
    if pick:
        pick["close"] = next(stamp(m["close_time"]) for m in markets if m["ticker"] == pick["ticker"])
    return pick, len(markets)


def market_details(api, ticker):
    try:
        return api.get("/markets/" + ticker)["market"]
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 404:
            raise
        return api.get("/historical/markets/" + ticker)["market"]


class GasolineTrial:
    def __init__(self, api, directory, clock=time.time):
        self.api, self.clock = api, clock
        self.file = Path(directory) / "gasoline.json"
        if self.file.exists():
            self.state = json.loads(self.file.read_text())
        else:
            now = clock()
            day = datetime.fromtimestamp(now, ET).date()
            first = opening(day if now <= opening(day) else day + DAY)
            self.state = dict(started=now, next_scan=first, days={})
            self.save()
        self.retry = {}

    def save(self):
        save(self.file, self.state)

    def scan(self, at):
        event = event_at(at)
        day = datetime.fromtimestamp(at, ET).date()
        row = self.state["days"].setdefault(event, {"checks": [], "status": "scanning"})
        following = opening(day + DAY)
        if self.clock() > at + GRACE:
            row.update(status="coverage gap", missed_at=at)
            self.state["next_scan"] = following
            return
        pick, count = signal(self.api, event, at)
        received = self.clock()
        if received > at + GRACE:
            row.update(status="coverage gap", missed_at=at)
            self.state["next_scan"] = following
            return
        row["checks"].append(dict(at=at, received=received, markets=count))
        if pick:
            yes = pick["yes_bid"] + pick["yes_ask"] >= 100
            _, favorite_ask = on_side((pick["yes_bid"], pick["yes_ask"]), yes)
            legs = {"momentum": dict(side=pick["side"], ask=pick["ask"])}
            legs["favorite"] = dict(side="yes" if yes else "no", ask=favorite_ask)
            row.update(status="book", due=received, signal=pick, legs=legs)
            self.state["next_scan"] = following  # Persist the daily choice before requesting depth.
        elif at < opening(day) + 7200:
            self.state["next_scan"] = at + 900
        else:
            row["status"] = "no signal" if any(c["markets"] for c in row["checks"]) else "no board"
            self.state["next_scan"] = following

    def book(self, row):
        pick = row["signal"]
        book = {}
        if self.clock() <= pick["at"] + GRACE:
            book = self.api.get("/markets/" + pick["ticker"] + "/orderbook", depth=1)
            if "orderbook_fp" not in book:
                raise ValueError("Missing gasoline order book")
        received = self.clock()
        for leg in row["legs"].values():
            top = posting_book(book, leg["side"])
            leg.update(book=top, received=received)
            if received > pick["at"] + GRACE:
                reason = "book arrived late"
            elif not 20 <= leg["ask"] <= 80:
                reason = "outside price band"
            elif (top["bid"] is None or top["ask"] is None or not 0 < top["bid"] <= top["ask"] <= leg["ask"]
                  or top["ask_size"] < 1):
                reason = "price or depth unavailable"
            else:
                leg["status"] = "watching"
                continue
            leg.update(status="miss", reason=reason, net=0)
        row.update(status="tape" if any(v["status"] == "watching" for v in row["legs"].values()) else "done",
                   due=pick["at"] + 360)  # Give the public tape a minute to publish.

    def tape(self, row):
        pick = row["signal"]
        end = pick["at"] + 300
        first = min(v["received"] + 2 for v in row["legs"].values() if v["status"] == "watching")
        trades = sorted((t for t in window_trades(self.api, pick["ticker"], first, end, self.clock())
                         if first <= stamp(t["created_time"]) < end and not t.get("is_block_trade")
                         and float(t["count_fp"]) >= 1), key=lambda t: stamp(t["created_time"]))
        for leg in row["legs"].values():
            if leg["status"] != "watching":
                continue
            side = leg["side"]
            hit = next((t for t in trades if (t.get("taker_outcome_side") or t.get("taker_side")) == side
                        and round(100 * float(t[side + "_price_dollars"]), 4) <= leg["ask"]), None)
            if hit:
                leg.update(status="filled", trade_id=hit["trade_id"], filled_at=stamp(hit["created_time"]))
            else:
                leg.update(status="miss", reason="no confirming trade", net=0)
        row.update(status="settlement" if any(v["status"] == "filled" for v in row["legs"].values()) else "done",
                   due=pick["close"] + 60)

    def settle(self, row):
        m = market_details(self.api, row["signal"]["ticker"])
        if m.get("status") not in ("finalized", "settled") or not m.get("settlement_ts"):
            row["due"] = self.clock() + 3600
            return
        payout = float(m["settlement_value_dollars"]) * 100
        if not 0 <= payout <= 100:
            raise ValueError("Invalid gasoline settlement")
        for leg in row["legs"].values():
            if leg["status"] == "filled":
                value = payout if leg["side"] == "yes" else 100 - payout
                ask = leg["ask"]
                leg.update(status="settled", payout=value, fee=rounded_fee(ask),
                           net=round(value - ask - rounded_fee(ask), 4),
                           stressed_net=round(value - ask - 2 - rounded_fee(ask + 2), 4))
        row.update(status="done", settled=m["settlement_ts"])

    def step(self):
        at = self.state["next_scan"]
        tasks = [(at, "scan", event_at(at))]
        for event, row in self.state["days"].items():
            if row["status"] in ("book", "tape", "settlement"):
                tasks.append((row["due"], row["status"], event))
        now = self.clock()
        ready = [(max(due, self.retry.get((kind, event), 0)), kind, event) for due, kind, event in tasks]
        due, kind, event = min(ready)
        if due > now:
            return min(60, due - now)
        try:
            if kind == "scan":
                self.scan(at)
            else:
                getattr(self, {"book": "book", "tape": "tape", "settlement": "settle"}[kind])(self.state["days"][event])
            self.retry.pop((kind, event), None)
        except (httpx.HTTPError, ValueError, KeyError, RuntimeError, TypeError) as exc:
            self.retry[kind, event] = self.clock() + (3 if kind in ("scan", "book") else 60)
            self.state["last_error"] = dict(at=self.clock(), event=event, action=kind, message=str(exc)[:200])
            print(f"Gasoline {event} {kind} retry: {exc}", flush=True)
        self.save()
        return 0


def report(state):
    rows = list(state["days"].values())
    rows_done = [r for r in rows if r["status"] == "done"]
    print(f"Gasoline paper trial | {sum('legs' in r for r in rows)} signals, {len(rows_done)} scored days")
    for name in ("momentum", "favorite"):
        legs = [r["legs"][name] for r in rows_done]
        fills = [leg for leg in legs if leg["status"] == "settled"]
        net = sum(leg["net"] for leg in legs) / 100
        stressed = sum(leg["stressed_net"] for leg in fills) / 100
        print(f"  {name}: {len(fills)} settled fills, {len(legs) - len(fills)} misses, "
              f"net ${net:+.2f}, extra 2¢ cost ${stressed:+.2f}")
        if name == "momentum":
            print(f"  First review after {REVIEW} settled momentum fills ({len(fills)}/{REVIEW}).")
    counts = Counter(r["status"] for r in rows)
    print(f"  {counts['no signal']} no-signal days, {counts['no board']} unlisted, {counts['coverage gap']} coverage gaps")
    print("  Next scan", datetime.fromtimestamp(state["next_scan"], ET).strftime("%Y-%m-%d %I:%M %p %Z"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "report"))
    parser.add_argument("--dir", type=Path, default=OUT)
    args = parser.parse_args()
    file = args.dir / "gasoline.json"
    if args.command == "report":
        if file.exists():
            report(json.loads(file.read_text()))
        else:
            print("Gasoline paper trial has not started.")
        return
    with ledger_writer(file):
        trial = GasolineTrial(Api(per_second=2), args.dir)
        report(trial.state)
        while True:
            time.sleep(trial.step())


if __name__ == "__main__":
    main()
