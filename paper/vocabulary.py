"""Forward paper trial for earnings calls where the market expects more repeated phrases."""

import argparse
import json
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from random import Random

import httpx
import numpy as np

from paper.earnings import FEE_CENTS, EarningsTrial, phrase, previous_call
from paper.ledger import ledger_writer
from paper.trader import Api, stamp

OUT = Path(__file__).resolve().parents[1] / "data/paper"
SERIES = "KXEARNINGSMENTION"
TARGET = 30
HOUR = 3600
POST_WINDOW = 300  # Allow the worker to receive a fresh batch book after the hour.
FINAL = {"settled", "unfilled"}


def pages(api, path, key, **params):
    cursors = set()
    while True:
        page = api.get(path, **params)
        yield from page[key]
        cursor = page.get("cursor")
        if not cursor:
            return
        if cursor in cursors:
            raise RuntimeError(f"Repeated cursor reading {path}")
        cursors.add(cursor)
        params["cursor"] = cursor


def decision_time(event):
    series, _, suffix = event.partition("-")
    if not series.startswith(SERIES):
        return None
    try:
        midnight = datetime.strptime(suffix, "%y%b%d").replace(tzinfo=UTC)
    except ValueError:
        return None
    return int(midnight.timestamp()) - 4 * HOUR


def candidates(api, event, at):
    prior, previous = previous_call(api, event, at)
    markets = defaultdict(list)
    for m in pages(api, "/markets", "markets", event_ticker=event, limit=1000):
        if m["event_ticker"] == event and stamp(m["open_time"]) < at:
            markets[phrase(m.get("yes_sub_title"))].append(m)
    matches = []
    for term in sorted(previous.keys() & markets.keys()):
        rows = markets[term]
        if len(rows) == 1 and stamp(rows[0]["close_time"]) > at:
            matches.append((term, rows[0], previous[term]))
    words = []
    if len(matches) >= 4:
        for i in range(0, len(matches), 100):
            batch = matches[i : i + 100]
            data = api.get(
                "/markets/candlesticks",
                market_tickers=",".join(m["ticker"] for _, m, _ in batch),
                start_ts=at - HOUR,
                end_ts=at,
                period_interval=60,
            )
            quotes = {
                m["market_ticker"]: bar
                for m in data["markets"]
                for bar in m["candlesticks"]
                if bar["end_period_ts"] == at
            }
            for term, market, side in batch:
                bar = quotes.get(market["ticker"]) or {}
                bid = bar.get("yes_bid", {}).get("close_dollars")
                ask = bar.get("yes_ask", {}).get("close_dollars")
                if bid is None or ask is None:
                    continue
                bid, ask = round(float(bid) * 100, 4), round(float(ask) * 100, 4)
                if not (0 < bid < ask < 100 and 2 <= round(ask - bid, 4) <= 20):
                    continue
                words.append(
                    {
                        "phrase": term,
                        "ticker": market["ticker"],
                        "side": side,
                        "bid": bid,
                        "ask": ask,
                        "mid": (bid + ask) / 2,
                        "expires": min(at + 4 * HOUR, stamp(market["close_time"])),
                    }
                )
    return prior, words


def freeze(api, guard, event, call):
    at = call["decision"]
    prior, words = candidates(api, event, at)
    prior_count = sum(w["side"] == "yes" for w in words)
    expected = sum(w["mid"] for w in words) / 100
    gap = round(expected - prior_count, 6)
    record = {"prior": prior, "words": words, "prior_count": prior_count, "expected": expected, "gap": gap}
    if len(words) < 4 or gap < 1.5:
        return dict(record, status="insufficient quotes" if len(words) < 4 else "below threshold")
    regime = guard.regime(at)
    record.update(regime)
    if regime["regime"] != "clear":
        return dict(record, status="bear skip" if regime["regime"] == "bear" else "index unavailable")
    pick = max((w for w in words if w["side"] == "no"), key=lambda w: w["mid"])
    control = Random("earnings-vocabulary-v1/" + event).choice(words)
    legs = {}
    for label, word in [("rule", pick), ("control", control)]:
        bid = word["bid"] if word["side"] == "yes" else 100 - word["ask"]
        legs[label] = {
            "ticker": word["ticker"],
            "phrase": word["phrase"],
            "side": word["side"],
            "price": round(bid + 1, 4),
            "expires": word["expires"],
            "status": "waiting",
        }
    return dict(record, status="enrolled", legs=legs)


