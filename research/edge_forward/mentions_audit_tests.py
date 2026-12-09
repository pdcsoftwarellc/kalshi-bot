"""Focused regression checks for the historical quantity and settlement reconciliation."""

from copy import deepcopy
from decimal import Decimal as D

import pytest

from research.edge_forward.mentions_audit import assess, epoch, maker_fee, prior, unique


def fill(id, at, price="0.2999", qty="1", side="yes", block=False):
    return {
        "trade_id": id,
        "created_time": at,
        "no_price_dollars": price,
        "yes_price_dollars": format(1 - D(price), "f") if price is not None else None,
        "count_fp": qty,
        "taker_side": side,
        "taker_outcome_side": side,
        "is_block_trade": block,
    }


FEES = {
    "S": {"changes": [], "fee_type": "quadratic", "fee_multiplier": "1"},
    "overrides": [],
}
ORDER = {
    "id": 1,
    "ticker": "S-E-T",
    "event": "S-E",
    "day": "2026-11-23",
    "side": "no",
    "cap_rank": None,
    "capped": False,
    "price": 30,
    "placed": 0,
    "filled_at": 5,
    "polled": 75,
    "seen": 99,
    "status": "settled",
    "net": 70,
    "size_through": 1,
    "live": None,
}


def window(trades, end=100, settlement="0.1234", settled=100):
    return {
        "start": "0",
        "end": str(end),
        "status": "complete",
        "market": {
            "close_time": 100,
            "settlement_ts": settled,
            "settlement_value_dollars": settlement,
        },
        "trades": trades,
    }


def test_fractional_support_and_execution_boundaries():
    tr = [
        fill("early", 1),
        fill("at-arrival", 2),
        fill("same", 3, side="no"),
        fill("block", 4, block=True),
        fill("legacy-first", 5, ".29", ".20", side="no"),
        fill("touch", 6, ".30", "20"),
        fill("part", 7, qty="0.60"),
        fill("finish", 8, qty="0.50"),
        fill("at-close", 100),
        fill("late", 101),
    ]
    r, a = assess(ORDER, window(tr + [tr[7]]), FEES, D(100))
    assert r["strict_lots"] == D("1.10") and r["support_id"] == "finish"
    assert [(x["trade_id"], x["allocated_lots"]) for x in a] == [
        ("part", D(".60")),
        ("finish", D(".40")),
    ]
    assert r["whole_net"] == D("57.66") and r["opposite_at_bid_lots"] == 20
    assert r["whole_minus_saved_seconds"] == 3 and r["strict_lots_by_saved_fill"] == 0
    assert r["legacy_replayed_first"] == 5


def test_missing_scope_and_metadata():
    r, _ = assess(ORDER, window([], end=50), FEES, D(50))
    assert r["status"] == "working at cutoff" and r["whole_net"] is None
    r, _ = assess(ORDER, window([]), FEES, D(101))
    assert r["status"] == "expired unfilled" and r["whole_net"] == 0
    r, _ = assess(ORDER, window([fill("m", 8, side=None)]), FEES, D(101))
    assert r["status"] == "missing evidence"
    r, _ = assess(ORDER, window([fill("m", 8, block=None)]), FEES, D(101))
    assert r["status"] == "missing evidence"
    r, _ = assess(ORDER, window([fill("m", 8)], settled=101), FEES, D(100))
    assert r["status"] == "supported awaiting settlement"
    r, _ = assess(ORDER, window([fill("m", 8)]), {}, D(100))
    assert r["whole_fee_cents"] is None and r["whole_net"] is None
    w = {"market": None, "status": "missing_market", "trades": []}
    r, _ = assess(ORDER, w, FEES, D(101))
    assert r["status"] == "missing evidence" and r["strict_lots"] is None


def test_legacy_tail_does_not_complete_contract_and_ties_use_id():
    tr = [fill("c", 8, qty=".66"), fill("a", 8, qty=".2"), fill("b", 8, qty=".14")]
    r, a = assess(ORDER, window(tr), FEES, D(100))
    assert r["support_id"] == "c" and [x["trade_id"] for x in a] == ["a", "b", "c"]
    o = {**ORDER, "seen": 102}
    r, _ = assess(o, window([]), FEES, D(110), [fill("after", 101, ".25", "5")])
    assert (
        r["whole_net"] == 0
        and r["supported_ts"] is None
        and r["legacy_post_close_through_lots"] == 5
    )
    with pytest.raises(ValueError):
        unique([fill("a", 3), fill("a", 3, qty=".2")])


def test_flow_boundaries_and_fee_history():
    tr = [
        fill("old", -100, qty="1000", side="no"),
        fill("yes", 0, qty="7"),
        fill("no", 3599, qty="3", side="no"),
        fill("at", 3600, qty="500", side="no"),
        fill("block", 1, qty="1000", side="no", block=True),
    ]
    assert prior(window(tr, end=4000), D(3600)) == (D(10), D(7), True)
    f = deepcopy(FEES)
    f["S"]["changes"] = [
        {
            "scheduled_ts": 50,
            "fee_type": "quadratic_with_maker_fees",
            "fee_multiplier": 1,
        }
    ]
    assert maker_fee(f, "S-E", D(49), D(30)) is None and maker_fee(
        f, "S-E", D(50), D(30)
    ) == D(".37")
    f["overrides"] = [
        {"event_ticker": "S-E", "scheduled_ts": 60, "fee_multiplier_override": 2}
    ]
    assert maker_fee(f, "S-E", D(61), D(30)) == D(".74")
    assert epoch("1970-01-01T00:00:00.123456Z") == D(".123456")
