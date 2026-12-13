from datetime import datetime, timezone
import json

from paper.broker import BrokerError
from paper.mentions import LIVE_NO_RULES, Mentions, event_day, family, regular_non_sports, summary

T0 = datetime(2026, 12, 3, 12, tzinfo=timezone.utc).timestamp()


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class FakeApi:
    def __init__(self):
        self.markets, self.book, self.tape, self.settled = [], {}, [], {}

    def get(self, path, **params):
        if path == "/historical/cutoff":
            return {"trades_created_ts": iso(T0 - 86400)}
        if path == "/events/fee_changes":
            return {"event_fee_changes": []}
        if path == "/series/fee_changes":
            return {"series_fee_change_arr": []}
        if path.startswith("/series/"):
            return {"series": {"fee_type": "quadratic", "fee_multiplier": 1}}
        if path == "/series":
            return dict(series=[dict(ticker="KXEARNINGSMENTIONKR")])
        if path == "/markets":
            return dict(markets=self.markets)
        if path == "/markets/trades":
            return dict(trades=self.tape)
        if path.endswith("/orderbook"):
            return self.book
        return dict(market=self.settled)


def test_event_day_and_family():
    assert str(event_day("KXEARNINGSMENTIONKR-26DEC03")) == "2026-12-03"
    assert event_day("KXSOMETHING-NEXT") is None
    assert family("KXEARNINGSMENTIONKR-26DEC03-TARIFF") == "earnings calls"
    assert family("KXFEDMENTION-26DEC-VOLA") == "politicians and officials"


def test_mention_market_from_quote_to_settlement(tmp_path):
    ticker = "KXEARNINGSMENTIONKR-26DEC03-TARIFF"
    api = FakeApi()
    api.markets = [dict(ticker=ticker, event_ticker="KXEARNINGSMENTIONKR-26DEC03"),
                   dict(ticker="KXEARNINGSMENTIONKR-27MAR04-TARIFF", event_ticker="KXEARNINGSMENTIONKR-27MAR04")]
    api.book = dict(orderbook_fp=dict(yes_dollars=[["0.4000", "50"]], no_dollars=[["0.5200", "80"]]))   # 8c wide
    book = Mentions(api, tmp_path)
    book.step(T0)                                    # lists the series
    book.step(T0+4)                                  # lists its markets: only the one dated today is queued
    assert list(book.state["queue"]) == [ticker]
    book.step(T0+8)                                  # quotes it
    no, mirror = book.state["orders"]
    assert (no["rule"], no["side"], no["price"], mirror["rule"], mirror["side"], mirror["price"]) == \
        ("mention_no", "no", 53, "mention_mirror", "yes", 41)

    # A buyer lifts YES at 48c: that is NO at 52c, strictly below our 53c bid, so the NO bid fills. The mirror does not.
    api.tape = [dict(ticker=ticker, trade_id="id1", is_block_trade=False, taker_outcome_side="yes",
                     created_time=iso(T0+100), yes_price_dollars="0.4800", no_price_dollars="0.5200", count_fp="25")]
    api.settled = dict(status="finalized", settlement_value_dollars="0.0000", settlement_ts=iso(T0+1950), close_time=iso(T0+1800))
    book.step(T0+2000)                               # settlement check, which also reads the last prints
    assert (no["status"], no["net"], mirror["status"]) == ("settled", 47, "expired")
    table = summary(book.state["orders"])
    assert table["all non-sports | mention_no"]["fills"] == 1 and table["all non-sports | mention_mirror"]["fills"] == 0
    assert "non-sports, YES 20-80c | mention_no" in table and "non-sports, spread 10c+ | mention_no" not in table


def test_tight_or_one_sided_books_are_retried_then_dropped(tmp_path):
    ticker = "KXEARNINGSMENTIONKR-26DEC03-TARIFF"
    api = FakeApi()
    api.markets = [dict(ticker=ticker, event_ticker="KXEARNINGSMENTIONKR-26DEC03")]
    api.book = dict(orderbook_fp=dict(yes_dollars=[["0.4000", "50"]], no_dollars=[["0.5900", "80"]]))   # 1c wide
    book = Mentions(api, tmp_path)
    for i in range(3):
        book.step(T0+4*i)
    assert not book.state["orders"] and book.state["queue"][ticker]["looks"] == 1


