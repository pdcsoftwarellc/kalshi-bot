from copy import deepcopy
from datetime import UTC, datetime

import pytest

from paper import vocabulary as v
from tests.test_mentions import iso

EVENT = "KXEARNINGSMENTIONACME-26DEC03"
PRIOR = "KXEARNINGSMENTIONACME-26SEP03"
AT = int(datetime(2026, 12, 2, 20, tzinfo=UTC).timestamp())
SER = EVENT.split("-")[0]


class Api:
    """Five matched terms. The four NO words imply 2.6 mentions, the YES word 0.5."""

    def __init__(self):
        self.markets, self.old, self.quotes, self.books = [], [], {}, {}
        self.trades = []
        self.requests = []
        self.value = None
        for key, bid, ask, side in [
            ("A", 80, 90, "no"),
            ("B", 65, 75, "no"),
            ("C", 55, 65, "no"),
            ("D", 40, 50, "no"),
            ("E", 45, 55, "yes"),
        ]:
            self.markets.append(
                {
                    "event_ticker": EVENT,
                    "ticker": f"{EVENT}-{key}",
                    "yes_sub_title": key,
                    "open_time": iso(AT - 86400),
                    "close_time": iso(AT + 10 * v.HOUR),
                }
            )
            self.old.append(
                {
                    "event_ticker": PRIOR,
                    "ticker": f"{PRIOR}-{key}",
                    "yes_sub_title": key,
                    "settlement_ts": iso(AT - 4000),
                    "status": "finalized",
                    "result": side,
                    "settlement_value_dollars": str(int(side == "yes")),
                }
            )
            self.quotes[key] = (bid / 100, ask / 100)
            self.books[key] = {
                "yes_dollars": [[str(bid / 100), "20.5"]],
                "no_dollars": [[str(1 - ask / 100), "31"]],
            }

    def get(self, path, **p):
        self.requests.append((path, p))
        if path == "/series":
            return {"series": [{"ticker": SER}]}
        if path == "/historical/markets":
            return {"markets": self.old + [dict(self.old[0], event_ticker=SER + "-25DEC")]}
        if path == "/markets":
            return {"markets": self.markets}
        if path == "/markets/candlesticks":
            result = []
            for t in p["market_tickers"].split(","):
                bid, ask = self.quotes[t.split("-")[-1]]
                bar = {
                    "end_period_ts": AT,
                    "yes_bid": {"close_dollars": bid},
                    "yes_ask": {"close_dollars": ask},
                }
                # Later candles would change the signal and must be ignored.
                result.append(
                    {
                        "market_ticker": t,
                        "candlesticks": [
                            bar,
                            dict(bar, end_period_ts=AT + v.HOUR, yes_ask={"close_dollars": 1}),
                        ],
                    }
                )
            return {"markets": result}
        if path == "/markets/orderbooks":
            return {
                "orderbooks": [
                    {"ticker": t, "orderbook_fp": self.books[t.split("-")[-1]]} for t in p["tickers"]
                ]
            }
        if path == "/markets/trades":
            if "cursor" not in p:
                return {"trades": self.trades[:2], "cursor": "p2"}
            return {"trades": self.trades[2:]}
        if path.startswith("/markets/"):
            return {
                "market": {
                    "close_time": iso(AT + 5 * v.HOUR),
                    "status": "finalized" if self.value else "closed",
                    "settlement_ts": iso(AT + 7 * v.HOUR) if self.value else None,
                    "settlement_value_dollars": self.value,
                }
            }
        raise AssertionError(path)


def trade(when, price, side="yes", count="1", block=False, key="t"):
    return {
        "created_time": iso(when),
        "trade_id": key,
        "yes_price_dollars": str(1 - price / 100),
        "no_price_dollars": str(price / 100),
        "taker_side": side,
        "count_fp": count,
        "is_block_trade": block,
    }


def trial(tmp_path, api, clock, regime="clear"):
    runner = v.VocabularyTrial(api, tmp_path, lambda: clock[0])
    runner.guard.regime = lambda at: {"regime": regime, "as_of": "2026-12-01"}
    return runner


