"""Unit tests for paper/rain.py (daily KXRAIN resting NO strategy)."""
from datetime import datetime, timezone
import json

import httpx
import pytest

from paper import rain
from paper.broker import BrokerError, OrderRejected


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_book(yes_bid, yes_ask, yb_sz=10, ya_sz=12):
    """Build a raw Kalshi /orderbook response with yes/no dollar bid levels."""
    no_bid = 100 - yes_ask
    return {
        "orderbook_fp": {
            "yes_dollars": [[f"{yes_bid / 100:.4f}", f"{yb_sz:.2f}"]],
            "no_dollars": [[f"{no_bid / 100:.4f}", f"{ya_sz:.2f}"]],
        }
    }


def make_market(ticker, close_ts, event="KXRAIN-26DEC11", exchange_index=0, settlement_yes=None, settle_ts=None):
    m = {
        "ticker": ticker,
        "event_ticker": event,
        "close_time": iso(close_ts),
        "exchange_index": exchange_index,
        "status": "open" if settlement_yes is None else "finalized",
    }
    if settlement_yes is not None:
        m["settlement_value_dollars"] = f"{settlement_yes:.4f}"
        m["settlement_ts"] = iso(settle_ts or (close_ts + 300))
    return m


def make_trade(ts, yes_cents, count=1.0, taker_side="yes", is_block=False):
    return {
        "created_time": iso(ts),
        "yes_price_dollars": f"{yes_cents / 100:.4f}",
        "no_price_dollars": f"{(100 - yes_cents) / 100:.4f}",
        "count_fp": f"{count:.2f}",
        "taker_side": taker_side,
        "is_block_trade": is_block,
    }


class FakeApi:
    def __init__(self, markets=None, books=None, trades=None, settled=None, historical=None):
        self.markets = list(markets or [])
        self.books = dict(books or {})
        self.trades = dict(trades or {})
        self.settled = dict(settled or {})
        self.historical = dict(historical or {})
        self.calls = []

    def get(self, endpoint, **params):
        self.calls.append((endpoint, params))
        if endpoint == "/markets":
            return {"markets": list(self.markets), "cursor": ""}
        if endpoint == "/markets/trades":
            return {"trades": list(self.trades.get(params["ticker"], [])), "cursor": ""}
        if endpoint.endswith("/orderbook"):
            ticker = endpoint.split("/")[2]
            return self.books[ticker]
        if endpoint.startswith("/markets/"):
            ticker = endpoint.split("/")[2]
            if ticker in self.settled:
                return {"market": self.settled[ticker]}
            req = httpx.Request("GET", f"https://example.test{endpoint}")
            resp = httpx.Response(404, request=req)
            raise httpx.HTTPStatusError("not found", request=req, response=resp)
        if endpoint.startswith("/historical/markets/"):
            ticker = endpoint.split("/")[3]
            return {"market": self.historical[ticker]}
        raise AssertionError(f"Unexpected endpoint: {endpoint}")


class FakeBroker:
    def __init__(self, contracts=1, max_exposure=15.0, max_loss=10.0, reject=False, unconfirmed=False):
        self.contracts = contracts
        self.max_exposure = max_exposure
        self.max_loss = max_loss
        self.reject = reject
        self.unconfirmed = unconfirmed
        self.sent = []
        self.orders_state = {}
        self.found = {}

    def buy(self, ticker, side, price, count, rest, post_only=False, client_order_id=None):
        self.sent.append(dict(ticker=ticker, side=side, price=price, count=count,
                              rest=rest, post_only=post_only, client_order_id=client_order_id))
        if self.reject:
            raise OrderRejected("post_only would cross")
        if self.unconfirmed:
            raise BrokerError("timeout")
        oid = f"oid-{len(self.sent)}"
        self.orders_state[oid] = dict(status="resting", filled=0.0, remaining=float(count), cost=0.0, fees=0.0)
        return {"order": {"order_id": oid}}

    def queue(self, order_id):
        return 7.0

    def order(self, order_id):
        return dict(self.orders_state[order_id])

    def find_order(self, ticker, client_order_id):
        return self.found.get(client_order_id)


