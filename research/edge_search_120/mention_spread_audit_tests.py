"""Accounting regression tests for one-lot resting fills and complementary payouts."""

from decimal import Decimal

from research.edge_search_120.mention_spread_audit import allocate, leg, maker_fee


def trade(tid, at, aggressor="no", yes=38, qty="0.62", block=False):
    return {
        "id": tid,
        "ts": at,
        "side": aggressor,
        "yes": yes,
        "no": 100 - yes,
        "size": qty,
        "block": block,
    }


def test_strict_through_uses_own_clock_correct_side_and_cumulative_quantity():
    tape = [
        trade("arrival", 10, qty="2"),
        trade("same side", 11, "yes", qty="2"),
        trade("touch", 12, yes=39, qty="2"),
        trade("block", 13, block=True, qty="2"),
        trade("unknown block", 13.5, block=None, qty="2"),
        trade("one", 14, qty="0.50"),
        trade("two", 14.5, qty="0.12"),
        trade("expiry", 15, qty="10"),
    ]
    parts, filled = allocate(tape, "yes", 10, Decimal(39), 15)
    assert not filled
    assert [r["trade_id"] for r in parts] == ["one", "two"]
    assert sum(Decimal(r["allocated_qty"]) for r in parts) == Decimal("0.62")
    tape.append(trade("last", 14.75, qty="0.50"))
    parts, filled = allocate(tape, "yes", 10, Decimal(39), 15)
    assert filled
    assert parts[-1]["allocated_qty"] == "0.38"


def test_partial_settlement_and_fee_change_both_orders_receive_complements():
    market = {
        "close_time": "1970-01-01T00:01:40Z",
        "settlement_ts": "1970-01-01T00:02:00Z",
        "settlement_value_dollars": "0.2750",
    }
    source = {"yes": {"price": 39, "placed": 8}, "no": {"price": 59, "placed": 18}}
    fees = {
        "TEST": {
            "fee_type": "quadratic",
            "fee_multiplier": 1,
            "changes": [
                {
                    "scheduled_ts": "1970-01-01T00:00:00Z",
                    "fee_type": "quadratic",
                    "fee_multiplier": 1,
                },
                {
                    "scheduled_ts": "1970-01-01T00:00:20Z",
                    "fee_type": "quadratic_with_maker_fees",
                    "fee_multiplier": 1,
                },
            ],
        },
        "overrides": [],
    }
    tape = [
        trade("before_no_arrival", 19, "yes", yes=43, qty="1"),
        trade("yes_fill", 19.5, "no", yes=38, qty="1"),
        trade("no_fill", 21, "yes", yes=42, qty="1"),
    ]
    yes, parts = leg("TEST-MKT", source, "yes", market, tape, fees)
    no, parts2 = leg("TEST-MKT", source, "no", market, tape, fees)
    assert [p["trade_id"] for p in parts] == ["yes_fill"]
    assert [p["trade_id"] for p in parts2] == ["no_fill"]
    assert yes["payout"] == 27.5 and no["payout"] == 72.5
    assert yes["fee"] == 0 and no["fee"] == 0.43
    assert abs(yes["net"] + no["net"] - (100 - 39 - 59 - 0.43)) < 1e-9
    fees["overrides"] = [
        {
            "event_ticker": "TEST-MKT",
            "scheduled_ts": "1970-01-01T00:00:21Z",
            "fee_multiplier_override": 2,
        }
    ]
    assert maker_fee(fees, "TEST-MKT", 21, Decimal(59)) == Decimal("0.85")
