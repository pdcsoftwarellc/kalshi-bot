"""Regression tests for archive price units and route arithmetic."""

from research.edge_search_120.a_source import bar_money, compact_bar
from research.edge_search_120.a_replay import active_quote


def test_bare_historical_dollar_string_agrees_with_current_api():
    assert bar_money({"close": "0.9800"}, "close") == 98
    assert bar_money({"close_dollars": "0.9800"}, "close") == 98
    assert bar_money({"close": 98}, "close") == 98
    assert bar_money({"close": None}, "close") is None


def test_active_minute_requires_trade_or_quote_motion():
    q = {
        "end_period_ts": 60,
        "yes_bid": {"close": "0.9700", "low": "0.9700", "high": "0.9700"},
        "yes_ask": {"close": "0.9800", "low": "0.9800", "high": "0.9800"},
        "volume": "0.00",
    }
    assert not active_quote(compact_bar(q))
    q["yes_bid"]["low"] = "0.9600"
    assert active_quote(compact_bar(q))