def test_legacy_midpoint_reconstructed_from_each_sides_bid():
    rows = [
        dict(family="earnings calls", event="E", rule="mention_"+side, side=side,
             price=price, spread=8, status="open")
        for side, price in (("yes", 17), ("yes", 16), ("no", 77), ("no", 78))
    ]
    table = summary(rows)
    for side in ("no", "yes"):
        assert table[f"non-sports, YES 20-80c | mention_{side}"]["orders"] == 1


class FakeBroker:
    contracts, max_exposure, max_loss = 3, 4, 15
    rules = LIVE_NO_RULES

    def __init__(self):
        self.sent, self.filled = [], 0

    def buy(self, ticker, side, price, count, rest, post_only=False, client_order_id=None):
        self.sent.append((ticker, side, price, count, rest, post_only))
        return dict(order_id=f"o{len(self.sent)}", fill_count="0")

    def order(self, order_id):
        return dict(status="executed", filled=self.filled, remaining=0, cost=self.filled*.53, fees=0)


def test_live_sends_only_the_no_bid_within_the_limits(tmp_path):
    event = "KXEARNINGSMENTIONKR-26DEC03"
    api, broker = FakeApi(), FakeBroker()
    api.markets = [dict(ticker=f"{event}-{word}", event_ticker=event) for word in ("A", "B", "C")]
    api.book = dict(orderbook_fp=dict(yes_dollars=[["0.4000", "50"]], no_dollars=[["0.5200", "80"]]))
    book = Mentions(api, tmp_path, broker)
    for i in range(5):
        book.step(T0+4*i)
    # 3 contracts at 53c is $1.59 an order: two fit under the $4 limit, the third does not. The mirror is never sent.
    assert broker.sent == [(f"{event}-A", "no", 53, 3, True, True), (f"{event}-B", "no", 53, 3, True, True)]
    first = book.state["orders"][0]

    broker.filled = 3
    api.tape = [dict(ticker=first["ticker"], trade_id="id1", is_block_trade=False, taker_outcome_side="yes",
                     created_time=iso(T0+100), yes_price_dollars="0.4800", no_price_dollars="0.5200", count_fp="25")]
    api.settled = dict(status="finalized", settlement_value_dollars="0.0000", settlement_ts=iso(T0+1950), close_time=iso(T0+1800))
    book.step(T0+2000)
    assert first["status"] == "settled" and abs(first["live"]["pnl"]-(3-1.59)) < 1e-9


def test_live_skips_sports_broadcasts_and_extreme_prices(tmp_path):
    api, broker = FakeApi(), FakeBroker()
    api.markets = [dict(ticker="KXEARNINGSMENTIONKR-26DEC03-A", event_ticker="KXEARNINGSMENTIONKR-26DEC03")]
    api.book = dict(orderbook_fp=dict(yes_dollars=[["0.0500", "50"]], no_dollars=[["0.8800", "80"]]))   # YES near 8c
    book = Mentions(api, tmp_path, broker)
    for i in range(3):
        book.step(T0+4*i)
    assert len(book.state["orders"]) == 2 and not broker.sent


def test_netflix_and_reality_tv_markets_are_bid_whatever_their_date(tmp_path):
    ticker = "KXNETFLIXRANKSHOW-27JAN05-A"
    api, broker = FakeApi(), FakeBroker()
    api.markets = [dict(ticker=ticker, event_ticker="KXNETFLIXRANKSHOW-27JAN05")]
    api.book = dict(orderbook_fp=dict(yes_dollars=[["0.4000", "50"]], no_dollars=[["0.5200", "80"]]))
    book = Mentions(api, tmp_path, broker)
    for i in range(3):
        book.step(T0+4*i)
    assert [(o["rule"], o["family"]) for o in book.state["orders"]] == \
        [("wide_no", "Netflix charts"), ("wide_mirror", "Netflix charts")]
    assert len(broker.sent) == 1 and broker.sent[0][:2] == (ticker, "no")   # the NO bid is real, the mirror never
    assert family("KXSURVIVORELIMINATION-26DEC03-X") == "reality TV" and family("KXSURVIVORMENTION-26DEC03-X") != "reality TV"