def test_qualify_book_accepts_and_rejects():
    from paper import rules

    q = rain.qualify_book(rules.top(make_book(40, 46, 5, 8)))
    assert q is not None
    assert q["yes_bid"] == 40 and q["yes_ask"] == 46
    assert q["no_bid"] == 54 and q["no_ask"] == 60
    assert q["yes_mid"] == 43.0 and q["spread"] == 6

    # Reject spread > 10c
    assert rain.qualify_book(rules.top(make_book(30, 41))) is None
    # Reject yes_mid < 15c or > 85c
    assert rain.qualify_book(rules.top(make_book(10, 14))) is None
    assert rain.qualify_book(rules.top(make_book(86, 90))) is None
    # Boundary inclusive: mid=15c, spread=10c passes
    assert rain.qualify_book(rules.top(make_book(10, 20))) is not None
    # Reject missing/one-sided book
    assert rain.qualify_book({"yes": {"bid": 50, "ask": None}, "no": {"bid": None, "ask": 50}}) is None


def test_strict_through_enforces_opposite_aggressor_non_block_whole_lot():
    after = 1000.0
    until = 2000.0
    # Resting NO bid at 60c -> needs YES-aggressor prints with no_price < 60c (i.e. yes_price > 40c)
    trades = [
        make_trade(1000, 45, 5.0, taker_side="yes"),               # ignored: <= after
        make_trade(1100, 45, 5.0, taker_side="no"),                # ignored: same-side aggressor
        make_trade(1200, 45, 5.0, taker_side="yes", is_block=True),  # ignored: block trade
        make_trade(1300, 40, 10.0, taker_side="yes"),              # touch only (no_px == 60c)
        make_trade(1400, 41, 0.5, taker_side="yes"),               # fractional < 1.0
        make_trade(1500, 42, 0.5, taker_side="yes"),               # reaches 1.0 strictly through!
        make_trade(2000, 45, 5.0, taker_side="yes"),               # ignored: >= until
    ]
    res = rain.strict_through(trades, "no", 60, after, until)
    assert res["filled_at"] == 1500.0
    assert res["size_through"] == 1.0
    assert res["size_at"] == 10.0

    # If only 0.9 contracts print through, no fill!
    res2 = rain.strict_through([make_trade(1400, 41, 0.9, taker_side="yes")], "no", 60, after, until)
    assert res2["filled_at"] is None
    assert res2["size_through"] == 0.9


def test_window_lifecycle_and_restart_idempotency(tmp_path):
    close_ts = 1_800_000_000.0
    entry_ts = close_ts - rain.LEAD_SECONDS
    past_close = close_ts - 86400.0

    api = FakeApi(
        markets=[
            make_market("KXRAIN-26DEC10-MIA", past_close, event="KXRAIN-26DEC10"),
            make_market("KXRAIN-26DEC11-MIA", close_ts, event="KXRAIN-26DEC11"),
            make_market("KXRAIN-26DEC11-CLE", close_ts, event="KXRAIN-26DEC11"),
            make_market("KXRAIN-26DEC11-DEN", close_ts, event="KXRAIN-26DEC11"),
        ],
        books={
            "KXRAIN-26DEC11-MIA": make_book(35, 39),   # validated, passes
            "KXRAIN-26DEC11-CLE": make_book(50, 54),   # shadow, passes
            "KXRAIN-26DEC11-DEN": make_book(5, 8),     # validated, fails mid < 15c
        },
    )

    # 1. Before entry_ts: past market skipped as missed_window; upcoming markets wait.
    t = rain.RainTrader(api, out=tmp_path, clock=lambda: entry_ts - 120, forecast_fn=None)
    assert t.step(entry_ts - 120) is True
    assert t.state["skipped"]["KXRAIN-26DEC10-MIA"]["reason"] == "missed_window"
    assert len(t.state["orders"]) == 0

    # 2. Inside [entry_ts, entry_ts + ENTRY_GRACE]: reads orderbooks and creates pairs.
    assert t.step(entry_ts + 30) is True
    assert t.state["skipped"]["KXRAIN-26DEC11-DEN"]["reason"] == "unqualified_book"
    assert len(t.state["orders"]) == 4  # MIA (NO+YES_ctrl) + CLE (NO+YES_ctrl)
    by_key = {(o["ticker"], o["rule"]): o for o in t.state["orders"]}
    assert by_key[("KXRAIN-26DEC11-MIA", "rain_no")]["tier"] == "validated"
    assert by_key[("KXRAIN-26DEC11-MIA", "rain_no")]["price"] == 61
    assert by_key[("KXRAIN-26DEC11-MIA", "rain_yes_control")]["price"] == 35
    assert by_key[("KXRAIN-26DEC11-CLE", "rain_no")]["tier"] == "shadow"

    # 3. Restart from disk inside the same window: must not duplicate orders!
    t2 = rain.RainTrader(api, out=tmp_path, clock=lambda: entry_ts + 60, forecast_fn=None)
    assert t2.step(entry_ts + 60) is False
    assert len(t2.state["orders"]) == 4


