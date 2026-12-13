import json
from datetime import UTC, datetime

import pytest

from paper import nhl
from paper.trader import Trader, budget_of, live_size
from tests.test_paper import FakeApi, FakeBroker


START = nhl.OPENS.timestamp() + 60
EVENT = "KXNHLGAME-26DEC08AAABBB"


def observation(seconds, score, *, quote_age=0.2, ask_size="1.25", status="inprogress"):
    ts = START + seconds
    quote = dict(yes_bid_dollars="0.4200", yes_ask_dollars="0.4350",
                 yes_bid_size_fp="2.00", yes_ask_size_fp=ask_size)
    return dict(event=EVENT, ts=ts, quote_ts=ts-quote_age, ticker=EVENT+"-AAA", quote=quote,
                other=dict(ticker=EVENT+"-BBB", quote=quote),
                start=datetime.fromtimestamp(START, UTC).isoformat(),
                state=dict(status=status, period=1, home_points=score[0], away_points=score[1]))


def append(raw, *rows):
    with (raw / "2026-12-09.jsonl").open("a") as output:
        for row in rows:
            output.write(json.dumps(row)+"\n")


def setup_trader(raw, clock, monkeypatch):
    monkeypatch.setattr("paper.trader.time.time", lambda: START+clock[0])
    broker = FakeBroker()
    broker.rules = (nhl.RULE,)
    trader = Trader(FakeApi(), raw / "ledger", broker)
    trader.hockey.raw = raw
    return trader, broker


def test_selected_comeback_uses_later_exact_ask_once_across_restart(tmp_path, monkeypatch):
    clock = [0]
    trader, broker = setup_trader(tmp_path, clock, monkeypatch)
    append(tmp_path, observation(0, (0, 0)), observation(5, (0, 1)), observation(10, (1, 1)),
           observation(15, (1, 1)))
    clock[0] = 16
    trader.watch(0)
    assert not broker.sent
    append(tmp_path, observation(20, (1, 3)), observation(30, (2, 3)), observation(45, (3, 3)))
    clock[0] = 46
    trader.watch(0)
    assert not broker.sent

    append(tmp_path, observation(60, (3, 3)))
    clock[0] = 61
    trader.watch(0)
    assert broker.sent == [(EVENT+"-BBB", "yes", 43.5, 1, False)]
    order, = trader.state["orders"]
    assert order["live"]["filled"] == 1
    assert order["quote_ts"] > order["signal_ts"]
    assert order["score_path"][-1]["score"] == (3, 3)
    assert trader.exposure("trial") == pytest.approx(.435)

    again = Trader(FakeApi(), trader.out, broker)
    again.hockey.raw = tmp_path
    append(tmp_path, observation(65, (3, 3)))
    clock[0] = 66
    again.watch(0)
    assert len(broker.sent) == len(again.state["orders"]) == 1


@pytest.mark.parametrize("reason", ["stale", "changed score", "late quote", "small ask", "opening missed",
                                    "STOP", "budget", "old signal", "delayed", "ended"])
def test_ineligible_comeback_never_posts(tmp_path, monkeypatch, reason):
    clock = [0]
    trader, broker = setup_trader(tmp_path, clock, monkeypatch)
    if reason != "opening missed":
        append(tmp_path, observation(0, (0, 0)))
    append(tmp_path, observation(5, (0, 2)), observation(10, (1, 2)), observation(15, (2, 2)))
    price = observation(46 if reason == "late quote" else 25, (2, 3) if reason == "changed score" else (2, 2),
                        ask_size=".99" if reason == "small ask" else "2")
    if reason == "delayed":
        price["state"]["live_data_delayed"] = True
    if reason == "ended":
        price["state"]["status"] = "ended"
    append(tmp_path, price)
    if reason == "STOP":
        (trader.out / "STOP").touch()
    if reason == "budget":
        broker.max_trial = .43
    if reason == "old signal":
        trader.hockey = nhl.ComebackFeed(START+16, tmp_path)
    clock[0] = 48 if reason in ("stale", "late quote") else 26
    trader.watch(0)
    assert not broker.sent


def test_nhl_is_opt_in_and_trial_size_capped(tmp_path):
    broker = FakeBroker()
    broker.sizes = {nhl.RULE: 50}
    assert Trader(FakeApi(), tmp_path, broker).hockey is None
    assert live_size(broker, nhl.RULE) == 1
    assert budget_of(nhl.RULE) == "trial"


def test_nhl_refreshes_ioc_limit_from_direct_book(tmp_path, monkeypatch):
    clock = [0]
    trader, broker = setup_trader(tmp_path, clock, monkeypatch)
    trader.api.books[EVENT + "-BBB"] = {
        "orderbook_fp": {
            "yes_dollars": [["0.5400", "10.00"]],
            "no_dollars": [["0.4400", "25.00"]],
        }
    }
    append(tmp_path, observation(0, (0, 0)), observation(5, (0, 2)), observation(10, (1, 2)),
           observation(15, (2, 2)), observation(25, (2, 2)))
    clock[0] = 26
    trader.watch(0)
    assert broker.sent == [(EVENT + "-BBB", "yes", 56.0, 1, False)]
    order, = trader.state["orders"]
    assert order["quote_source"] == "book"
    assert order["listing_price"] == 43.5
    assert order["size"] == 25.0
