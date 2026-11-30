"""Prospective one-contract paper trial of 25–34¢ men's college road underdogs."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import json
from pathlib import Path
import time

import httpx

from paper.gasoline import market_details
from paper.ledger import ledger_writer
from paper.trader import Api, OUT, stamp
from paper.vocabulary import pages, posting_book, window_trades
from research.api_cost import save
from research.cbb_home_underdogs import SERIES, link, reference_midpoint
from research.november_rule_trials import EASTERN, rounded_fee
from research.outside_lines import SITE, slim

FILE = "road-underdog.json"
GRACE = 30


def scoreboard(client, day):
    response = client.get(f"{SITE}/mens-college-basketball/scoreboard",
                          params=dict(dates=day.strftime("%Y%m%d"), groups=50, limit=500))
    response.raise_for_status()
    games = []
    for e in response.json()["events"]:
        teams = e["competitions"][0]["competitors"]
        if len(teams) == 2 and {t.get("homeAway") for t in teams} == {"home", "away"}:
            games.append(e)
    return slim({"events": games})


def cheapest(books, limit):
    offers = [b for b in books if b["bid"] is not None and b["ask"] is not None
              and 0 < b["bid"] <= b["ask"] and 25 <= b["ask"] <= min(34, limit) and b["ask_size"] >= 1]
    return min(offers, key=lambda b: (b["ask"], -b["ask_size"], b["ticker"]), default=None)


class RoadTrial:
    def __init__(self, api, fixtures, directory, clock=time.time):
        self.api, self.fixtures, self.clock = api, fixtures, clock
        self.file = Path(directory) / FILE
        self.state = (json.loads(self.file.read_text()) if self.file.exists()
                      else dict(started=clock(), games={}))
        self.next_scan = 0
        self.boards, self.history, self.retry = {}, {}, {}

    def schedule(self, day):
        now = self.clock()
        if day not in self.boards or now - self.boards[day][0] >= 10:
            rows = self.fixtures(day)
            self.boards = {d: v for d, v in self.boards.items() if now-v[0] < 10}
            self.boards[day] = self.clock(), rows
        return self.boards[day][1]

    def discover(self):
        now = self.clock()
        today = datetime.fromtimestamp(now, EASTERN).date()
        groups = defaultdict(list)
        for market in pages(self.api, "/markets", "markets", series_ticker=SERIES, status="open", limit=1000):
            if market["status"] in ("open", "active"):
                groups[market["event_ticker"]].append({k: market[k] for k in ("ticker", "yes_sub_title")})
        candidates = []
        counts = Counter()
        for day in (today, today + timedelta(days=1)):
            schedule = self.schedule(day)
            for event, pair in groups.items():
                if len(pair) != 2 or not event.startswith(f"{SERIES}-{day:%y%b%d}".upper()):
                    continue
                pair = sorted(pair, key=lambda m: m["ticker"])
                game, idx = link(pair, schedule)
                if not game or game["status"] != "STATUS_SCHEDULED":
                    continue
                if game["neutral"] is not False:
                    counts["neutral_or_unknown"] += 1
                    continue
                tip = stamp(game["date"])
                if tip % 60 or datetime.fromtimestamp(tip, EASTERN).date() != day or tip-600+GRACE < self.state["started"]:
                    continue
                away = int(game["teams"][idx]["home"])
                candidates.append(dict(event=event, day=day.isoformat(), espn=game["id"], tip=int(tip),
                                       pair=pair, away=away, team=pair[away]["yes_sub_title"]))
        matches = Counter(r["espn"] for r in candidates)
        enrolled = {r["espn"]: name for name, r in self.state["games"].items()}
        for r in candidates:
            if matches[r["espn"]] != 1 or enrolled.get(r["espn"], r["event"]) != r["event"]:
                continue
            old = self.state["games"].get(r["event"])
            if old is None or old["status"] == "scheduled":
                self.state["games"][r["event"]] = dict(r, status="scheduled", due=r["tip"]-600)
        self.state["last_scan"] = dict(at=self.clock(), listed=len(groups), **counts)
        self.next_scan = self.clock() + 300

    def pregame(self, row):
        day = datetime.fromisoformat(row["day"]).date()
        game, idx = link(row["pair"], self.schedule(day))
        return (game is not None and game["id"] == row["espn"] and game["neutral"] is False
                and game["status"] == "STATUS_SCHEDULED" and stamp(game["date"]) == row["tip"]
                and int(game["teams"][idx]["home"]) == row["away"])

    def midpoint(self, row):
        at = row["tip"] - 600
        ticker = row["pair"][0]["ticker"]
        if at not in self.history or ticker not in self.history[at]:
            tickers = sorted({r["pair"][0]["ticker"] for r in self.state["games"].values()
                              if r["status"] == "scheduled" and r["tip"] == row["tip"]})
            self.history = {k: v for k, v in self.history.items() if k >= at-60}
            batch = self.history.setdefault(at, {})
            for i in range(0, len(tickers), 50):
                group = tickers[i:i+50]
                data = self.api.get("/markets/candlesticks", market_tickers=",".join(group),
                                    start_ts=at-15*60, end_ts=at, period_interval=1)
                for m in data["markets"]:
                    bars = {b["end_period_ts"]: b for b in m["candlesticks"]}
                    batch[m["market_ticker"]] = reference_midpoint(bars, at)
            if ticker not in batch:
                raise ValueError("Missing reference market in candle response")
        return self.history[at][ticker]

    def snapshot(self, row):
        tickers = [m["ticker"] for m in row["pair"]]
        data = self.api.get("/markets/orderbooks", tickers=tickers, depth=1)
        books = {b["ticker"]: b for b in data["orderbooks"] if "orderbook_fp" in b}
        if set(books) != set(tickers):
            raise ValueError("Incomplete two-book response")
        result = []
        for i, ticker in enumerate(tickers):
            side = "yes" if i == row["away"] else "no"
            result.append(dict(ticker=ticker, side=side, **posting_book(books[ticker], side)))
        return dict(at=self.clock(), books=result)

    def observe(self, row):
        first = row["status"] == "scheduled"
        deadline = row["due"] + GRACE
        if self.clock() > deadline:
            row.update(status="coverage gap", reason="missed initial window" if first else "missed confirmation window")
            return
        if not self.pregame(row):
            row.update(status="skipped" if first else "miss", reason="fixture, venue or start changed")
            return
        if first:
            mid = self.midpoint(row)
            road_mid = None if mid is None else round(100-mid if row["away"] else mid, 4)
            row["midpoint"] = road_mid
            if road_mid is None or not 25 <= road_mid < 35:
                row.update(status="skipped", reason="insufficient history" if mid is None else "outside road price band")
                return
        snap = self.snapshot(row)
        row["initial" if first else "confirmation"] = snap
        if snap["at"] > deadline:
            row.update(status="coverage gap", reason="late book snapshot")
            return
        best = cheapest(snap["books"], row["midpoint"]+2 if first else row["limit"])
        if not best:
            row.update(status="skipped" if first else "miss", reason="no eligible sized ask")
        elif first:
            row.update(status="confirm", limit=best["ask"], due=row["tip"]-540)
        else:
            row.update(status="tape", route=best["ticker"], side=best["side"], ask=best["ask"],
                       end=snap["at"]+60, due=snap["at"]+120)

    def tape(self, row):
        first = row["confirmation"]["at"] + 2
        trades = sorted(window_trades(self.api, row["route"], first, row["end"], self.clock()),
                        key=lambda t: stamp(t["created_time"]))
        hit = None
        for t in trades:
            if (first <= stamp(t["created_time"]) < row["end"] and not t.get("is_block_trade")
                    and float(t["count_fp"]) >= 1 and (t.get("taker_outcome_side") or t.get("taker_side")) == row["side"]
                    and round(100*float(t[row["side"]+"_price_dollars"]), 4) <= row["ask"]):
                hit = dict(id=t["trade_id"], at=stamp(t["created_time"]),
                           price=round(100*float(t[row["side"]+"_price_dollars"]), 4))
                break
        row.update(status="settlement", trade=hit, due=row["tip"]+2*3600)

    def settle(self, row):
        m = market_details(self.api, row["route"])
        if m.get("status") not in ("finalized", "settled") or not m.get("settlement_ts"):
            row["due"] = self.clock()+900
            return
        payout = float(m["settlement_value_dollars"])*100
        if not 0 <= payout <= 100:
            raise ValueError("Invalid settlement")
        payout = payout if row["side"] == "yes" else 100-payout
        fee = rounded_fee(row["ask"])
        quote_net = round(payout-row["ask"]-fee, 4)
        row.update(status="done", payout=payout, settled_at=stamp(m["settlement_ts"]), quote_net=quote_net,
                   net=quote_net if row["trade"] else 0, fee=fee if row["trade"] else 0)

    def step(self):
        tasks = [(self.next_scan, "", "discover")]
        for event, row in self.state["games"].items():
            if row["status"] in ("scheduled", "confirm", "tape", "settlement"):
                key = (event, row["status"])
                tasks.append((max(row["due"], self.retry.get(key, 0)), *key))
        now = self.clock()
        ready = [t for t in tasks if t[0] <= now]
        if not ready:
            return min(60, min(t[0] for t in tasks)-now)
        # Time-sensitive snapshots take priority over tape lookups and settlements.
        _, event, action = min(ready, key=lambda t: (t[2] not in ("scheduled", "confirm"), t[0], t[1]))
        try:
            if action == "discover":
                self.discover()
            else:
                row = self.state["games"][event]
                if action in ("scheduled", "confirm"):
                    self.observe(row)
                elif action == "tape":
                    self.tape(row)
                else:
                    self.settle(row)
            self.retry.pop((event, action), None)
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            delay = 3 if action in ("scheduled", "confirm") else 30
            if action == "discover":
                self.next_scan = self.clock()+delay
            else:
                self.retry[event, action] = self.clock()+delay
            self.state["last_error"] = dict(at=self.clock(), event=event, action=action, error=str(exc)[:200])
            print(f"Road underdog {event} {action} retry: {exc}", flush=True)
        save(self.file, self.state)
        return 0


def report(directory):
    file = Path(directory) / FILE
    if not file.exists():
        print("Road-underdog paper trial has not started.")
        return
    rows = json.loads(file.read_text())["games"].values()
    done = [r for r in rows if r["status"] == "done"]
    fills = [r for r in rows if r.get("trade")]
    missed = sum(r["status"] == "miss" or ("trade" in r and r["trade"] is None) for r in rows)
    print(f"College road underdogs 25–34¢ | paper, 1 contract | {sum('limit' in r for r in rows)} signals, "
          f"{len(fills)} trade-confirmed fills, {missed} misses, "
          f"{sum(r['status'] == 'coverage gap' for r in rows)} coverage gaps")
    print(f"  Settled: {sum(bool(r['trade']) for r in done)} confirmed fills, "
          f"net ${sum(r['net'] for r in done)/100:+.2f}; "
          f"all {len(done)} settled executable quotes ${sum(r['quote_net'] for r in done)/100:+.2f}.")
    pending = [r["due"] for r in rows if r["status"] in ("scheduled", "confirm")]
    if pending:
        print("  Next book check", datetime.fromtimestamp(min(pending), EASTERN).strftime("%Y-%m-%d %H:%M %Z"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "report"))
    parser.add_argument("--dir", type=Path, default=OUT)
    args = parser.parse_args()
    if args.command == "report":
        report(args.dir)
        return
    with ledger_writer(args.dir/FILE), httpx.Client(timeout=10) as client:
        trial = RoadTrial(Api(per_second=2), lambda day: scoreboard(client, day), args.dir)
        while True:
            time.sleep(trial.step())


if __name__ == "__main__":
    main()