def test_live_gating_only_validated_rain_no_and_respects_guards(tmp_path):
    close_ts = 1_800_000_000.0
    entry_ts = close_ts - rain.LEAD_SECONDS
    api = FakeApi(
        markets=[
            make_market("KXRAIN-26DEC11-MIA", close_ts),  # validated -> price 60c
            make_market("KXRAIN-26DEC11-NYC", close_ts),  # validated -> price 60c (exceeds $1.00 cap)
            make_market("KXRAIN-26DEC11-CLE", close_ts),  # shadow -> never live
        ],
        books={
            "KXRAIN-26DEC11-MIA": make_book(36, 40),
            "KXRAIN-26DEC11-NYC": make_book(36, 40),
            "KXRAIN-26DEC11-CLE": make_book(36, 40),
        },
    )
    broker = FakeBroker(contracts=1, max_exposure=1.00, max_loss=10.0)
    t = rain.RainTrader(api, out=tmp_path, broker=broker, clock=lambda: entry_ts + 5, forecast_fn=None)
    t.step(entry_ts + 5)

    # Sorted by ticker: CLE (shadow, skipped), MIA (validated, sent), NYC (validated, blocked by max_exposure)
    assert len(broker.sent) == 1
    sent = broker.sent[0]
    assert sent["ticker"] == "KXRAIN-26DEC11-MIA"
    assert sent["side"] == "no"
    assert sent["price"] == 60
    assert sent["rest"] is True and sent["post_only"] is True

    by_key = {(o["ticker"], o["rule"]): o for o in t.state["orders"]}
    assert by_key[("KXRAIN-26DEC11-MIA", "rain_no")]["live"]["queue_first"] == 7.0
    assert by_key[("KXRAIN-26DEC11-NYC", "rain_no")]["live_skip"] == "max_exposure"
    assert "live" not in by_key[("KXRAIN-26DEC11-CLE", "rain_no")]
    assert "live" not in by_key[("KXRAIN-26DEC11-MIA", "rain_yes_control")]

    # STOP file blocks live orders
    tmp2 = tmp_path / "stop_case"
    tmp2.mkdir()
    (tmp2 / "STOP").write_text("halt")
    broker2 = FakeBroker(contracts=1, max_exposure=50.0, max_loss=10.0)
    t_stop = rain.RainTrader(api, out=tmp2, broker=broker2, clock=lambda: entry_ts + 5, forecast_fn=None)
    t_stop.step(entry_ts + 5)
    assert len(broker2.sent) == 0
    mia = next(o for o in t_stop.state["orders"] if o["ticker"] == "KXRAIN-26DEC11-MIA" and o["rule"] == "rain_no")
    assert mia["live_skip"] == "stop_file"