def test_discovery_causal_signal_paired_post_expiry_settlement_and_resume(tmp_path):
    api, clock = Api(), [AT - 86400]
    book = trial(tmp_path, api, clock)
    book.step()
    book.step()
    assert list(book.state["calls"]) == [EVENT]
    clock[0] = AT + 70
    book.step()
    call = book.state["calls"][EVENT]
    assert (call["status"], call["prior"], call["prior_count"], call["gap"]) == ("enrolled", PRIOR, 1, 2.1)
    rule, control = call["legs"].values()
    assert (rule["ticker"], rule["side"], rule["price"]) == (EVENT + "-A", "no", 11)
    old_control = deepcopy(control)
    book = trial(tmp_path, api, clock)
    call = book.state["calls"][EVENT]
    assert call["legs"]["control"] == old_control
    clock[0] = AT + v.HOUR + 3
    book.step()
    assert sum(path == "/markets/orderbooks" for path, _ in api.requests) == 1
    rule = call["legs"]["rule"]
    assert (rule["status"], rule["book"]["ask_size"]) == ("posted", 20.5)
    placed, end = clock[0], rule["expires"]
    api.trades = [
        trade(placed + 1, 9),
        trade(placed + 3, 11),
        trade(placed + 4, 10, "no"),
        trade(placed + 5, 10, count=".99"),
        trade(placed + 6, 10, block=True),
        trade(end, 8),
        trade(placed + 10, 9, key="valid"),
        trade(placed + 8, 10, key="earliest"),
    ]
    clock[0] = end + 70
    while book.job(clock[0]) and book.job(clock[0])[1] in ("rule", "control"):
        book.step()
    assert rule["status"] == "filled" and rule["trade_id"] == "earliest"
    clock[0] += 2 * v.HOUR
    book = trial(tmp_path, api, clock)
    api.value = "0.00"
    while book.job(clock[0]) and book.job(clock[0])[1] in ("rule", "control"):
        book.step()
    result = v.report(tmp_path)
    assert result["enrolled"] == result["finished"] == 1
    assert result["rule"] == {"fills": 1, "misses": 0, "net_cents": 88.0}


@pytest.mark.parametrize("regime", ["bear", "unknown"])
def test_guard_excludes_call_from_target(tmp_path, regime):
    api, clock = Api(), [AT + 61]
    book = trial(tmp_path, api, clock, regime)
    call = {"decision": AT, "status": "scheduled"}
    book.state["calls"][EVENT] = call
    book.step()
    assert call["status"] == ("bear skip" if regime == "bear" else "index unavailable")
    assert not v.summary(book.state)["enrolled"]


def test_exact_threshold_and_unique_quoted_words(tmp_path):
    api = Api()
    # Exactly four absent terms totaling 1.50. Input order must not break ties.
    api.quotes.update(A=(0.35, 0.45), B=(0.35, 0.45), C=(0.33, 0.37), D=(0.33, 0.37), E=(0.24, 0.25))
    book = trial(tmp_path, api, [AT])
    sample = v.freeze(api, book.guard, EVENT, {"decision": AT})
    assert sample["gap"] == 1.5 and sample["legs"]["rule"]["phrase"] == "a"
    api.quotes["D"] = (0.32, 0.37)
    assert v.freeze(api, book.guard, EVENT, {"decision": AT})["status"] == "below threshold"
    api.markets.append(dict(api.markets[1], ticker=EVENT + "-COPY"))
    assert v.freeze(api, book.guard, EVENT, {"decision": AT})["status"] == "insufficient quotes"


def test_missed_windows_and_marketable_orders_score_zero(tmp_path):
    api = Api()
    book = trial(tmp_path, api, [AT + v.HOUR + 1])
    book.state["calls"][EVENT] = {"decision": AT, "status": "scheduled"}
    book.step()
    assert book.state["calls"][EVENT]["status"] == "missed decision window"
    for offset, reason in [(10, "would cross"), (v.POST_WINDOW, "missed posting window")]:
        sample = v.freeze(api, book.guard, EVENT, {"decision": AT})
        sample["decision"] = AT
        api.books["A"]["yes_dollars"] = [["0.90", "10"]]  # NO ask 10c versus frozen bid of 11c
        v.post(api, sample, lambda offset=offset: AT + v.HOUR + offset)
        assert sample["legs"]["rule"]["reason"] == reason
        assert sample["legs"]["rule"]["net"] == 0