def posting_book(book, side):
    """Keep fractional-cent quotes and displayed quantities on both sides."""
    levels = book.get("orderbook_fp") or {}
    opposite = "yes" if side == "no" else "no"

    def best(key):
        rows = [(float(p), float(n)) for p, n in levels.get(key + "_dollars", []) if float(n) > 0]
        return max(rows, default=(None, 0))

    bid, bid_size = best(side)
    other, ask_size = best(opposite)
    return {
        "bid": None if bid is None else round(100 * bid, 4),
        "bid_size": bid_size,
        "ask": None if other is None else round(100 * (1 - other), 4),
        "ask_size": ask_size,
    }


def post(api, call, clock):
    at = call["decision"] + HOUR
    now = clock()
    books = {}
    if now < at + POST_WINDOW:
        tickers = sorted({leg["ticker"] for leg in call["legs"].values()})
        reply = api.get("/markets/orderbooks", tickers=tickers, depth=1)
        books = {book["ticker"]: book for book in reply["orderbooks"]}
        now = clock()  # The fill window starts only after receiving the books.
    for leg in call["legs"].values():
        book = posting_book(books.get(leg["ticker"], {}), leg["side"])
        leg.update(book=book, checked=now)
        if now >= at + POST_WINDOW:
            reason = "missed posting window"
        elif now >= leg["expires"]:
            reason = "market closed"
        elif book["bid"] is None or book["ask"] is None or not 0 < book["bid"] <= book["ask"] < 100:
            reason = "unusable book"
        elif leg["price"] >= book["ask"]:
            reason = "would cross"
        else:
            leg.update(status="posted", placed=now)
            continue
        leg.update(status="unfilled", reason=reason, net=0.0)


def window_trades(api, ticker, first, end, now):
    paths = ["/markets/trades"]
    if now - end > 86400:  # A restart can leave the fill window on the other side of archival.
        cutoff = stamp(api.get("/historical/cutoff")["trades_created_ts"])
        if first < cutoff:
            paths = ["/historical/trades"] if end <= cutoff else ["/historical/trades", "/markets/trades"]
    for path in paths:
        yield from pages(
            api, path, "trades", ticker=ticker, min_ts=int(first), max_ts=int(end) + 1, limit=1000
        )


def grade(api, leg, now):
    try:
        m = api.get("/markets/" + leg["ticker"])["market"]
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 404:
            raise
        m = api.get("/historical/markets/" + leg["ticker"])["market"]
    end = min(leg["expires"], stamp(m["close_time"]))
    if leg["status"] == "posted":
        first = leg["placed"] + 2
        opposite = "yes" if leg["side"] == "no" else "no"
        hit = None
        if first < end:
            for t in window_trades(api, leg["ticker"], first, end, now):
                when = stamp(t["created_time"])
                if (
                    first <= when < end
                    and not t.get("is_block_trade")
                    and float(t["count_fp"]) >= 1
                    and (t.get("taker_outcome_side") or t.get("taker_side")) == opposite
                    and round(100 * float(t[leg["side"] + "_price_dollars"]), 4) < leg["price"]
                    and (hit is None or when < hit[0])
                ):
                    hit = (when, t["trade_id"])
        if hit is None:
            leg.update(status="unfilled", reason="no qualifying print", net=0.0)
            return
        leg.update(status="filled", filled_at=hit[0], trade_id=hit[1])
    value = m.get("settlement_value_dollars")
    if m.get("status") in ("settled", "finalized") and m.get("settlement_ts") and value is not None:
        value = float(value)
        if not 0 <= value <= 1:
            raise ValueError("Unexpected settlement value")
        payout = 100 * (value if leg["side"] == "yes" else 1 - value)
        leg.update(
            status="settled", payout=payout, fee=FEE_CENTS, net=round(payout - leg["price"] - FEE_CENTS, 4)
        )
    else:
        leg["next_check"] = now + HOUR


