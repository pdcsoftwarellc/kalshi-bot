"""NHL regulation equalizer signals from time-stamped sports recordings."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

RAW = Path(__file__).resolve().parents[1] / "data/raw/live-games"
OPENS = datetime.fromisoformat("2026-12-09T01:20:00+00:00")
RULE = "nhl_two_goal_comeback"
ARMS = ("first_equalizer", "two_goal_comeback")
QUOTE_FIELDS = ("yes_bid_dollars", "yes_ask_dollars", "yes_bid_size_fp", "yes_ask_size_fp")


def team_ticker(row, side):
    if not row.get("other"):
        return None
    markets = (row["ticker"], row["other"]["ticker"])
    prefix = row["event"] + "-"
    if markets[0] == markets[1] or not all(m.startswith(prefix) for m in markets):
        return None
    teams = row["event"].split("-")[1][7:]
    for away, home in (markets, markets[::-1]):
        if away.removeprefix(prefix) + home.removeprefix(prefix) == teams:
            return home if side == "home" else away
    return None


def observe_quote(signal, row, ref):
    ts = row.get("quote_ts")
    if signal["status"] != "waiting" or ts is None or ts <= signal["signal_ts"]:
        return
    signal.update(quote_ts=ts, quote_row=ref)
    if ts - signal["signal_ts"] > 30:
        signal["status"] = "late"
        return
    market = next((m for m in (row, row.get("other")) if m and m["ticker"] == signal["ticker"]), None)
    if not market:
        signal["status"] = "market missing"
        return
    listing = {key: market["quote"].get(key) for key in QUOTE_FIELDS}
    signal["listing"] = listing
    try:
        bid, ask, bid_size, ask_size = (Decimal(str(v)) for v in listing.values())
        usable = (all(v.is_finite() for v in (bid, ask, bid_size, ask_size))
                  and 0 < bid < ask < 1 and bid_size > 0 and ask_size >= 1)
    except InvalidOperation:
        usable = False
    signal["status"] = "usable" if usable else "unusable"


def observe(game, row, ref):
    signals = game["signals"]
    for signal in signals.values():
        observe_quote(signal, row, ref)
    state = row["state"]
    if state.get("status") != "inprogress" or state.get("live_data_delayed") is True:
        return
    period = state.get("period")
    score = (state.get("home_points"), state.get("away_points"))
    if any(type(n) is not int or n < 0 for n in score):
        return
    if game["coverage"] == "awaiting opening score":
        game["coverage"] = "from opening score" if period == 1 and score == (0, 0) else "opening score missed"
    if game["coverage"] != "from opening score" or period not in (1, 2, 3):
        return
    history = game["score_history"]
    if history and history[-1]["score"] == score:
        return
    if history and any(now < prev for now, prev in zip(score, history[-1]["score"])):
        history.clear()
    history.append({"score": score, "ts": row["ts"], "row": ref})
    del history[:-3]
    if len(history) < 2 or score[0] != score[1] or score[0] == 0:
        return
    goals = score[0]
    for side, before, two_down in (
        ("home", (goals - 1, goals), (goals - 2, goals)),
        ("away", (goals, goals - 1), (goals, goals - 2)),
    ):
        if history[-2]["score"] != before:
            continue
        comeback = len(history) == 3 and history[0]["score"] == two_down
        for arm in (ARMS if comeback else ARMS[:1]):
            if arm not in signals:
                evidence = history[:] if arm == "two_goal_comeback" else history[-2:]
                signals[arm] = dict(signal_ts=row["ts"], team=side, ticker=team_ticker(row, side),
                                    score_path=evidence, status="waiting")


class Recording:
    """Read complete NHL rows once, in receipt order, including across UTC file rotation."""

    def __init__(self, opens=OPENS):
        self.opens = opens
        self.games = {}
        self.already_live = set()
        self.positions = {}
        self.through = None

    def read_file(self, path):
        changed = {}
        offset, index = self.positions.get(path, (0, 0))
        if not path.exists() or path.stat().st_size == offset:
            return changed
        with path.open("rb") as source:
            if source.seek(0, 2) < offset:
                raise ValueError(f"Recording truncated at {path}")
            source.seek(offset)
            for line in source:
                if not line.endswith(b"\n"):
                    break
                offset += len(line)
                index += 1
                if b'KXNHLGAME-' not in line:
                    continue
                row = json.loads(line)
                event = row["event"]
                if not event.startswith("KXNHLGAME-"):
                    continue
                ts = row["ts"]
                self.through = ts if self.through is None else max(self.through, ts)
                if ts < self.opens.timestamp():
                    if row["state"].get("status") == "inprogress":
                        self.already_live.add(event)
                    continue
                if event in self.already_live:
                    continue
                if event not in self.games:
                    if not row.get("start") or datetime.fromisoformat(row["start"]) < self.opens:
                        continue
                    self.games[event] = dict(scheduled_start=row["start"], coverage="awaiting opening score",
                                             signals={}, score_history=[])
                observe(self.games[event], row, f"{path.name}:{index}")
                changed[event] = row["state"]
        self.positions[path] = offset, index
        return changed


class ComebackFeed:
    def __init__(self, activated, raw=RAW):
        self.activated = activated
        self.raw = raw
        self.recording = Recording()
        self.consumed = set()

    def poll(self, now):
        # Yesterday's file can hold the opening score of a game crossing UTC midnight.
        today = datetime.fromtimestamp(now, UTC).date()
        changed = {}
        for day in (today - timedelta(days=1), today):
            if day >= OPENS.date():
                changed.update(self.recording.read_file(self.raw / f"{day}.jsonl"))

        for event, state in changed.items():
            signal = self.recording.games[event]["signals"].get("two_goal_comeback")
            if not signal or signal["status"] == "waiting" or event in self.consumed:
                continue
            self.consumed.add(event)
            if signal["status"] != "usable" or signal["signal_ts"] < self.activated:
                continue
            if not signal["signal_ts"] < signal["quote_ts"] <= now <= signal["signal_ts"] + 30:
                continue
            score = (state.get("home_points"), state.get("away_points"))
            if (state.get("status") == "inprogress" and state.get("period") in (1, 2, 3)
                    and state.get("live_data_delayed") is not True
                    and signal["score_path"][-1]["score"] == score):
                yield event, signal
