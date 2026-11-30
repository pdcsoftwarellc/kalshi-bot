from datetime import UTC, date, datetime

from paper.gasoline import GasolineTrial, event_at, opening


AT = opening(date(2026, 11, 22))
EVENT = event_at(AT)
TICKER = EVENT + "-3.6050"


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat()


def bar(at, bid, ask):
    return dict(end_period_ts=at, yes_bid={"close_dollars": bid}, yes_ask={"close_dollars": ask})


class PublicApi:
    def __init__(self):
        self.ask_size = "1.00"
        self.fresh = True
        self.book_reads = 0

    def get(self, path, **params):
        if path == "/markets":
            assert params["event_ticker"] == EVENT
            return {"markets": [dict(event_ticker=EVENT, ticker=TICKER, status="active", floor_strike=3.605,
                                     open_time=iso(AT - 3600), close_time=iso(AT + 36000))]}
        if path == "/markets/candlesticks":
            at = params["end_ts"]
            bars = [bar(at - 1800, ".60", ".64"), bar(at, ".53", ".57")]
            if not self.fresh:
                bars[-1]["end_period_ts"] -= 180
            return {"markets": [dict(market_ticker=TICKER, candlesticks=bars)]}
        if path.endswith("/orderbook"):
            self.book_reads += 1
            return {"orderbook_fp": {"yes_dollars": [[".53", self.ask_size]], "no_dollars": [[".43", "1"]]}}
        if path == "/markets/trades":
            return {"trades": [dict(created_time=iso(AT + offset), trade_id=str(offset), count_fp=size,
                                    taker_outcome_side="no", no_price_dollars=price, is_block_trade=block)
                               for offset, size, price, block in [(4, "1", ".46", False), (8, ".5", ".46", False),
                                                                  (9, "1", ".46", True), (10, "1", ".48", False),
                                                                  (21, "1", ".47", False), (300, "2", ".4", False)]]}
        if path == "/markets/" + TICKER:
            return {"market": dict(status="finalized", settlement_ts=iso(AT + 37000), settlement_value_dollars="0")}
        raise AssertionError(path)


def test_forward_signal_requires_depth_then_trade_after_receipt_and_settlement(tmp_path):
    now = [AT - 60]
    clock = lambda: now[0]
    api = PublicApi()
    trial = GasolineTrial(api, tmp_path, clock)
    now[0] = AT + 1
    trial.step()
    assert trial.state["days"][EVENT]["status"] == "book"
    trial = GasolineTrial(api, tmp_path, clock)
    now[0] = AT + 5
    trial.step()
    row = trial.state["days"][EVENT]
    assert row["legs"]["momentum"]["ask"] == 47
    assert row["legs"]["favorite"]["side"] == "yes"
    assert row["legs"]["momentum"]["received"] == AT + 5
    now[0] = AT + 360
    trial.step()
    assert row["legs"]["momentum"]["trade_id"] == "21"
    assert row["legs"]["favorite"]["status"] == "miss"
    now[0] = AT + 37000
    trial.step()
    assert row["legs"]["momentum"]["net"] == 51
    assert row["legs"]["momentum"]["stressed_net"] == 49
    assert row["status"] == "done"
    assert api.book_reads == 1
    assert trial.state["next_scan"] == opening(date(2026, 11, 23))


def test_thin_book_consumes_slot_and_stale_quote_never_selects(tmp_path):
    now = [AT - 5]
    api = PublicApi()
    api.fresh = False
    trial = GasolineTrial(api, tmp_path, lambda: now[0])
    now[0] = AT + 2
    trial.step()
    assert trial.state["next_scan"] == AT + 900
    api.fresh = True
    api.ask_size = ".99"
    now[0] = AT + 902
    trial.step()
    trial.step()
    row = trial.state["days"][EVENT]
    assert row["legs"]["momentum"]["reason"] == "price or depth unavailable"
    assert trial.state["next_scan"] > AT + 7200


def test_restart_never_backfills_a_decision_or_an_expired_book(tmp_path):
    now = [AT - 60]
    api = PublicApi()
    trial = GasolineTrial(api, tmp_path, lambda: now[0])
    now[0] = AT + 31
    trial.step()
    assert trial.state["days"][EVENT]["status"] == "coverage gap"
    now[0] = AT - 60
    folder = tmp_path / "another"
    trial = GasolineTrial(api, folder, lambda: now[0])
    now[0] = AT + 2
    trial.step()
    now[0] = AT + 300
    trial = GasolineTrial(api, folder, lambda: now[0])
    trial.step()
    assert api.book_reads == 0
    assert trial.state["days"][EVENT]["legs"]["momentum"]["reason"] == "book arrived late"
    assert trial.state["days"][EVENT]["status"] == "done"