def test_regular_only_uses_series_classification_and_real_event_cap(tmp_path):
    api, broker = FakeApi(), FakeBroker()
    broker.rules, broker.contracts, broker.max_exposure = ("mention_no",), 1, 25
    series = "KXEARNINGSMENTIONKR"
    event = series + "-26DEC03"
    api.book = dict(orderbook_fp=dict(yes_dollars=[["0.40", "50"]], no_dollars=[["0.52", "80"]]))
    book = Mentions(api, tmp_path, broker)
    book.step(T0)
    assert not regular_non_sports(dict(ticker="KXATPMENTION", tags=["Sports"]))
    assert not regular_non_sports(dict(ticker="KXGAMEDAYMENTION"))
    assert regular_non_sports(dict(ticker="KXBARRMENTION"))
    for ticker in ["KXATPMENTION-26DEC03-X", "KXNETFLIXRANKSHOW-26DEC03-X",
                   *(event+"-"+x for x in "ABCDEF")]:
        book.state["queue"][ticker] = dict(event=ticker.rsplit("-",1)[0], day="2026-12-03")
        book.quote(ticker, T0)
    assert len(book.state["orders"]) == 16
    assert broker.sent == [(event+"-"+x, "no", 53, 1, True, True) for x in "ABCDE"]


def test_live_mention_recovers_interrupted_post_without_submitting_again(tmp_path):
    api, broker = FakeApi(), FakeBroker()
    event = "KXEARNINGSMENTIONKR-26DEC03"
    ticker = event+"-A"
    api.markets = [dict(event_ticker=event, ticker=ticker)]
    api.book = dict(orderbook_fp=dict(yes_dollars=[["0.40", "50"]], no_dollars=[["0.52", "80"]]))
    ids = []
    def interrupted(*args, client_order_id, **kwargs):
        state = json.loads((tmp_path/"mentions.json").read_text())
        assert state["orders"][0]["live"]["pending_id"] == client_order_id
        assert len(state["orders"]) == 2 and ticker not in state["queue"] and ticker in state["done"]
        ids.append(client_order_id)
        raise BrokerError("response unavailable")
    broker.buy = interrupted
    book = Mentions(api, tmp_path, broker)
    for i in range(3):
        book.step(T0+4*i)
    resumed = Mentions(api, tmp_path, broker)
    broker.find_order = lambda t, key: {"order_id":"accepted"} if (t, key)==(ticker, ids[0]) else None
    pending = resumed.state["orders"][0]
    assert resumed.refresh(pending)
    resumed.send(pending)
    assert len(ids) == 1 and pending["live"]["order_id"] == "accepted"


