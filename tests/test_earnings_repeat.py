from datetime import date, datetime, timedelta, timezone

import pytest

from paper import earnings
from paper.mentions import Mentions
from tests.test_mentions import FakeApi, FakeBroker, T0, iso

EVENT = "KXEARNINGSMENTIONKR-26DEC03"
PRIOR = "KXEARNINGSMENTIONKR-26SEP03"


def close_data(prices):
    day = date(2025, 1, 2)
    rows = ["observation_date,SP500"]
    for price in prices:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        rows.append(f"{day},{price}")
        last = day
        day += timedelta(days=1)
    now = datetime(last.year, last.month, last.day, 18, tzinfo=timezone.utc).timestamp() + 86400
    return "\n".join(rows), now


def test_regime_confirmations_completed_data_and_staleness():
    prices = list(range(200, 420))
    for suffix, expected in [([], "clear"), ([100]*4, "clear"), ([100]*5, "bear"),
                             ([100]*5+[500]*4, "bear"), ([100]*5+[500]*5, "clear")]:
        data, now = close_data(prices + suffix)
        assert earnings.market_regime(data, now)["regime"] == expected
    assert earnings.market_regime(data, now + 5*86400)["regime"] == "unknown"
    assert earnings.market_regime(*close_data(prices[:199]))["regime"] == "unknown"
    data, now = close_data(prices+[100]*5)
    assert earnings.market_regime(data, now-86400)["regime"] == "clear"


def prior_market(term="Fresh Food", result="yes", key="FRESH", event=PRIOR, settled=T0-90*86400):
    return dict(event_ticker=event, ticker=f"{event}-{key}", yes_sub_title=term,
                status="finalized", settlement_ts=iso(settled),
                settlement_value_dollars="1.00" if result == "yes" else "0.00", result=result)


class TrialApi(FakeApi):
    def __init__(self):
        super().__init__()
        self.old = [prior_market()]
        self.markets = [dict(event_ticker=EVENT, ticker=EVENT+"-FRSH", yes_sub_title="  FRESH  Food ")]
        self.book = dict(orderbook_fp=dict(yes_dollars=[["0.40", "10"]], no_dollars=[["0.52", "10"]]))

    def get(self, path, **params):
        if path == "/historical/markets":
            return {"markets": self.old}
        return super().get(path, **params)


def test_prior_requires_exact_unique_term_and_known_result_on_immediate_call():
    api = TrialApi()
    api.old += [prior_market(key="COPY"), prior_market("Only old", event="KXEARNINGSMENTIONKR-26JUN03"),
                prior_market("Future settlement", key="LATE", settled=T0+60),
                prior_market("Elsewhere", event="KXEARNINGSMENTIONOTHER-26SEP04")]
    prior, terms = earnings.previous_call(api, EVENT, T0)
    assert prior == PRIOR and terms == {}


@pytest.mark.parametrize(("regime", "expected"), [("clear", "paper entry"), ("bear", "bear skip"), ("unknown", "index unavailable")])
def test_paper_selection_and_same_market_controls_survive_restart(tmp_path, monkeypatch, regime, expected):
    api, broker = TrialApi(), FakeBroker()
    book = Mentions(api, tmp_path, broker)
    monkeypatch.setattr(book.earnings, "regime", lambda now: {"regime": regime, "as_of": "2026-12-02"})
    for n in range(3):
        book.step(T0+n*4)
    no, yes = book.state["orders"]
    assert no["earnings_repeat"] == dict(prior=PRIOR, phrase="fresh food", side="yes", status=expected,
                                         regime=regime, as_of="2026-12-02")
    assert len(broker.sent) == 1 and broker.sent[0][1] == "no"
    book = Mentions(api, tmp_path, broker)
    api.tape = [dict(ticker=EVENT+"-FRSH", trade_id="id1", is_block_trade=False, taker_outcome_side="no",
                     created_time=iso(T0+100), yes_price_dollars="0.39", no_price_dollars="0.61", count_fp="10")]
    api.settled = dict(status="finalized", settlement_value_dollars="1", settlement_ts=iso(T0+500), close_time=iso(T0+450))
    book.step(T0+2000)
    summary = earnings.trial_summary(book.state["orders"])
    assert summary == {expected: dict(quoted=1, calls=1, finished=1, fills=1,
                                      repeat_cents=58, yes_cents=58, no_cents=0)}


def test_current_duplicates_skip_without_requesting_index(tmp_path):
    api = TrialApi()
    api.markets.append(dict(api.markets[0], ticker=EVENT+"-OTHER"))
    book = Mentions(api, tmp_path)
    for n in range(4):
        book.step(T0+n*4)
    assert earnings.trial_summary(book.state["orders"])["ambiguous phrase"]["quoted"] == 2


def test_unusable_index_skips_trial_but_preserves_both_controls(tmp_path, monkeypatch):
    monkeypatch.setattr(earnings, "fetch_closes", lambda: "observation_date,SP500\n2026-12-01,broken")
    book = Mentions(TrialApi(), tmp_path)
    for n in range(3):
        book.step(T0+n*4)
    orders = book.state["orders"]
    assert len(orders) == 2 and orders[0]["earnings_repeat"]["status"] == "index unavailable"
    assert earnings.trial_summary(orders)["index unavailable"]["finished"] == 0
    assert not earnings.trial_summary([dict(orders[0], earnings_repeat=None), orders[1]])


def test_earnings_trial_applies_its_original_flat_fee_once():
    common = dict(event=EVENT, ticker=EVENT+"-FOOD", status="settled", payout=1)
    rows = [common | dict(rule="mention_no", side="no", net=45.60, maker_fee_cents=.40,
                          earnings_repeat={"status": "paper entry", "side": "no"}),
            common | dict(rule="mention_mirror", side="yes", net=-52.30, maker_fee_cents=.30)]
    result = earnings.trial_summary(rows)["paper entry"]
    assert result["repeat_cents"] == result["no_cents"] == 45 and result["yes_cents"] == -53