def test_paper_fill_settlement_historical_fallback_and_report(tmp_path, capsys):
    close_ts = 1_800_000_000.0
    entry_ts = close_ts - rain.LEAD_SECONDS
    api = FakeApi(
        markets=[make_market("KXRAIN-26DEC11-MIA", close_ts)],
        books={"KXRAIN-26DEC11-MIA": make_book(36, 40)},  # NO bid 60c (ask 64c), YES bid 36c (ask 40c)
        trades={
            "KXRAIN-26DEC11-MIA": [
                # Trade through NO@60c (yes_price=42c => no_price=58c < 60c, taker_side="yes")
                make_trade(entry_ts + 100, 42, 2.0, taker_side="yes"),
            ]
        },
        # Place settled market only in /historical/markets to verify 404 fallback too!
        historical={"KXRAIN-26DEC11-MIA": make_market("KXRAIN-26DEC11-MIA", close_ts, settlement_yes=0.0, settle_ts=close_ts + 300)},
    )
    broker = FakeBroker(contracts=2, max_exposure=20.0, max_loss=10.0)
    t = rain.RainTrader(api, out=tmp_path, broker=broker, clock=lambda: entry_ts + 10, forecast_fn=None)
    t.step(entry_ts + 10)

    # Simulate exchange live fill on oid-1 (2 contracts @ $0.60, $0 maker fee)
    broker.orders_state["oid-1"] = dict(status="executed", filled=2.0, remaining=0.0, cost=1.20, fees=0.0)

    # Jump straight past close_ts + 120 (like a laptop waking up after close):
    # final tape poll must run BEFORE settlement grading in the same step!
    assert t.step(close_ts + 300) is True
    by_rule = {o["rule"]: o for o in t.state["orders"]}

    no_o = by_rule["rain_no"]
    assert no_o["status"] == "settled"
    assert no_o["filled_at"] == entry_ts + 100
    assert no_o["payout"] == 1.0
    assert no_o["net"] == pytest.approx(40.0)  # 100 - 60, 0% maker fee
    assert no_o["taker_net"] == pytest.approx(100.0 - 64.0 - rain.taker_fee_cents(64), abs=1e-3)
    assert no_o["live"]["pnl"] == pytest.approx(0.80)  # 2 * $1.00 - $1.20

    yes_o = by_rule["rain_yes_control"]
    assert yes_o["status"] == "settled"
    assert yes_o.get("filled_at") is None  # never traded through YES@36c
    assert yes_o["net"] == 0.0
    assert yes_o["taker_net"] == pytest.approx(-40.0 - rain.taker_fee_cents(40), abs=1e-3)

    # Verify report() renders cleanly with live + paper summary
    rain.report(tmp_path)
    out = capsys.readouterr().out
    assert "Tier: validated" in out
    assert "Live rain_no: 1 sent, 1 settled fills" in out


def test_daily_loss_stop_blocks_subsequent_live_orders(tmp_path):
    close_ts = 1_800_000_000.0
    entry_ts = close_ts - rain.LEAD_SECONDS
    # Seed ledger with a $10.50 settled live loss earlier on the same US Central calendar day
    ledger = tmp_path / rain.FILE
    ledger.write_text(json.dumps({
        "started": entry_ts - 3600,
        "handled": ["KXRAIN-26DEC10-DEN"],
        "skipped": {},
        "orders": [{
            "id": 1,
            "ticker": "KXRAIN-26DEC10-DEN",
            "rule": "rain_no",
            "tier": "validated",
            "side": "no",
            "price": 70,
            "status": "settled",
            "settled_at": entry_ts - 600,
            "live": {"filled": 15.0, "cost": 10.5, "fees": 0.0, "pnl": -10.5, "exchange_status": "executed"},
        }],
    }))
    api = FakeApi(
        markets=[make_market("KXRAIN-26DEC11-MIA", close_ts)],
        books={"KXRAIN-26DEC11-MIA": make_book(36, 40)},
    )
    broker = FakeBroker(contracts=1, max_exposure=50.0, max_loss=10.0)
    t = rain.RainTrader(api, out=tmp_path, broker=broker, clock=lambda: entry_ts + 5, forecast_fn=None)
    t.step(entry_ts + 5)
    assert len(broker.sent) == 0
    mia = next(o for o in t.state["orders"] if o["ticker"] == "KXRAIN-26DEC11-MIA" and o["rule"] == "rain_no")
    assert mia["live_skip"] == "max_loss"