def test_whole_contract_resting_evidence_restarts_and_cash(tmp_path):
    ticker = "KXEARNINGSMENTIONKR-26DEC03-A"
    api = FakeApi()
    api.markets = [dict(ticker=ticker, event_ticker=ticker.rsplit("-", 1)[0],
                        close_time=iso(T0+1000))]
    api.book = {"orderbook_fp": {"yes_dollars": [["0.40", "50"]], "no_dollars": [["0.52", "80"]]}}
    sim = Mentions(api, tmp_path)
    for tick in (T0, T0+4, T0+8):
        sim.step(tick)
    no, mirror = sim.state["orders"]

    def trade(key, delta, size, no_price=".5200", **changes):
        item = dict(trade_id=key, created_time=iso(no["placed"]+delta), ticker=ticker,
                    count_fp=size, yes_price_dollars=".4800", no_price_dollars=no_price,
                    taker_outcome_side="yes", is_block_trade=False)
        return item | changes

    api.tape = [trade("early", 1, "20"), trade("touch", 15, "10", ".5300"),
                trade("wrong", 15, "50", taker_outcome_side="no"),
                trade("block", 15, "10", is_block_trade=True),
                trade("fraction", 10, "0.50"), trade("fraction", 10, "0.50"),
                trade("late-fraction", 20, "0.12", ".5299")]
    # A legacy open-position file credited the first fractional print. Recover on its normal poll.
    no.update(status="filled", filled_at=T0+19, size_through=50, seen=T0+400)
    no.pop("fill_model")
    assert sim.fills(ticker, [no, mirror], T0+600)
    assert (no["status"], no["size_through"], no.get("filled_at")) == ("open", .62, None)
    sim.save()
    sim = Mentions(api, tmp_path)
    no, mirror = sim.state["orders"]
    api.tape.extend([trade("last", 20, ".38", ".5299"),
                     trade("after-close", 1001, "100"),
                     trade("close", 500, "1", created_time=iso(T0+1000))])
    api.settled = dict(status="finalized", settlement_value_dollars=".125",
                       settlement_ts=iso(T0+1100), close_time=iso(T0+1000))
    sim.settle(ticker, [no, mirror], T0+1200)
    assert no["status"] == "settled" and no["size_through"] == 1
    assert no["fill_trade_id"] == "late-fraction"  # deterministic tie ordering at the same UTC timestamp
    assert no["filled_at"] == datetime.fromisoformat(api.tape[-3]["created_time"]).timestamp()
    assert no["payout"] == .875 and no["net"] == 34.5
    assert mirror["status"] == "expired"


def test_ambiguous_tape_does_not_grade_a_miss(tmp_path):
    from paper import mention_execution

    api = FakeApi()
    sim = Mentions(api, tmp_path)
    t = "KXEARNINGSMENTIONKR-26DEC03-FOOD"
    o = {"event": t.rsplit("-", 1)[0], "ticker": t, "side": "no", "rule": "mention_no",
         "family": "earnings calls", "status": "open", "placed": T0, "price": 50,
         "fill_model": mention_execution.MODEL}
    api.settled = dict(status="finalized", settlement_value_dollars="0",
                       settlement_ts=iso(T0+200), close_time=iso(T0+190))
    api.tape = [dict(ticker=t, trade_id="unknown", created_time=iso(T0+10), no_price_dollars=".49",
                     count_fp="20", is_block_trade=False)]
    sim.settle(t, [o], T0+202)
    assert o["status"] == "open" and "aggressor" in o["paper_evidence_error"] and "net" not in o
    api.tape[0]["taker_side"] = "yes"
    sim.settle(t, [o], T0+204)
    assert o["status"] == "settled" and "paper_evidence_error" not in o


def test_same_trade_on_cutoff_and_across_pages_counts_once():
    from paper import mention_execution

    t = "TICKER"
    item = dict(ticker=t, trade_id="one", created_time=iso(T0+10), count_fp="0.62",
                no_price_dollars=".2299", taker_side="yes", is_block_trade=False)
    requests = []

    class Pages:
        def get(self, path, **params):
            requests.append((path, params.get("cursor")))
            return {"trades": [item], "cursor": "" if params.get("cursor") else "next"}

    tape = mention_execution.trade_window(Pages(), t, T0, T0+20, T0+10)
    assert len(requests) == 4 and len(tape) == 1
    volume, when, _ = mention_execution.supported_lot(tape, "no", 23, T0, T0+20)
    assert str(volume) == "0.62" and when is None


def test_maker_fee_uses_effective_override_and_whole_contract_rounding():
    from paper.mention_execution import maker_fee_cents

    terms = ({"fee_type": "quadratic", "fee_multiplier": 1}, [], [
        {"scheduled_ts": iso(T0-1), "fee_type_override": "quadratic_with_maker_fees", "fee_multiplier_override": 2},
        {"scheduled_ts": iso(T0+1), "fee_type_override": "quadratic"},
    ])
    assert maker_fee_cents(terms, T0, 23) == .62
    assert maker_fee_cents(terms, T0+2, 23) == 0


