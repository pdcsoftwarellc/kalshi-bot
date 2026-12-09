import pytest

from research.next_edges import nba_routing_quotes as quotes


def basic_selection():
    game = "26NOV08XXXXX"
    return {
        game: {
            "status": "matched",
            "decision_ts": 1000,
            "arrival_ts": 1060,
            **{
                side: {
                    "ticker": series + "-" + game + "-201",
                    "event_ticker": series + "-" + game,
                    "settlement_ts": "2026-11-09T00:00:00Z",
                }
                for side, series in zip(("standard", "precise"), quotes.SERIES)
            },
        }
    }


class Fake:
    def __init__(self, entries):
        self.entries = entries
        self.idx = {"test": {"sha256": "abc"}}

    def get(self, route, params):
        return "test", {"markets": self.entries}


def test_duplicate_identity_and_minute_guards():
    s = basic_selection()
    t = next(iter(quotes.market_rows(s)))
    cut = {"market_settled_ts": "2026-10-09T00:00:00Z"}
    with pytest.raises(ValueError, match="unrequested"):
        quotes.prepare(Fake([{"market_ticker": "alien", "candlesticks": []}]), s, cut)
    record = [
        {
            "market_ticker": t,
            "candlesticks": [
                {"end_period_ts": 1000},
                {"end_period_ts": 1000, "volume_fp": "1.00"},
            ],
        }
    ]
    with pytest.raises(ValueError, match="conflicting repeated minute"):
        quotes.prepare(Fake(record), s, cut)


def test_missing_and_valid_zero_volume_are_distinct():
    s = basic_selection()
    t = next(iter(quotes.market_rows(s)))
    cut = {"market_settled_ts": "2026-10-09T00:00:00Z"}
    b = {
        "end_period_ts": 1000,
        "volume_fp": "0.00",
        "yes_bid": {
            "low_dollars": "0.20",
            "high_dollars": "0.21",
            "close_dollars": "0.21",
        },
        "yes_ask": {
            "low_dollars": "0.50",
            "high_dollars": "0.50",
            "close_dollars": "0.50",
        },
    }
    seen = quotes.prepare(Fake([{"market_ticker": t, "candlesticks": [b]}]), s, cut)[t]
    assert (
        seen["decision_active"] and seen["decision_status"] == "valid two-sided quote"
    )
    assert seen["arrival_active"] is None and seen["arrival_status"] == "missing minute"
    b["yes_bid"].update(high_dollars="0.20", close_dollars="0.20")
    assert quotes.active_quote(b) is False
    b["yes_bid"]["close_dollars"] = "0.55"
    assert quotes.status(b) == "invalid two-sided quote"


def test_event_fee_evidence_date_and_optional_override_fields():
    d, a = 1000, 1060
    series = {"changes": []}
    before = {"last_updated_ts": "1970-01-01T00:16:00Z"}
    after = {"last_updated_ts": "1970-01-01T00:17:00Z"}
    assert quotes.historical_fee_basis(before, d, a, None, series, [])[:2] == (
        True,
        "dated event metadata",
    )
    assert not quotes.historical_fee_basis(after, d, a, None, series, [])[0]
    assert not quotes.historical_fee_basis(
        {**before, "fee_multiplier_override": 0}, d, a, None, series, []
    )[0]
    assert quotes.historical_fee_basis(after, d, a, "1970-01-01T01:00:00Z", series, [])[
        :2
    ] == (True, "dated market waiver")
    assert not quotes.historical_fee_basis(
        before, d, a, None, {"changes": [{"scheduled_ts": "1970-01-01T02:00:00Z"}]}, []
    )[0]
