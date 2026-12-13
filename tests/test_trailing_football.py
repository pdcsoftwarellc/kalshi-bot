import json
from datetime import UTC, datetime

import pytest

from paper import trailing_football as football


START = datetime(2026, 12, 9, 23, 59, 55, tzinfo=UTC).timestamp()
EVENT = "KXNFLGAME-26DEC09DALSEA"


def instant(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat()


def row(ts, event=EVENT, **state):
    game = dict(status="inprogress", quarter=4, clock="2:02", home_points=21, away_points=14,
                home_timeouts_remaining=2, away_timeouts_remaining=0)
    game.update(state)
    quote = dict(yes_bid_dollars="0.2000", yes_ask_dollars="0.2200", yes_bid_size_fp="1",
                 yes_ask_size_fp="1")
    return dict(ts=ts, quote_ts=ts - 0.5, event=event, start=instant(START),
                ticker=event + "-SEA", quote=dict(quote, yes_ask_dollars="0.8000"),
                other=dict(ticker=event + "-DAL", quote=quote), state=game)


def append(path, item):
    with path.open("a") as f:
        f.write(json.dumps(item) + "\n")


@pytest.mark.parametrize("changed", [
    {"quarter": 5}, {"clock": "0:00"}, {"clock": "15:01"}, {"clock": None}, {"away_points": 21},
    {"away_points": 12}, {"away_timeouts_remaining": 1}, {"home_timeouts_remaining": 0},
    {"away_timeouts_remaining": None}, {"status": "ended"}, {"live_data_delayed": True},
])
def test_rejects_ineligible_state(changed):
    assert football.trailing_side(row(START, **changed)["state"]) is None


@pytest.mark.parametrize("event", [EVENT, EVENT.replace("KXNFLGAME", "KXNCAAFGAME")])
def test_forward_recording_rotates_and_resumes_with_pinned_team(tmp_path, event):
    state = dict(started=START, games={})
    first, second = (tmp_path / name for name in ("2026-12-09.jsonl", "2026-12-10.jsonl"))
    append(first, row(START - 1, event))
    append(first, dict(row(START, event.replace("DALSEA", "AB")), start=instant(START - 10)))
    append(first, row(START, event, home_points=6, away_points=14, home_timeouts_remaining=0,
                      away_timeouts_remaining=1, clock="15:00"))
    assert football.step(state, tmp_path, None, START + 1)
    assert list(state["games"]) == [event]
    game = state["games"][event]
    assert game["signal_row"] == "2026-12-09.jsonl:3"
    assert game["legs"]["trailer"]["ticker"] == event + "-SEA"
    assert game["legs"]["trailer"]["status"] == "waiting"
    # A quote sampled before the signal cannot fill it, even when the score receipt is later.
    append(second, dict(row(START + 6, event), quote_ts=START))
    quote = row(START + 30.5, event)
    quote["other"]["quote"]["yes_ask_size_fp"] = "0.99"
    with second.open("a") as f:
        f.write(json.dumps(quote))
    assert football.step(state, tmp_path, None, START + 35)
    assert game["legs"]["trailer"]["status"] == "missing quote"
    resumed = json.loads(json.dumps(state))
    with second.open("a") as f:
        f.write("\n")
    assert football.step(resumed, tmp_path, None, START + 36)
    legs = resumed["games"][event]["legs"]
    assert legs["trailer"]["status"] == "paper open"
    assert legs["trailer"]["price"] == "0.8000"
    assert legs["trailer"]["contracts"] == 1
    assert legs["trailer"]["quote_row"] == "2026-12-10.jsonl:2"
    assert legs["leader"]["status"] == "unusable"
    append(second, row(START + 40, event))
    assert football.step(resumed, tmp_path, None, START + 40)
    assert legs["leader"]["status"] == "unusable"
    assert legs["trailer"]["quote_ts"] == START + 30
    assert not football.step(resumed, tmp_path, None, START + 41)


def test_first_late_quote_is_a_miss():
    game = {}
    football.observe(game, row(START), "signal")
    football.observe(game, row(START + 31), "late")
    football.observe(game, row(START + 40), "later")
    assert all(leg["status"] == "late" and leg["quote_row"] == "late" for leg in game["legs"].values())


def test_settles_once_from_exchange_cash_and_retries_public_lookup(tmp_path):
    path = tmp_path / "2026-12-09.jsonl"
    for ts in (START, START + 1):
        append(path, row(ts))
    state = dict(started=START, games={})
    football.step(state, tmp_path, None, START + 2)
    legs = state["games"][EVENT]["legs"]
    assert legs["trailer"]["cost"] == "0.2321"
    assert legs["leader"]["cost"] == "0.8112"

    class Markets:
        available = False

        def get(self, path):
            if not self.available:
                raise RuntimeError("temporary failure")
            ticker = path.removeprefix("/markets/")
            close = START + 10 if ticker == EVENT + "-DAL" else START
            return {"market": dict(ticker=ticker, status="finalized", open_time=instant(START - 86400),
                                   close_time=instant(close), settlement_ts=instant(START + 50),
                                   settlement_value_dollars="0.5000")}

    api = Markets()
    assert football.step(state, tmp_path, api, START + 302)
    assert legs["trailer"]["settlement_error"] == "temporary failure"
    api.available = True
    assert not football.step(state, tmp_path, api, START + 421)
    assert football.step(state, tmp_path, api, START + 422)
    assert legs["trailer"]["net"] == "0.2679"
    assert "settlement_error" not in legs["trailer"]
    assert legs["leader"]["status"] == "void outside trading hours"
    assert not football.step(state, tmp_path, api, START + 900)