def test_actual_settled_loss_persists_when_paper_evidence_fails(tmp_path):
    from paper import mention_execution

    event = "KXEARNINGSMENTIONKR-26DEC03"
    broker = FakeBroker()
    broker.filled = 1

    class IncompleteApi(FakeApi):
        failure = ""

        def get(self, path, **params):
            if path == self.failure:
                raise RuntimeError("public response unavailable")
            return super().get(path, **params)

    for failure in ("/historical/cutoff", "/markets/trades", "/series/fee_changes", "invalid-close"):
        api = IncompleteApi()
        api.failure = failure
        sim = Mentions(api, tmp_path / failure.rsplit("/", 1)[-1], broker)
        o = {"id": 1, "ticker": event+"-FOOD", "side": "no", "rule": "mention_no", "event": event,
             "family": "earnings calls", "status": "open", "placed": T0, "price": 53,
             "fill_model": mention_execution.MODEL, "live": {"order_id": "known", "filled": 0}}
        sim.state["orders"] = [o]
        api.settled = dict(status="finalized", settlement_value_dollars="1", settlement_ts=iso(T0+100),
                           close_time="malformed" if failure == "invalid-close" else iso(T0+60))
        api.tape = [dict(ticker=o["ticker"], trade_id="one", created_time=iso(T0+10), no_price_dollars=".51",
                         count_fp="1", is_block_trade=False, taker_side="yes")]
        sim.settle(o["ticker"], [o], T0+200)
        assert o["live"]["pnl"] == -.53 and o["paper_evidence_error"]
        assert json.loads(sim.file.read_text())["orders"][0]["live"]["pnl"] == -.53
        assert (o["status"], o.get("net")) == ("filled" if failure.endswith("fee_changes") else "open", None)
        assert not broker.sent


def test_legacy_paper_only_resume_refreshes_regular_series_before_settling(tmp_path):
    api = FakeApi()
    sim = Mentions(api, tmp_path)
    sim.state["orders"] = [dict(ticker="KXEARNINGSMENTIONKR-26DEC03-A", event="KXEARNINGSMENTIONKR-26DEC03",
                                rule="mention_no", family="earnings calls", side="no", placed=T0,
                                status="filled", checked=0, polled=0, seen=T0, size_through=.5, price=53)]
    sim.save()
    sim = Mentions(api, tmp_path)
    sim.step(T0+2000)
    assert "KXEARNINGSMENTIONKR" in sim.state["non_sports_series"]
    assert sim.strict_mention(sim.state["orders"][0])
    assert sim.state["orders"][0]["checked"] == 0


def test_conflicting_aggressor_cannot_support_a_lot():
    import pytest
    from paper.mention_execution import supported_lot

    print_ = dict(created_time=iso(T0+3), trade_id="a", count_fp="10", no_price_dollars=".10",
                  is_block_trade=False, taker_side="yes", taker_outcome_side="yes", taker_book_side="bid")
    for disagree in ({"taker_side": "no"}, {"taker_book_side": "ask"}):
        with pytest.raises(ValueError, match="conflicting aggressor"):
            supported_lot([print_ | disagree], "no", 20, T0, T0+4)


def test_no_wide_skips_entertainment_discovery_and_wide_series(tmp_path):
    calls = []

    class RecordingApi(FakeApi):
        def get(self, path, **params):
            calls.append((path, params))
            if path == "/series" and params.get("category") == "Entertainment":
                return {"series": [{"ticker": "KXNETFLIXRANKTV"}]}
            return super().get(path, **params)

    api = RecordingApi()
    sim = Mentions(api, tmp_path, include_wide=False)
    sim.sweep(T0)
    assert not any(p == "/series" and pr.get("category") == "Entertainment" for p, pr in calls)
    assert "KXNETFLIXRANKTV" not in sim.state["series"]

    # Even if a legacy wide series was already stored in state, sweep skips polling it when include_wide=False.
    sim.state["series"] = ["KXNETFLIXRANKTV", "KXEARNINGSMENTIONKR"]
    sim.state["next"] = 0
    calls.clear()
    sim.sweep(T0 + 10)
    assert calls == []
    sim.sweep(T0 + 20)
    assert any(p == "/markets" and pr.get("series_ticker") == "KXEARNINGSMENTIONKR" for p, pr in calls)
