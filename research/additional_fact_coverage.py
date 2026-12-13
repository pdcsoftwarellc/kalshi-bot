"""Count pre-entry facts against the first subsequent recorded winner-market book."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
from zoneinfo import ZoneInfo

from paper.rules import game_clock
from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import ROOT, dt
from research.live_games import QUOTE, SERIES

RAW = ROOT / "data/raw/live-games"
CUTOFF = "2026-12-09T19:10:00Z"
CENTRAL = ZoneInfo("America/Chicago")
OUT = ROOT / "research/results/2026-12-09-additional-fact-coverage.jsonl"
DEFINITIONS = {
    "tennis": "First set. One player's recorded double faults rise from 1 to 2 while the opponent stays at 0. Consecutive valid observations must be at most 60 seconds apart. Select the opponent.",
    "football": "Regulation, positive clock, score margin at most 8, including ties. First down, goal-to-go, 1–10 yards from the opponent's goal, with yards to go equal to the yard line. Fresh update within 30 seconds, excluding pending tries and plays under review. Select the offense.",
    "hockey": "In one regulation period the same team scores two consecutive observed single goals, with at most 120 seconds of game clock from the observation before the first goal through the observation of the second. Select the scoring team.",
}
SPORTS = {s: "tennis" for s in SERIES if s.endswith("MATCH")}
SPORTS.update(KXNFLGAME="football", KXNCAAFGAME="football", KXNHLGAME="hockey")


def tennis(s, prev, at, ref):
    ids = [s.get(f"competitor{i}_id") for i in (1, 2)]
    faults = [(s.get(f"competitor{i}_statistics") or {}).get("double_faults") for i in (1, 2)]
    if (s.get("match_status") != "1st_set" or s.get("completed_rounds") != 0
            or not all(ids) or len(set(ids)) != 2 or any(type(x) is not int or x < 0 for x in faults)):
        prev.clear()
        return
    before = prev.copy()
    prev.update(ids=ids, faults=faults, ts=at, row=ref)
    if before.get("ids") != ids or not 0 < at-before["ts"] <= 60:
        return
    for i in (0, 1):
        if before["faults"][i] == 1 and faults[i] == 2 and before["faults"][1-i] == faults[1-i] == 0:
            return dict(target=ids[1-i], other_id=ids[i], competitor_ids=ids, faults=faults, previous=before)


def football(s, at):
    sit = s.get("situation") or {}
    clock = game_clock(s.get("clock"))
    scores = [s.get("home_points"), s.get("away_points")]
    distance = sit.get("yardline")
    source = s.get("last_updated_ts")
    offense, defense = sit.get("possession_team_id"), sit.get("side_team_id")
    if (s.get("quarter") in (1, 2, 3, 4) and clock is not None and 0 < clock <= 900
            and all(type(p) is int and p >= 0 for p in scores) and abs(scores[0]-scores[1]) <= 8
            and s.get("is_under_review") is not True and s.get("pending_try") is not True
            and isinstance(source, (int, float)) and 0 <= at-source <= 30
            and sit.get("down") == 1 and sit.get("goal_to_go") is True and type(distance) is int
            and 1 <= distance <= 10 and distance == sit.get("yfd") and offense and defense and offense != defense):
        return dict(target=offense, other_id=defense, score_home_away=scores, quarter=s["quarter"],
                    clock=s["clock"], last_updated_ts=source, situation=sit)


def hockey(s, prev, at, ref):
    p = s.get("period")
    c = game_clock(s.get("period_remaining_time"))
    score = [s.get("home_points"), s.get("away_points")]
    if p not in (1, 2, 3) or c is None or not 0 <= c <= 1200 or any(type(v) is not int or v < 0 for v in score):
        prev.clear()
        return
    current = dict(score=score, clock=c, ts=at, row=ref, period=p)
    old = prev.get("state")
    prev["state"] = current
    if not old or p != old["period"] or at <= old["ts"] or c > old["clock"]:
        prev.pop("goal", None)
        return
    delta = tuple(x-y for x, y in zip(score, old["score"]))
    if delta == (0, 0):
        return
    first = prev.pop("goal", None)
    if delta not in ((1, 0), (0, 1)):
        return
    side = "home" if delta == (1, 0) else "away"
    prev["goal"] = dict(side=side, before=old, after=current)
    if first and first["side"] == side and c < first["after"]["clock"] and first["before"]["clock"]-c <= 120:
        return dict(side=side, before_first=first["before"], first_goal=first["after"],
                    before_second=old, second_goal=current)


def scan():
    frames, signals = {}, {}
    cutoff = dt(CUTOFF)
    for path in sorted(RAW.glob("*.jsonl")):
        if path.stem > CUTOFF[:10]:
            break
        with path.open("rb") as stream:
            for i, line in enumerate(stream, 1):
                if not line.endswith(b"\n"):
                    continue
                r = json.loads(line)
                at, event = r["ts"], r["event"]
                series = event.split("-", 1)[0]
                kind = SPORTS.get(series)
                if not kind or at >= cutoff:
                    continue
                ref = f"{path.name}:{i}"
                listings = [m for m in (r, r.get("other")) if m]
                if event in signals:
                    entry = signals[event]
                    qt = r.get("quote_ts")
                    if "quote_ts" not in entry and qt is not None and entry["signal_ts"] < qt <= at:
                        entry.update(quote_ts=qt, quote_row=ref, quote_record_ts=at,
                                     books={m["ticker"]: {k: m["quote"].get(k) for k in QUOTE[:-1]} for m in listings})
                    continue
                s = r["state"]
                prev = frames.setdefault(event, {})
                if s.get("status") != ("live" if kind == "tennis" else "inprogress") or s.get("live_data_delayed") is True:
                    prev.clear()
                    continue
                if kind == "tennis":
                    fact = tennis(s, prev, at, ref)
                elif kind == "football":
                    fact = football(s, at)
                else:
                    fact = hockey(s, prev, at, ref)
                if fact:
                    signals[event] = dict(kind=kind, event=event, series=series, signal_ts=at, signal_row=ref,
                                          date=datetime.fromtimestamp(at, CENTRAL).date().isoformat(), state=fact,
                                          listed={m["ticker"]: m.get("yes") for m in listings})
    return list(signals.values())


def identity(api, r):
    event, fact = r["event"], r["state"]
    key = {"tennis": "tennis_competitor", "football": "football_team", "hockey": "hockey_team"}[r["kind"]]
    if r["kind"] == "hockey":
        games = [m for m in api.pages("/milestones", "milestones", related_event_ticker=event, limit=100)
                 if (m.get("details") or {}).get("main_game_event_ticker") == event
                 and event in (m.get("primary_event_tickers") or [])]
        if len(games) != 1:
            return False
        m = games[0]
        teams = {s: m["details"].get(s+"_team_id") for s in ("home", "away")}
        r.update(milestone=m["id"], teams=teams)
        target = teams[fact["side"]]
        other = teams["away" if fact["side"] == "home" else "home"]
    else:
        target, other = fact["target"], fact["other_id"]
    data = api.get("/events/"+event, with_nested_markets="true")["event"]
    if data["event_ticker"] != event:
        raise ValueError(event)
    markets = [m for m in data["markets"] if m["event_ticker"] == event]
    def participant(m):
        return (m.get("custom_strike") or {}).get(key)
    if not target or not other or target == other or len(markets) != 2 or {participant(m) for m in markets} != {target, other}:
        return False
    market = next(m for m in markets if participant(m) == target)
    r.update(ticker=market["ticker"], target_id=target, market_created=market["created_time"],
             market_open=market["open_time"], market_close=market["close_time"])
    return market["ticker"] in r["listed"] and dt(market["created_time"]) <= r["signal_ts"]


def grade(api, r):
    mapped = identity(api, r)
    book = r.pop("books", {}).get(r.get("ticker"))
    r["selected_quote"] = book
    if not mapped:
        return "unverified participant or listing"
    if "quote_ts" not in r:
        return "no later quote"
    if r["quote_ts"]-r["signal_ts"] > 30:
        return "late"
    if not dt(r["market_open"]) <= r["quote_ts"] < dt(r["market_close"]):
        return "outside market hours"
    if book is None:
        return "selected market missing"
    try:
        bid, ask, bs, az = (Decimal(str(book[k])) for k in QUOTE[:-1])
        if all(v.is_finite() for v in (bid, ask, bs, az)) and 0 < bid < ask < 1 and bs > 0 and az >= 1:
            return "usable"
    except InvalidOperation:
        pass
    return "invalid book or insufficient size"


def main():
    signals = scan()
    print("Signals by sport", Counter(r["kind"] for r in signals), flush=True)
    api = Public(ROOT/"data/raw/additional-fact-coverage-20261209")
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for r, disposition in zip(signals, pool.map(lambda row: grade(api, row), signals)):
                r["disposition"] = disposition
    finally:
        api.client.close()
    header = dict(record="method", cutoff_exclusive_utc=CUTOFF, source="data/raw/live-games",
                  dates="America/Chicago at signal receipt", definitions=DEFINITIONS,
                  counts="First qualifying observation per event. Explicitly delayed or non-live states excluded.",
                  quote="First subsequently recorded same-event listing with signal_ts < quote_ts <= row.ts. Within 30s of signal and open hours, require 0 < YES bid < ask < 1, bid size > 0 and ask size >= 1. No later retries.",
                  identity="Signal participants verified from event market strike IDs, plus milestone home/away for hockey. Metadata retrieved retrospectively and markets required to exist by the signal. No outcomes or trade data used.",
                  rule_audit=["README.md", "paper/", "research/edge_forward/", "research/results/edge-forward/README.md",
                              "research/results/2026-12-08-pre-entry-fact-coverage.jsonl", "research/results/2026-12-09-unused-fact-coverage.jsonl"])
    result = [header]
    for kind in DEFINITIONS:
        group = [r for r in signals if r["kind"] == kind]
        priced = [r for r in group if r["disposition"] == "usable"]
        summary = dict(record="summary", kind=kind, distinct_events=len(group), signal_dates=len({r["date"] for r in group}),
                       usable_quotes=len(priced), quoted_dates=len({r["date"] for r in priced}),
                       dispositions=dict(Counter(r["disposition"] for r in group)), series=dict(Counter(r["series"] for r in group)))
        print(summary)
        result.append(summary)
    result.extend({"record": "event", **r} for r in sorted(signals, key=lambda x: (x["kind"], x["signal_ts"])))
    OUT.write_text("".join(json.dumps(row, allow_nan=False)+"\n" for row in result))


if __name__ == "__main__":
    main()
