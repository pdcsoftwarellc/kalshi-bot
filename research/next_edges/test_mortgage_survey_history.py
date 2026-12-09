from datetime import date
from decimal import Decimal

from research.next_edges import mortgage_survey_history as replay


def test_strict_strike_and_selection_when_later_listed_market_is_closest():
    def market(ticker, strike, opens):
        return {
            "ticker": ticker,
            "floor_strike": strike,
            "strike_type": "greater",
            "open_time": opens,
            "close_time": "2026-11-05T17:00:00Z",
            "rules_primary": "Freddie Mac",
            "rules_secondary": "First published value",
        }

    opens = "2026-11-04T12:00:00Z"
    late = market("LATE", 7.25, "2026-11-04T15:00:01Z")
    high = market("HIGH", 7.30, opens)
    low = market("LOW", 7.20, opens)
    same = market("B", 7.20, opens)
    clock, _ = replay.clocks(date(2026, 11, 5))
    assert replay.pick([late, high, low, same], Decimal("7.25"), clock) is same
    assert replay.select_side(Decimal("7.20"), Decimal("7.20")) == "no"


def test_receipts_and_pinned_execution_denominators():
    replay.verify_sources(replay.OUT)
    summary = replay.read(replay.OUT / "summary.json")["all"]
    ledger = replay.read(replay.OUT / "event-ledger.json")
    assert len(ledger) == summary["clock_supported_weeks"] == 14
    assert sum(r["displayed_size"] is not None for r in ledger) == 0
    assert sum(r["candidate_quote_net_cents"] is not None for r in ledger) == 3
    row = next(r for r in ledger if r["day"] == "2026-11-19")
    assert row["control_arrival_ask_cents"] == 100 - row["arrival_yes_bid"]
    assert row["candidate_worse_quote_net_cents"] == 0
    assert "100c" in row["candidate_worse_quote_state"]
    assert all(
        r["candidate_quote_net_cents"] is None
        for r in ledger
        if "missing" in r["quote_coverage"]
    )