def summary(state):
    calls = state.get("calls", {})
    entries = [(e, c) for e, c in calls.items() if "legs" in c]
    finished = [(e, c["legs"]) for e, c in entries if all(l["status"] in FINAL for l in c["legs"].values())]
    result = {
        "enrolled": len(entries),
        "finished": len(finished),
        "target": TARGET,
        "scheduled": sum(c["status"] == "scheduled" for c in calls.values()) if len(entries) < TARGET else 0,
        "skips": dict(
            Counter(c["status"] for c in calls.values() if c["status"] not in ("scheduled", "enrolled"))
        ),
    }
    for label in ("rule", "control"):
        legs = [pair[label] for _, pair in finished]
        result[label] = {
            "fills": sum(l["status"] == "settled" for l in legs),
            "misses": sum(l["status"] == "unfilled" for l in legs),
            "net_cents": round(sum(l["net"] for l in legs), 4),
        }
    if len(finished) == TARGET:
        groups = defaultdict(lambda: [0.0, 0])
        for event, pair in finished:
            group = groups[event.split("-")[0]]
            group[0] += pair["rule"]["net"] - pair["control"]["net"]
            group[1] += 1
        if len(groups) >= 2:
            rows = np.array(list(groups.values()))
            index = np.random.default_rng(1121).integers(len(rows), size=(5000, len(rows)))
            sums = rows[index].sum(axis=1)
            result["paired_ci_cents_per_call"] = np.quantile(sums[:, 0] / sums[:, 1], [0.025, 0.975]).tolist()
    return result