def test_closed_market_and_postdeadline_trade_do_not_fill():
    api = Api()
    leg = {
        "ticker": EVENT + "-A",
        "price": 11,
        "side": "no",
        "placed": AT + v.HOUR,
        "expires": AT + 4 * v.HOUR,
        "status": "posted",
    }
    api.trades = [trade(leg["expires"] + 1, 9), trade(leg["placed"] + 2, 11)]
    v.grade(api, leg, AT + 5 * v.HOUR)
    assert leg["status"] == "unfilled" and leg["net"] == 0


def test_30th_call_finalizes_once_counts_misses(tmp_path):
    api, clock = Api(), [AT + 6 * v.HOUR]
    book = trial(tmp_path, api, clock)
    for i in range(v.TARGET):
        book.state["calls"][f"{SER}{i}-26DEC03"] = {
            "status": "enrolled",
            "decision": AT,
            "legs": {"rule": {"status": "unfilled", "net": 0}, "control": {"status": "unfilled", "net": 0}},
        }
    last = book.state["calls"][f"{SER}29-26DEC03"]
    last["legs"]["rule"] = {
        "ticker": EVENT + "-A",
        "side": "no",
        "status": "filled",
        "price": 11,
        "expires": AT + 4 * v.HOUR,
    }
    book.state["calls"][EVENT] = {"status": "scheduled", "decision": AT}
    api.value = "0.00"
    book.step()
    final = book.state["final_score"]
    assert final["enrolled"] == final["finished"] == 30
    assert final["rule"]["net_cents"] == 88 and final["control"]["misses"] == 30
    assert len(final["paired_ci_cents_per_call"]) == 2
    assert trial(tmp_path, api, clock).job(clock[0]) is None


def test_daily_discovery_refreshes_even_if_a_previous_series_kept_failing(tmp_path):
    clock = [AT - 10]
    book = trial(tmp_path, Api(), clock)
    book.step()
    assert book.state["next_scan"] == AT
    book.state["series_left"] = ["unavailable"]
    clock[0] = AT
    assert book.job(AT) == ("", "catalog")
    book.step()
    assert book.job(AT) == (SER, "scan")
    book.step()
    assert book.state["calls"][EVENT]["status"] == "scheduled"


def test_receive_time_and_early_close_bound_the_fill_window(tmp_path):
    class EarlyClose(Api):
        def get(self, path, **p):
            if path == f"/markets/{EVENT}-A":
                return {"market": {"close_time": iso(AT + 2 * v.HOUR), "status": "active"}}
            return super().get(path, **p)

    api = EarlyClose()
    call = v.freeze(api, trial(tmp_path, api, [AT]).guard, EVENT, {"decision": AT})
    call["decision"] = AT
    times = iter((AT + v.HOUR + 290, AT + v.HOUR + 301))
    v.post(api, call, lambda: next(times))
    assert call["legs"]["rule"]["reason"] == "missed posting window"
    leg = dict(call["legs"]["rule"], status="posted", placed=AT + v.HOUR)
    api.trades = [trade(AT + 2 * v.HOUR, 2)]
    v.grade(api, leg, AT + 5 * v.HOUR)
    assert leg["status"] == "unfilled" and leg["net"] == 0


def test_archived_fill_window_is_recoverable():
    class History(Api):
        def get(self, path, **p):
            if path == "/historical/cutoff":
                return {"trades_created_ts": iso(AT + 3 * v.HOUR)}
            if path == "/historical/trades":
                return {"trades": [trade(AT + v.HOUR + 5, 9, key="archived")]}
            return super().get(path, **p)

    api = History()
    api.value = "0.00"
    leg = {
        "ticker": EVENT + "-A",
        "price": 11,
        "side": "no",
        "placed": AT + v.HOUR,
        "expires": AT + 4 * v.HOUR,
        "status": "posted",
    }
    v.grade(api, leg, AT + 100 * 86400)
    assert leg["trade_id"] == "archived" and leg["net"] == 88
