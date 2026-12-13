"""Unit tests for paper/rain_monthly.py (KXRAIN*M monthly rain paper worker)."""
from datetime import datetime, timezone
import json

import httpx
import pytest

from paper import rain_monthly


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_book(yes_bid, yes_ask, yb_sz=15, ya_sz=20):
    no_bid = 100 - yes_ask
    return {
        "orderbook_fp": {
            "yes_dollars": [[f"{yes_bid / 100:.4f}", f"{yb_sz:.2f}"]],
            "no_dollars": [[f"{no_bid / 100:.4f}", f"{ya_sz:.2f}"]],
        }
    }


def make_market(ticker, open_ts, close_ts, event="KXRAINNYCM-26DEC", floor_strike=4.0, settlement_yes=None, settle_ts=None):
    m = {
        "ticker": ticker,
        "event_ticker": event,
        "open_time": iso(open_ts),
        "close_time": iso(close_ts),
        "floor_strike": floor_strike,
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
    def __init__(self, markets_by_series=None, books=None, trades=None, settled=None, historical=None):
        self.markets_by_series = dict(markets_by_series or {})
        self.books = dict(books or {})
        self.trades = dict(trades or {})
        self.settled = dict(settled or {})
        self.historical = dict(historical or {})
        self.calls = []

    def get(self, endpoint, **params):
        self.calls.append((endpoint, params))
        if endpoint == "/markets":
            ser = params["series_ticker"]
            return {"markets": list(self.markets_by_series.get(ser, [])), "cursor": ""}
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


def test_parse_helpers_and_tiers():
    assert rain_monthly.tier_of("KXRAINNYCM") == "core"
    assert rain_monthly.tier_of("KXRAINPHXM") == "shadow"
    assert rain_monthly.parse_target_ym("KXRAINNYCM-26DEC") == (2026, 12)
    assert rain_monthly.fill_delay_bucket(10.0) == "<=24h"
    assert rain_monthly.fill_delay_bucket(50.0) == "24h-72h"
    assert rain_monthly.fill_delay_bucket(120.0) == "72h-7d"
    assert rain_monthly.fill_delay_bucket(200.0) == "7d-14d"
    assert rain_monthly.fill_delay_bucket(400.0) == ">14d"


def test_nwp_and_iem_parsers_are_causal():
    now_ts = int(datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc).timestamp())
    om_payload = {
        "daily": {
            "time": [f"2026-12-0{d}" for d in range(4, 11)],
            "precipitation_sum_gfs_global": [25.4, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "precipitation_sum_ecmwf_ifs025": [12.7, 12.7, 0.0, 0.0, 0.0, 0.0, 0.0],
            "precipitation_sum_gem_global": [50.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        }
    }
    nwp = rain_monthly.parse_nwp_7d_inches(om_payload, now_ts)
    assert nwp["models_in"] == {"gfs_global": 1.0, "ecmwf_ifs025": 1.0, "gem_global": 2.0}
    assert nwp["nwp_7d_med_in"] == 1.0
    assert nwp["nwp_7d_mean_in"] == pytest.approx(1.333, abs=1e-3)

    cli_payload = {
        "results": [
            {"valid": "2026-12-01", "precip": "0.40", "product": "202612020600-KNYC"},
            {"valid": "2026-12-02", "precip": "T", "product": "202612030600-KNYC"},
            # Issued AFTER now_ts -> MUST be excluded (causal!)
            {"valid": "2026-12-04", "precip": "5.00", "product": "202612050600-KNYC"},
            # Wrong month -> excluded
            {"valid": "2026-11-30", "precip": "1.20", "product": "202612010600-KNYC"},
        ]
    }
    mtd = rain_monthly.parse_iem_mtd_inches(cli_payload, (2026, 12), now_ts)
    assert mtd == {"mtd_obs_in": 0.4, "mtd_obs_days": 2}


def test_full_lifecycle_entry_fill_markout_settle_and_late_flag(tmp_path, capsys):
    open_ts = int(datetime(2026, 12, 1, 14, 0, tzinfo=timezone.utc).timestamp())
    close_ts = int(datetime(2027, 1, 1, 14, 0, tzinfo=timezone.utc).timestamp())
    entry_ts = open_ts + rain_monthly.OPEN_DELAY_S

    # Also include a mid-month late-added strike (<20d left at entry)
    late_open = close_ts - 14 * 86400
    late_entry = late_open + rain_monthly.OPEN_DELAY_S

    m1 = make_market("KXRAINNYCM-26DEC-3", open_ts, close_ts, floor_strike=3.0)
    m2 = make_market("KXRAINNYCM-26DEC-5", open_ts, close_ts, floor_strike=5.0)
    m_late = make_market("KXRAINPHXM-26DEC-2", late_open, close_ts, event="KXRAINPHXM-26DEC", floor_strike=2.0)

    fill_ts = entry_ts + 48 * 3600  # 48h fill delay -> "24h-72h"
    api = FakeApi(
        markets_by_series={"KXRAINNYCM": [m1, m2], "KXRAINPHXM": [m_late]},
        books={
            "KXRAINNYCM-26DEC-3": make_book(58, 62),  # NO@38c, YES@58c
            "KXRAINNYCM-26DEC-5": make_book(26, 30),  # NO@70c, YES@26c
            "KXRAINPHXM-26DEC-2": make_book(36, 40),  # NO@60c, YES@36c
        },
        trades={
            "KXRAINNYCM-26DEC-3": [
                # Trade strictly through NO@38c (yes=63c -> no=37c < 38c)
                make_trade(fill_ts, 63, 2.0, taker_side="yes"),
            ],
            "KXRAINNYCM-26DEC-5": [
                # Only touch at NO@70c (yes=30c) -> NOT filled!
                make_trade(fill_ts, 30, 5.0, taker_side="yes"),
            ],
            "KXRAINPHXM-26DEC-2": [
                make_trade(late_entry + 3600, 41, 1.5, taker_side="yes"),
            ],
        },
        settled={
            "KXRAINNYCM-26DEC-3": make_market("KXRAINNYCM-26DEC-3", open_ts, close_ts, floor_strike=3.0, settlement_yes=0.0),
            "KXRAINNYCM-26DEC-5": make_market("KXRAINNYCM-26DEC-5", open_ts, close_ts, floor_strike=5.0, settlement_yes=0.0),
            "KXRAINPHXM-26DEC-2": make_market("KXRAINPHXM-26DEC-2", late_open, close_ts, event="KXRAINPHXM-26DEC", floor_strike=2.0, settlement_yes=1.0),
        },
    )

    fake_fc = {"nwp_7d_mean_in": 0.45, "mtd_obs_in": 0.10}
    trader = rain_monthly.MonthlyRainTrader(
        api,
        out=tmp_path,
        clock=lambda: entry_ts + 10,
        forecast_fn=lambda s, e, n: fake_fc,
        series=("KXRAINNYCM", "KXRAINPHXM"),
    )

    # 1. Step at entry_ts + 10s -> evaluates NYC initial strikes, waits for PHX late strike
    trader.step(entry_ts + 10)
    assert len(trader.state["orders"]) == 4
    nyc_no = [o for o in trader.state["orders"] if o["rule"] == "rainm_no"]
    assert {o["ticker"]: o["elig_rank_bucket"] for o in nyc_no} == {
        "KXRAINNYCM-26DEC-3": "lowest",
        "KXRAINNYCM-26DEC-5": "highest",
    }
    assert all(not o["is_late_added"] for o in nyc_no)
    assert all(o["forecast"] == fake_fc for o in nyc_no)

    # 2. Step after fill_ts -> m1 NO fills, m2 NO stays open (touch only)
    trader.step(fill_ts + 3700)
    o1 = [o for o in trader.state["orders"] if o["ticker"] == "KXRAINNYCM-26DEC-3" and o["rule"] == "rainm_no"][0]
    o2 = [o for o in trader.state["orders"] if o["ticker"] == "KXRAINNYCM-26DEC-5" and o["rule"] == "rainm_no"][0]
    assert o1["status"] == "filled"
    assert o1["fill_delay_bucket"] == "24h-72h"
    assert o2["status"] == "open"
    assert o2["size_at"] == 5.0 and o2["size_through"] == 0.0

    # 3. Step 25h after fill -> records 24h markout (YES moves to 50/54 => NO mid 48c vs entry 38c => +10.0c)
    api.books["KXRAINNYCM-26DEC-3"] = make_book(50, 54)
    trader.step(fill_ts + 25 * 3600)
    assert o1["post_fill_mid_24h"] == 10.0
    assert "post_fill_mid_72h" not in o1

    # 4. Step at late_entry + 10s -> PHX late-added strike is flagged is_late_added=True
    trader.step(late_entry + 10)
    phx_no = [o for o in trader.state["orders"] if o["ticker"] == "KXRAINPHXM-26DEC-2" and o["rule"] == "rainm_no"][0]
    assert phx_no["tier"] == "shadow"
    assert phx_no["is_late_added"] is True
    assert phx_no["elig_rank_bucket"] == "singleton"

    # 5. Step after close + 200s -> final tape + settlement
    trader.step(close_ts + 4000)
    assert o1["status"] == "settled" and o1["net"] == 62.0 and o1["net_s1"] == 61.0
    assert o2["status"] == "settled" and o2["net"] == 0.0 and o2.get("filled_at") is None
    assert phx_no["status"] == "settled" and phx_no["net"] == -60.0

    # 6. Verify report output & gate status
    rain_monthly.report(tmp_path)
    out = capsys.readouterr().out
    assert "Pre-Registered Gate (COLLECTING)" in out
    assert "Initial (>=20d left)" in out
    assert "Late-added (<20d)" in out


def test_gate_status_promote_and_kill():
    def mk(month, rule, price, net):
        return dict(tier="core", rule=rule, status="settled", target_month=month,
                    filled_at=1.0, price=price, net=net, net_s1=net - 1.0)

    # 6 months x 18 fills = 108 core fills, +15% NO ROI vs -10% YES ROI -> PROMOTE_ELIGIBLE
    orders = []
    for mo in ("2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"):
        for _ in range(18):
            orders.append(mk(mo, "rainm_no", 50.0, 7.5))
            orders.append(mk(mo, "rainm_yes_control", 50.0, -5.0))
    g = rain_monthly.gate_status(orders)
    assert g["decision"] == "PROMOTE_ELIGIBLE"
    assert g["settled_months"] == 6 and g["core_fills"] == 108

    # 4 months x 18 fills = 72 fills, -10% NO ROI -> EARLY_KILL
    bad = [mk(mo, "rainm_no", 50.0, -5.0) for mo in ("2026-01", "2026-02", "2026-03", "2026-04") for _ in range(18)]
    assert rain_monthly.gate_status(bad)["decision"] == "EARLY_KILL"
