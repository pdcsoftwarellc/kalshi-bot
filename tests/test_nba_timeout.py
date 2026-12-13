import json
from datetime import UTC, datetime

import pytest

from paper import nba_timeout as nba

START = datetime(2026, 12, 9, 19, tzinfo=UTC).timestamp()
EVENT = "KXNBAGAME-26DEC09AB"


def instant(seconds):
    return datetime.fromtimestamp(START+seconds, UTC).isoformat()


def row(seconds, timeout=True, home=101, away=99, quote_delay=0.5):
    state = dict(status="inprogress", period_type="quarter", period=4, period_remaining_time="2:12",
                 last_event_created_ts=START+seconds-1, last_event_is_timeout=timeout,
                 home_points=home, away_points=away)
    book = dict(zip(nba.QKEYS, ("0.59", "0.60", "2", "1")))
    return dict(ts=START+seconds, quote_ts=START+seconds-quote_delay, event=EVENT, start=instant(0),
                state=state, ticker=EVENT+"-B", quote=book, other=dict(ticker=EVENT+"-A", quote=book.copy()))


@pytest.mark.parametrize("extra", [
    {"last_event_is_timeout": None}, {"period": 5}, {"period_remaining_time": "00:00"},
    {"last_event_created_ts": START-31}, {"last_event_created_ts": START+1}, {"home_points": 103},
    {"home_points": 99}, {"live_data_delayed": True},
])
def test_signal_requires_explicit_fresh_close_q4_state(extra):
    assert nba.nba_close_leader(row(0)["state"] | extra, START) is None


class PublicGame:
    cut = {"trades_created_ts": instant(-86400)}
    available = False
    final = False

    def market(self, team):
        return dict(ticker=EVENT+"-"+team, event_ticker=EVENT, custom_strike={"basketball_team": team},
                    created_time=instant(-3600), open_time=instant(-3000), close_time=instant(240),
                    status="finalized" if self.final else "active", settlement_ts=instant(250) if self.final else None,
                    settlement_value_dollars="1" if team == "A" else "0")

    def get(self, path, **params):
        if path == "/events/"+EVENT:
            return {"event": {"event_ticker": EVENT, "markets": [self.market("B"), self.market("A")]}}
        if path == "/series/KXNBAGAME":
            return {"series": {"fee_type": "quadratic", "fee_multiplier": 1}}
        if path.startswith("/markets/"):
            return {"market": self.market(path[-1])}
        raise ValueError(path)

    def pages(self, path, field, **params):
        if path == "/milestones":
            if not self.available:
                raise RuntimeError("temporary read error")
            return [dict(id="game", primary_event_tickers=[EVENT], details=dict(
                main_game_event_ticker=EVENT, home_team_id="A", away_team_id="B"))]
        if path in ("/series/fee_changes", "/events/fee_changes"):
            return []
        assert path == "/markets/trades"
        ticker = params["ticker"]
        start = 3.5 if ticker.endswith("-B") else 1.5
        prints = [(0, "10", "yes"), (1, ".4", "yes"), (15, ".6", "yes"), (16, "2", "yes"), (1, "10", "no")]
        if ticker.endswith("-B"):
            prints.pop(2)
        return [dict(ticker=ticker, created_time=instant(start+offset), trade_id=str(i),
                     count_fp=size, taker_side=side, is_block_trade=False, yes_price_dollars=".60")
                for i, (offset, size, side) in enumerate(prints)]


def test_worker_preserves_both_signals_and_first_quote_across_retries_and_restart(tmp_path):
    path = tmp_path/"2026-12-09.jsonl"
    old = row(0) | {"event": EVENT+"OLD", "start": instant(-1)}
    rows = [old, row(0), row(1, quote_delay=1), row(2, timeout=False, home=99, away=100),
            row(4, home=102, away=99)]
    path.write_text("".join(json.dumps(r)+"\n" for r in rows))
    state = dict(started=START, games={})
    api = PublicGame()
    assert nba.step(state, tmp_path, api, START+20)
    assert list(state["games"]) == [EVENT]
    state = json.loads(json.dumps(state))
    legs = state["games"][EVENT]["legs"]
    assert [legs[a]["signal_row"].split(":")[1] for a in nba.ARMS] == ["2", "4"]
    assert [legs[a]["quote_ts"]-START for a in nba.ARMS] == [1.5, 3.5]
    assert all("temporary read error" in l["lookup_error"] for l in legs.values())
    api.available = True
    assert nba.step(state, tmp_path, api, START+80)
    assert all(l["status"] == "pending" and "lookup_error" not in l for l in legs.values())
    assert [legs[a]["ticker"] for a in nba.ARMS] == [EVENT+"-A", EVENT+"-B"]
    assert legs["timeout"]["result"]["tape"]["supported"]
    assert not legs["ordinary"]["result"]["tape"]["supported"]
    api.final = True
    assert nba.step(state, tmp_path, api, START+300)
    assert nba.totals([legs["timeout"]], True)["net_usd"] == .3832
    assert nba.totals([legs["ordinary"]], False)["net_usd"] == -.6168
    assert nba.totals([legs["ordinary"]], True)["entries"] == 0
    assert not nba.step(state, tmp_path, api, START+500)


def test_first_late_or_unusable_book_cannot_be_replaced():
    for delay, expected in ((30, "quoted"), (30.01, "late")):
        game = {}
        nba.observe(game, row(0), "signal")
        quote = row(delay, quote_delay=0)
        quote["other"]["quote"]["yes_ask_size_fp"] = "0.99"
        nba.observe(game, quote, "first")
        nba.observe(game, row(40), "later")
        leg = game["legs"]["timeout"]
        assert leg["status"] == expected and leg["quote_row"] == "first"
        if expected == "quoted":
            api = PublicGame()
            api.available = True
            nba.check_leg(api, EVENT, game, leg, START+100)
            assert leg["status"] == "invalid book"