class VocabularyTrial:
    def __init__(self, api, out=OUT, clock=time.time):
        self.api, self.clock = api, clock
        self.guard = EarningsTrial(api)
        self.file = Path(out) / "vocabulary.json"
        self.state = (
            json.loads(self.file.read_text())
            if self.file.exists()
            else {"started": clock(), "calls": {}, "series_left": [], "next_scan": 0}
        )
        self.retry = {}

    def save(self):
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(self.state, indent=1, allow_nan=False))
        temp.replace(self.file)

    def discover(self, series):
        calls = self.state["calls"]
        found = {
            m["event_ticker"]
            for m in pages(self.api, "/markets", "markets", series_ticker=series, status="open", limit=1000)
        }
        for event in sorted(found):
            at = decision_time(event)
            if at is not None and at >= self.state["started"] and event not in calls:
                calls[event] = {"decision": at, "status": "scheduled"}

    def job(self, now):
        calls = self.state["calls"]
        enrolled = sum("legs" in c for c in calls.values())
        due = []
        for event, call in calls.items():
            if "legs" in call:
                if any(l["status"] == "waiting" for l in call["legs"].values()):
                    due.append((0, call["decision"] + HOUR, event, "post"))
                for label, leg in call["legs"].items():
                    if leg["status"] in ("posted", "filled"):
                        due.append((2, leg.get("next_check", leg["expires"] + 60), event, label))
            elif enrolled < TARGET and call["status"] == "scheduled":
                due.append(
                    (1, call["decision"] + 60, event, "freeze")
                )  # Wait for the completed candle to publish.
        if enrolled < TARGET:
            due.append((3, self.state["next_scan"], "", "catalog"))
            if self.state["series_left"]:
                due.append((4, 0, self.state["series_left"][0], "scan"))
        for _, at, key, action in sorted(due):
            if now >= max(at, self.retry.get((key, action), 0)):
                return key, action
        return None

    def step(self):
        now = self.clock()
        task = self.job(now)
        if task is None:
            return False
        key, action = task
        calls = self.state["calls"]
        try:
            if action == "catalog":
                rows = pages(self.api, "/series", "series", category="Mentions")
                series = sorted({s["ticker"] for s in rows if s["ticker"].startswith(SERIES)})
                if not series:
                    raise ValueError("Empty earnings series catalog")
                # Scan at the daily decision as well, to catch calls listed since the last sweep.
                next_decision = (int(now - 20 * HOUR) // 86400 + 1) * 86400 + 20 * HOUR
                self.state.update(series_left=series, next_scan=min(now + 6 * HOUR, next_decision))
            elif action == "scan":
                self.discover(key)
                self.state["series_left"].pop(0)
                if not self.state["series_left"]:
                    self.state["last_scan"] = self.clock()
            elif action == "freeze":
                call = calls[key]
                if now >= call["decision"] + HOUR:
                    call["status"] = "missed decision window"
                else:
                    call.update(freeze(self.api, self.guard, key, call), recorded=self.clock())
            elif action == "post":
                post(self.api, calls[key], self.clock)
            else:
                leg = calls[key]["legs"][action]
                grade(self.api, leg, now)
                other = calls[key]["legs"]["control" if action == "rule" else "rule"]
                if other.get("ticker") == leg["ticker"] and other.get("side") == leg["side"]:
                    other.update(leg)  # A coincident random draw represents the same hypothetical bid.
            self.retry.pop(task, None)
        except (httpx.HTTPError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            self.retry[task] = self.clock() + 30
            if action == "scan":  # One unavailable issuer must not block discovery of others.
                self.state["series_left"].append(self.state["series_left"].pop(0))
            self.state["last_error"] = {
                "time": self.clock(),
                "key": key,
                "action": action,
                "error": str(exc)[:160],
            }
            print(f"Trial {action} retry for {key}: {exc}", flush=True)
        if sum("legs" in c for c in calls.values()) == TARGET:
            result = summary(self.state)
            if result["finished"] == TARGET:
                self.state["final_score"] = result
        self.save()
        return True


def report(out=OUT):
    file = Path(out) / "vocabulary.json"
    if not file.exists():
        print("Earnings vocabulary paper trial has not started.")
        return
    state = json.loads(file.read_text())
    result = state.get("final_score") or summary(state)
    print(
        f"Earnings vocabulary paper trial | {result['enrolled']}/{TARGET} qualifying calls, "
        f"{result['finished']} scored, {result['scheduled']} upcoming"
    )
    for label in ("rule", "control"):
        r = result[label]
        print(f"  {label} | {r['fills']} fills, {r['misses']} misses, net ${r['net_cents'] / 100:+.2f}")
    if result["skips"]:
        print("  Skipped | " + ", ".join(f"{k} {n}" for k, n in sorted(result["skips"].items())))
    if "final_score" in state:
        ci = result.get("paired_ci_cents_per_call")
        if ci:
            print(f"  Final 95% paired interval {ci[0]:+.2f} to {ci[1]:+.2f} cents per call")
        review = ci and ci[0] > 0 and result["rule"]["net_cents"] > 0
        print("  Sizing review criteria met." if review else "  Sizing review criteria unmet.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "report"))
    parser.add_argument("--dir", type=Path, default=OUT)
    args = parser.parse_args()
    if args.command == "report":
        report(args.dir)
        return
    with ledger_writer(args.dir / "vocabulary.json"):
        trial = VocabularyTrial(Api(per_second=2), args.dir)
        trial.save()
        print(f"Earnings vocabulary paper trial started, target {TARGET} calls", flush=True)
        while "final_score" not in trial.state:
            if not trial.step():
                time.sleep(2)
        report(args.dir)


if __name__ == "__main__":
    main()
