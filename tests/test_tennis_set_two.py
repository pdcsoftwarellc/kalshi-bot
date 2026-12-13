import json
from datetime import UTC, datetime

import pytest

from paper import tennis_set_two as trial

START = datetime(2026, 12, 9, 23, 59, 28, tzinfo=UTC).timestamp()
EVENT = "KXATPCHALLENGERMATCH-26DEC09AB"


def instant(seconds):
    return datetime.fromtimestamp(START+seconds, UTC).isoformat()


def recording(seconds, second=True, chances=(3, 2)):
    state = dict(status="live", completed_rounds=int(second), match_status="2nd_set" if second else "1st_set",
                 round_winners=["B"] if second else [])
    for i, (team, won, games, count) in enumerate(zip(("A", "B"), ("loser", "winner"), (4, 6), chances), 1):
        state[f"competitor{i}_id"] = team
        state[f"competitor{i}_current_round_score"] = 0
        state[f"competitor{i}_statistics"] = dict(total_breakpoints=count, breakpoints_won=i-1)
        state[f"competitor{i}_round_scores"] = ([dict(outcome=won, score=games), dict(outcome="ongoing", score=0)]
                                                if second else [dict(outcome="ongoing", score=games)])
    book_a = dict(zip(trial.QKEYS, (".59", ".61", "2", "1")))
    book_b = dict(zip(trial.QKEYS, (".38", ".40", "1", "2")))
    return dict(event=EVENT, ts=START+seconds, quote_ts=START+seconds-.25, start=instant(0), state=state,
                ticker=EVENT+"-B", quote=book_b, other=dict(ticker=EVENT+"-A", quote=book_a))


@pytest.mark.parametrize(("chances", "expected"), [((3,2), "break_chances"), ((2,2), "equal_or_fewer"),
                                                   ((1,2), "equal_or_fewer")])
def test_set_start_freezes_group_and_selects_market_favorite(chances, expected):
    match = {}
    for stamp, second, cur in ((0, False, chances), (60, True, chances), (70, True, (0, 4))):
        trial.observe(match, recording(stamp, second, cur), str(stamp))
    leg = match["signal"]
    assert leg["fact"] == expected and leg["signal_ts"] == START+60
    assert leg["ticker"] == EVENT+"-A" and leg["state"]["set_winner"] == "B"


@pytest.mark.parametrize("reason", ["old", "delayed", "gap", "points"])
def test_invalid_transition_never_enters(reason):
    g = {}
    trial.observe(g, recording(0, False), "first")
    if reason == "gap":
        gap = recording(1, False)
        gap["state"]["status"] = "suspended"
        trial.observe(g, gap, "gap")
    row = recording(61 if reason == "old" else 2)
    if reason == "delayed":
        row["state"]["live_data_delayed"] = True
    if reason == "points":
        row["state"]["competitor2_current_round_score"] = 15
    trial.observe(g, row, "second")
    assert "signal" not in g


@pytest.mark.parametrize("defect", ["tie", "size", "late", "missing"])
def test_books_are_taken_once(defect):
    match = {}
    trial.observe(match, recording(0, False), "first")
    trial.observe(match, recording(1), "signal")
    quote = recording(40 if defect == "late" else 3)
    if defect == "tie":
        quote["other"]["quote"] = quote["quote"]
    elif defect == "size":
        quote["quote"]["yes_ask_size_fp"] = ".99"
    elif defect == "missing":
        quote["other"] = None
    trial.observe(match, quote, "miss")
    trial.observe(match, recording(50), "better")
    assert match["signal"]["quote_row"] == "miss" and "ticker" not in match["signal"]


class Exchange:
    available = False
    final = False
    cut = {"trades_created_ts": instant(-86400)}

    def get(self, path, **params):
        if not self.available:
            raise RuntimeError("unavailable")
        if path.startswith("/series/"):
            assert path == "/series/KXATPCHALLENGERMATCH"
            return {"series": dict(fee_type="quadratic", fee_multiplier=1)}
        assert path == "/events/"+EVENT
        markets = [dict(ticker=EVENT+"-"+player, event_ticker=EVENT, custom_strike={"tennis_competitor": player},
                        created_time=instant(-3600), open_time=instant(-3000), close_time=instant(240),
                        status="finalized" if self.final else "active",
                        settlement_ts=instant(250) if self.final else None, settlement_value_dollars="1")
                   for player in ("B","A")]
        return {"event": dict(event_ticker=EVENT, markets=markets)}

    def pages(self, path, field, **params):
        if path.endswith("/fee_changes"):
            return []
        assert path == "/markets/trades" and params["ticker"] == EVENT+"-A"
        return [dict(ticker=EVENT+"-A", created_time=instant(46), trade_id="at-limit", count_fp="1",
                     taker_side="yes", is_block_trade=False, yes_price_dollars=".61")]


def test_worker_resumes_delayed_batch_retries_lookup_and_settles_once(tmp_path):
    file = tmp_path/"2026-12-09.jsonl"
    old_match = recording(0, False) | dict(event=EVENT+"OLD", start=instant(-20))
    file.write_text("".join(json.dumps(row)+"\n" for row in (old_match, recording(0,False), recording(1))))
    api = Exchange()
    state = dict(started=START, games={})
    trial.step(state, tmp_path, api, START+40)
    assert list(state["games"]) == [EVENT]
    assert state["games"][EVENT]["signal"]["status"] == "no timely quote"
    next_file = tmp_path/"2026-12-10.jsonl"
    quote = recording(32) | dict(quote_ts=START+31)
    next_file.write_text(json.dumps(quote))
    trial.step(state, tmp_path, api, START+47)
    assert "ticker" not in state["games"][EVENT]["signal"]
    state = json.loads(json.dumps(state))
    with next_file.open("a") as stream:
        stream.write("\n")
    trial.step(state, tmp_path, api, START+48)
    leg = state["games"][EVENT]["signal"]
    assert leg["ticker"] == EVENT+"-A" and "unavailable" in leg["lookup_error"]
    api.available = True
    trial.step(state, tmp_path, api, START+109)
    assert leg["status"] == "pending" and leg["result"]["tape"]["supported"]
    assert "lookup_error" not in leg and trial.totals([leg])["entries"] == 0
    api.final = True
    trial.step(state, tmp_path, api, START+300)
    assert leg["status"] == "settled" and trial.totals([leg])["net_usd"] == .3733
    assert not trial.step(state, tmp_path, api, START+600)
