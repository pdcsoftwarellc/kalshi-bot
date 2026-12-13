from datetime import UTC, datetime

from paper import candidate_trials as runner
from paper import forecast_trial, injury_trial


def ts(clock):
    return datetime.fromisoformat("2026-12-06T" + clock + "+00:00").timestamp()


def test_injury_uses_only_pre_news_book_and_one_eligible_game(tmp_path):
    w = injury_trial.Injury(None, None, tmp_path)
    key = "KXNBAPTS-26DEC05BOSDET"
    received = ts("00:00") - 3600
    tip = ts("00:30")
    roles = {
        "star": {"name": "Star", "minutes": 300, "points": 40},
        "mate": {"name": "Mate", "minutes": 200, "points": 39},
    }
    w.games[key] = {
        "tip": tip,
        "roster_at": received - 120,
        "teams": {"Pistons": {"games": list(range(10)), "players": roles}},
    }
    w.catalog = {"X": {"event": key, "name": "mate", "threshold": 25, "close": tip + 3600}}
    w.history["X"].extend(
        [{"bid": 46, "ask": 50, "received": received - 1}, {"bid": 80, "ask": 81, "received": received}]
    )
    old = {key: {"star": {"team": "Pistons", "name": "Star", "status": "Questionable", "clock": "07:30"}}}
    new = {key: {"star": dict(old[key]["star"], status="Out")}}
    state = {"events": {}}
    w.consider(state, old, new, set(), received, 42)
    assert state["events"][key]["teammate"] == "Mate"
    assert state["events"][key]["pre"]["ask"] == 50
    w.consider(state, old, new, set(), received + 1, 43)
    assert state["events"][key]["report"] == 42


def test_opposing_tape_after_sized_book_and_fair_value_settlement(monkeypatch):
    row = {"side": "no", "status": "depth", "day": "2026-12-06", "control": True, "ticker": "KX-TEST"}
    start = ts("13:00")
    runner.submit(row, 52, False, start, start + 60)
    clock = [start + 1]
    monkeypatch.setattr(runner.time, "time", lambda: clock[0])
    monkeypatch.setattr(
        runner, "book_batch", lambda *a: {"KX-TEST": {"received": clock[0], "ask": 52, "ask_size": 1}}
    )
    runner.advance(None, row)
    assert row["status"] == "depth"
    clock[0] += 2
    runner.advance(None, row)
    assert row["status"] == "tape"

    def trade(offset, px, side="yes", qty="1.00", block=False):
        at = datetime.fromtimestamp(start + offset, UTC).isoformat()
        return {
            "ticker": "KX-TEST",
            "trade_id": str(offset),
            "created_time": at,
            "count_fp": qty,
            "taker_side": side,
            "yes_price_dollars": str(1 - px / 100),
            "no_price_dollars": str(px / 100),
            "is_block_trade": block,
        }

    trades = [
        trade(2, 50),
        trade(4, 52),
        trade(5, 51, "no"),
        trade(6, 51, qty="0.50"),
        trade(7, 50, block=True),
        trade(8, 51),
        trade(60, 51),
    ]
    monkeypatch.setattr(runner, "window_trades", lambda *a: trades)
    monkeypatch.setattr(
        runner,
        "market_details",
        lambda *a: {
            "close_time": "2026-12-06T16:00:00Z",
            "settlement_ts": "2026-12-06T17:00:00Z",
            "settlement_value_dollars": "0.46",
        },
    )
    clock[0] = start + 121
    runner.advance(None, row)
    runner.advance(None, row)
    assert row["fill"]["trade_id"] == "8"
    assert (row["candidate"], row["control"], row["payout"], row["fee"]) == (False, True, 54, 2)


def test_weather_quotes_no_from_yes_bid_and_skips_stale_preparation(tmp_path, monkeypatch):
    at = ts("13:00")

    class API:
        def get(self, path, **kwargs):
            return {
                "candlesticks": [
                    {
                        "end_period_ts": at,
                        "yes_bid": {"close_dollars": "0.48"},
                        "yes_ask": {"close_dollars": "0.51"},
                    }
                ]
            }

    w = forecast_trial.Forecast(API(), None, tmp_path)
    w.prepared = {
        "day": "2026-12-06",
        "eligible": True,
        "control": False,
        "side": "no",
        "ticker": "KX-TEST",
        "status": "done",
        "outside": 59,
        "errors": 100,
        "close": at + 3600,
    }
    monkeypatch.setattr(
        forecast_trial,
        "book_batch",
        lambda *a: {"KX-TEST": {"received": at + 1, "bid": 49, "ask": 52, "ask_size": 1}},
    )
    monkeypatch.setattr(forecast_trial.time, "time", lambda: at + 1)
    s = {"events": {}}
    w.step(s, at + 1)
    r = s["events"]["2026-12-06"]
    assert (r["status"], r["cap"], r["candidate"], r["control"], r["expires"]) == (
        "depth",
        52,
        True,
        True,
        at + 60,
    )
    w.step(s, at + 86400 + 1)
    assert s["events"]["2026-12-07"]["reason"] == "preparation missed"


def test_weather_falls_back_to_direct_book_when_decision_candle_missing(tmp_path, monkeypatch):
    at = ts("13:00")

    class EmptyCandleAPI:
        def get(self, path, **kwargs):
            return {"candlesticks": []}

    w = forecast_trial.Forecast(EmptyCandleAPI(), None, tmp_path)
    w.prepared = {
        "day": "2026-12-06",
        "eligible": True,
        "control": False,
        "side": "no",
        "ticker": "KXHIGHNY-26DEC06-B51.5",
        "status": "done",
        "outside": 61,
        "errors": 100,
        "close": at + 3600,
    }
    monkeypatch.setattr(
        forecast_trial,
        "book_batch",
        lambda *a: {"KXHIGHNY-26DEC06-B51.5": {"received": at + 3.5, "bid": 32.0, "ask": 33.0, "ask_size": 39.04}},
    )
    monkeypatch.setattr(forecast_trial.time, "time", lambda: at + 3.5)
    s = {"events": {}}
    w.step(s, at + 3.5)
    r = s["events"]["2026-12-06"]
    assert (r["status"], r["quote_source"], r["yes_bid"], r["yes_ask"], r["cap"], r["candidate"]) == (
        "depth",
        "book",
        67.0,
        68.0,
        33.0,
        True,
    )
