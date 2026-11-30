from copy import deepcopy
from datetime import UTC, date, datetime

import pytest

from paper.road_underdog import EASTERN, RoadTrial, cheapest, report
from paper.trader import LIVE_RULES

DAY = date(2026, 11, 24)
TIP = int(datetime(2026, 11, 24, 18, tzinfo=EASTERN).timestamp())
EVENT = "KXNCAAMBGAME-26NOV24AAAZZZ"
HOME, AWAY = EVENT+"-AAA", EVENT+"-ZZZ"


def iso(at):
    return datetime.fromtimestamp(at, UTC).isoformat()


def fixture():
    def team(code, home):
        return dict(abbr=code, home=home, name=code, display=code, short=code, location=code)
    return dict(id="game1", date=iso(TIP), neutral=False, status="STATUS_SCHEDULED",
                teams=[team("ZZZ", False), team("AAA", True)])


def book(ticker, ask, side, size):
    levels = {side+"_dollars": [[str((ask-2)/100), "4"]],
              ("no" if side == "yes" else "yes")+"_dollars": [[str((100-ask)/100), str(size)]]}
    return dict(ticker=ticker, orderbook_fp=levels)


class PublicApi:
    def __init__(self):
        self.prices = (30, 32)
        self.sizes = (1, 10)
        self.bars = 10
        self.trades = []
        self.reads = []

    def get(self, path, **params):
        self.reads.append((path, params))
        if path == "/markets":
            return {"markets": [dict(event_ticker=EVENT, status="active", ticker=t, yes_sub_title=t[-3:])
                                for t in (AWAY, HOME)]}
        if path == "/markets/candlesticks":
            assert params["end_ts"] == TIP-600 and params["market_tickers"] == HOME
            bars = [dict(end_period_ts=TIP-600-60*i, yes_bid={"close_dollars": ".69"}, yes_ask={"close_dollars": ".71"})
                    for i in range(self.bars)]
            return {"markets": [dict(market_ticker=HOME, candlesticks=bars)]}
        if path == "/markets/orderbooks":
            assert params["tickers"] == [HOME, AWAY]
            return {"orderbooks": [book(t, p, s, n) for t, p, s, n in
                                   zip((HOME, AWAY), self.prices, ("no", "yes"), self.sizes)]}
        if path == "/markets/trades":
            return {"trades": self.trades}
        if path in ("/markets/"+AWAY, "/markets/"+HOME):
            return {"market": dict(status="finalized", settlement_ts=iso(TIP+7000), settlement_value_dollars="1")}
        raise AssertionError(path)


def worker(tmp_path):
    clock = [TIP-700]
    api, game = PublicApi(), fixture()
    def schedule(d):
        return [deepcopy(game)] if d == DAY else []
    def run():
        return RoadTrial(api, schedule, tmp_path, lambda: clock[0])
    t = run()
    t.step()
    return t, clock, api, game, run


def trade(seconds, side="yes", price=".29", size="1", block=False):
    return dict(trade_id=str(seconds), created_time=iso(TIP-540+seconds), taker_outcome_side=side,
                yes_price_dollars=price, no_price_dollars=str(1-float(price)), count_fp=size, is_block_trade=block)


def test_two_book_paper_entry_tape_and_settlement_survive_restart(tmp_path, capsys):
    t, clock, api, _, run = worker(tmp_path)
    clock[0] = TIP-600
    t.step()
    row = t.state["games"][EVENT]
    assert (row["team"], row["midpoint"], row["limit"]) == ("ZZZ", 30, 30)
    assert [b["side"] for b in row["initial"]["books"]] == ["no", "yes"]
    clock[0] = TIP-540
    api.prices = (30, 29)
    t.step()
    assert (row["route"], row["ask"], row["side"]) == (AWAY, 29, "yes")
    api.trades = [trade(1), trade(3, side="no"), trade(4, size=".99"), trade(5, block=True),
                  trade(6, price=".30"), trade(60), trade(9, price=".27")]
    t = run()
    clock[0] = TIP-410
    t.step()  # Refresh listings on restart.
    t.step()
    row = t.state["games"][EVENT]
    assert row["trade"]["id"] == "9"
    assert [p["ticker"] for path, p in api.reads if path == "/markets/trades"] == [AWAY]
    clock[0] = TIP+7200
    t.step()
    t.step()
    assert (row["status"], row["net"], row["fee"], row["quote_net"]) == ("done", 69, 2, 69)
    assert len(t.state["games"]) == 1 and "road_underdog" not in LIVE_RULES
    report(tmp_path)
    assert "net $+0.69" in capsys.readouterr().out


def test_missed_print_still_grades_the_quote_and_rotates_no_side(tmp_path):
    t, clock, api, _, _ = worker(tmp_path)
    clock[0] = TIP-600
    t.step()
    clock[0] = TIP-540
    t.step()
    row = t.state["games"][EVENT]
    assert (row["route"], row["side"]) == (HOME, "no")
    clock[0] = TIP-420
    t.step()
    clock[0] = TIP+7200
    t.step()
    t.step()
    assert row["trade"] is None and (row["net"], row["quote_net"]) == (0, -32)


@pytest.mark.parametrize("condition", ["neutral", "unknown venue", "started", "rescheduled", "thin", "cap", "late"])
def test_ineligible_confirmation_never_enters_tape(tmp_path, condition):
    t, clock, api, game, _ = worker(tmp_path)
    clock[0] = TIP-600
    t.step()
    clock[0] = TIP-540
    if condition == "neutral":
        game["neutral"] = True
    elif condition == "unknown venue":
        game["neutral"] = None
    elif condition == "started":
        game["status"] = "STATUS_IN_PROGRESS"
    elif condition == "rescheduled":
        game["date"] = iso(TIP+3600)
    elif condition == "thin":
        api.sizes = (.9, .9)
    elif condition == "cap":
        api.prices = (31, 32)
    else:
        clock[0] += 31
    t.step()
    row = t.state["games"][EVENT]
    assert row["status"] in ("miss", "coverage gap") and "route" not in row


def test_history_needs_ten_and_route_respects_band_and_size(tmp_path):
    t, clock, api, _, _ = worker(tmp_path)
    api.bars = 9
    clock[0] = TIP-600
    t.step()
    assert t.state["games"][EVENT]["reason"] == "insufficient history"
    b = dict(ticker=HOME, bid=23, ask=25, ask_size=1)
    assert cheapest([b], 25) == b
    assert cheapest([dict(b, ask=24.9), dict(b, ask=34.1), dict(b, ask_size=.9)], 35) is None
    assert cheapest([dict(b, ask=34)], 34)["ask"] == 34
