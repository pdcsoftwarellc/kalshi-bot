"""Boundary tests for changing sides, source timing, and execution evidence."""

from datetime import date

from research.edge_search_120.b_public import choose_control, quote_data, threshold
from research.edge_search_120.b_replay import leg, power, summarize

FEES = {
    "KXHIGHCHI": {"changes": [], "fee_type": "quadratic", "fee_multiplier": 1},
    "overrides": [],
}
EVENT = "KXHIGHCHI-26NOV12"


def bar(end, bid, ask, active=True):
    return {"end": end, "bid": bid, "ask": ask, "active": active}


def test_strict_tail_and_inclusive_interval():
    p = {
        "market_type": "binary",
        "rules_secondary": "present",
        "rules_primary": "If the maximum temperature recorded at Chicago (CLIMDW) for Nov 12, 2026, is less than 44° fahrenheit according to The Weather Company, then the market resolves to Yes.",
        "strike_type": "less",
        "cap_strike": 44,
    }
    assert threshold(p, "MDW", "B1", date(2026, 11, 12)) == (None, 43)
    assert threshold(
        dict(p, strike_type="between", floor_strike=42, cap_strike=43),
        "MDW",
        "B1",
        date(2026, 11, 12),
    ) == (42, 43)
    assert threshold(p, "BOS", "B1", date(2026, 11, 12)) is None


def test_no_executable_ask_comes_from_yes_bid():
    assert quote_data(bar(120, 9, 14), 120)[0] == {
        "ask": 91.0,
        "bid": 86.0,
        "spread": 5.0,
    }
    assert quote_data(bar(120, 0, 1), 120)[0] is None
    assert quote_data(bar(120, 9, 14, False), 120)[0] is None
    assert quote_data(bar(120, 9, 14), 180)[0] is None


def test_same_event_only_attainable_comparison():
    b = {"c": (38, 39), "dead": (40, 41), "A": (42, 45), "Z": (46, 47)}
    q = {t: bar(120, 4, 7) for t in b}
    assert choose_control("B1", {"maximum": 44}, b, q, 120, "c") == "A"
    q["A"] = bar(120, 10, 12)
    assert choose_control("B1", {"maximum": 44}, b, q, 120, "c") == "Z"


def test_postarrival_size_direction_and_fractional_settlement():
    p = {
        "decision": {"c": bar(120, 9, 10)},
        "arrival": {"c": bar(180, 10, 11)},
        "prints": {"c": []},
    }
    m = {"settlement_value_dollars": ".1200"}

    def fill(id_, ts, no, side, quantity="1.00", block=False):
        return {
            "id": id_,
            "ts": ts,
            "no": no,
            "side": side,
            "size": quantity,
            "block": block,
        }

    p["prints"]["c"] = [
        fill("boundary", 180, 90, "no"),
        fill("block", 181, 90, "no", block=True),
        fill("maker side", 182, 90, "yes"),
        fill("expensive", 183, 91, "no"),
        fill("first part", 184, 90, "no", ".50"),
    ]
    z = leg(EVENT, "c", p, 120, FEES, m)
    assert z["status"] == "corroboration miss" and z["pnl"] == 0
    p["prints"]["c"].append(fill("second part", 240, 89, "no", ".50"))
    z = leg(EVENT, "c", p, 120, FEES, m)
    assert z["status"] == "archive-supported estimate" and z["qualifying_volume"] == 1
    assert (
        z["payout"] == 88
        and z["cost"] == 90.63
        and z["pnl"] == -2.63
        and z["stress"] == -3.58
    )


def test_unknown_and_observed_zero_remain_distinct():
    m = {"settlement_value_dollars": "0"}
    missing = leg(
        EVENT, "c", {"decision": {}, "arrival": {}, "prints": {}}, 120, FEES, m
    )
    assert missing["status"] == "missing minute" and "pnl" not in missing
    zero = leg(
        EVENT,
        "c",
        {"decision": {"c": bar(120, 0, 1)}, "arrival": {}, "prints": {}},
        120,
        FEES,
        m,
    )
    assert zero["status"] == "observed no positive YES bid" and zero["pnl"] == 0
    assert summarize([("a", 1), ("a", 3)])["adjusted_ci"] is None
    assert power([("a", 0.0), ("b", 0.0)]) is None