def test_parse_forecast_window_and_fail_safe_logging(tmp_path, capsys):
    close_ts = datetime(2026, 12, 12, 5, 0, tzinfo=timezone.utc).timestamp()
    entry_ts = close_ts - rain.LEAD_SECONDS
    times = [
        datetime(2026, 12, 11, 5, 0, tzinfo=timezone.utc).timestamp() + 3600 * h
        for h in range(-2, 26)
    ]
    time_strs = [datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M") for ts in times]
    # Inside [Dec 11 05:00, Dec 12 05:00) there are 24 hours (indices 2..25).
    # Put 0.0 on HRRR, 0.5mm on NBM, 2.0mm on ECMWF, 0.1mm on GEM, 1.5mm on ICON (with spikes outside window ignored!)
    def mk_series(in_val, out_val=99.0):
        return [in_val if 2 <= i < 26 else out_val for i in range(len(time_strs))]

    payload = {
        "hourly": {
            "time": time_strs,
            "precipitation_ncep_nbm_conus": mk_series(0.5 / 24.0),
            "precipitation_gfs_hrrr": mk_series(0.0),
            "precipitation_ecmwf_ifs025": mk_series(2.0 / 24.0),
            "precipitation_gem_seamless": mk_series(0.1 / 24.0),
            "precipitation_icon_seamless": mk_series(1.5 / 24.0),
        }
    }
    fc = rain.parse_forecast_window(payload, close_ts, fetched_at=entry_ts)
    assert fc is not None
    assert fc["window_utc"] == ["2026-12-11T05:00", "2026-12-12T05:00"]
    assert fc["hrrr_mm"] == 0.0
    assert fc["nbm_mm"] == pytest.approx(0.5, abs=1e-2)
    assert fc["med_mm"] == pytest.approx(0.5, abs=1e-2)
    assert fc["n_wet_025"] == 3  # NBM (0.5), ICON (1.5), ECMWF (2.0)
    assert fc["n_wet_100"] == 2  # ICON (1.5), ECMWF (2.0)

    # 1. Trader attaches forecast to both orders and prints hrrr tag
    api = FakeApi(
        markets=[make_market("KXRAIN-26DEC11-MIA", close_ts)],
        books={"KXRAIN-26DEC11-MIA": make_book(36, 40)},
        trades={"KXRAIN-26DEC11-MIA": [make_trade(entry_ts + 100, 42, 2.0, taker_side="yes")]},
        settled={"KXRAIN-26DEC11-MIA": make_market("KXRAIN-26DEC11-MIA", close_ts, settlement_yes=0.0, settle_ts=close_ts + 300)},
    )
    t = rain.RainTrader(api, out=tmp_path, clock=lambda: entry_ts + 5, forecast_fn=lambda c, ct, n: fc)
    t.step(entry_ts + 5)
    assert all(o["forecast"]["hrrr_mm"] == 0.0 for o in t.state["orders"])
    t.step(close_ts + 300)
    rain.report(tmp_path)
    out = capsys.readouterr().out
    assert "Forecast Diagnostic" in out
    assert "HRRR <  0.254mm (dry)" in out

    # 2. Forecast failure NEVER blocks live order submission (falls back to base contracts)
    tmp2 = tmp_path / "fail_fc"
    tmp2.mkdir()
    broker = FakeBroker(contracts=1, max_exposure=15.0, max_loss=10.0)
    def boom(c, ct, n):
        raise httpx.ConnectTimeout("open-meteo down")
    t2 = rain.RainTrader(api, out=tmp2, broker=broker, clock=lambda: entry_ts + 5, forecast_fn=boom, dry_contracts=3)
    t2.step(entry_ts + 5)
    assert len(broker.sent) == 1
    assert broker.sent[0]["count"] == 1
    assert "forecast" not in t2.state["orders"][0]


def test_dry_contracts_conviction_sizing_and_exposure_check(tmp_path):
    close_ts = datetime(2026, 12, 12, 5, 0, tzinfo=timezone.utc).timestamp()
    entry_ts = close_ts - rain.LEAD_SECONDS
    api = FakeApi(
        markets=[
            make_market("KXRAIN-26DEC11-AUS", close_ts),  # dry HRRR -> 3 ct @ 60c = $1.80
            make_market("KXRAIN-26DEC11-HOU", close_ts),  # wet HRRR -> 1 ct @ 60c = $0.60
            make_market("KXRAIN-26DEC11-MIA", close_ts),  # dry HRRR -> 3 ct @ 60c = $1.80 (exceeds $3.00 cap!)
        ],
        books={
            "KXRAIN-26DEC11-AUS": make_book(36, 40),
            "KXRAIN-26DEC11-HOU": make_book(36, 40),
            "KXRAIN-26DEC11-MIA": make_book(36, 40),
        },
    )
    forecasts = {
        "AUS": {"hrrr_mm": 0.0, "n_wet_025": 1, "models_mm": {"gfs_hrrr": 0.0}},
        "HOU": {"hrrr_mm": 1.4, "n_wet_025": 5, "models_mm": {"gfs_hrrr": 1.4}},
        "MIA": {"hrrr_mm": 0.0, "n_wet_025": 0, "models_mm": {"gfs_hrrr": 0.0}},
    }
    broker = FakeBroker(contracts=1, max_exposure=3.00, max_loss=10.0)
    t = rain.RainTrader(
        api, out=tmp_path, broker=broker, clock=lambda: entry_ts + 5,
        forecast_fn=lambda c, ct, n: forecasts[c], dry_contracts=3,
    )
    t.step(entry_ts + 5)

    # Sorted by ticker: AUS (3ct, $1.80) sent, HOU (1ct, $0.60 -> total $2.40) sent, MIA (3ct, $1.80 -> $4.20 > $3.00) skipped!
    assert [(s["ticker"], s["count"]) for s in broker.sent] == [
        ("KXRAIN-26DEC11-AUS", 3),
        ("KXRAIN-26DEC11-HOU", 1),
    ]
    mia = next(o for o in t.state["orders"] if o["ticker"] == "KXRAIN-26DEC11-MIA" and o["rule"] == "rain_no")
    assert mia["live_skip"] == "max_exposure"


def test_queue_error_logged_without_blocking(tmp_path, capsys):
    close_ts = 1_765_500_000.0
    entry_ts = close_ts - rain.LEAD_SECONDS
    api = FakeApi(
        markets=[make_market("KXRAIN-26DEC11-MIA", close_ts)],
        books={"KXRAIN-26DEC11-MIA": make_book(36, 40)},
    )

    class QueueFailBroker(FakeBroker):
        def queue(self, order_id):
            raise BrokerError("GET /queue_position: HTTP 404 not found")

    broker = QueueFailBroker(contracts=1, max_exposure=15.0, max_loss=10.0)
    t = rain.RainTrader(api, out=tmp_path, broker=broker, clock=lambda: entry_ts + 5, forecast_fn=None)
    t.step(entry_ts + 5)
    no_order = [o for o in t.state["orders"] if o["rule"] == "rain_no"][0]
    assert no_order["live"]["order_id"] == "oid-1"
    assert "queue_first" not in no_order["live"]
    assert "HTTP 404" in no_order["live"]["queue_error"]
    assert "q_err=GET /queue_position: HTTP 404" in capsys.readouterr().out
