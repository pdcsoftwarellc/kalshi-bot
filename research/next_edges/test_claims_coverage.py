from research.next_edges.claims_coverage import decision, minute, selection

EVENT = "KXJOBLESSCLAIMS-25JUN12"
FORE = {
    "last_claims": 240_000,
    "four_week": 210_000,
    "observation_date": "2025-05-31",
    "asof_date": "2025-06-10",
}


def market(strike, week="2025-06-07", **extra):
    return {
        "threshold": strike,
        "comparator": ">=",
        "ticker": f"{EVENT}-{strike}",
        "market_type": "binary",
        "rule_week_ending": week,
        "open_time": "2025-06-11T13:59:00Z",
        "close_time": "2025-06-12T12:30:00Z",
        **extra,
    }


def test_freeze_common_week_tie_lower_and_inclusive_equality():
    group = [
        market(225_000, "2025-06-12"),
        market(250_000),
        market(200_000),
        market(225_000, open_time="2025-06-11T13:59:01Z"),
    ]
    row = selection(EVENT, FORE, group)
    assert (
        row["threshold"] == 200_000
        and row["comparable_thresholds"] == 2
        and not row["disagreement"]
    )
    row = selection(EVENT, FORE | {"four_week": 200_000}, group)
    assert row["candidate_side"] == "YES" and row["control_side"] == "YES"
    row = selection(EVENT, FORE, [market(225_000)])
    assert (row["candidate_side"], row["control_side"]) == ("NO", "YES")


def test_decision_is_calendar_day_before_and_disallows_late_source():
    assert (
        decision("KXJOBLESSCLAIMS-26NOV25").isoformat() == "2026-11-24T10:00:00-05:00"
    )
    for bad in ({"asof_date": "2025-06-11"}, {"observation_date": "2025-06-07"}):
        assert not selection(EVENT, FORE | bad, [market(225_000)])["selected"]
    assert not selection(
        EVENT, FORE, [market(225_000, close_time="2025-06-11T14:01:00Z")]
    )["selected"]


def test_quotes_distinguish_exact_two_sided_and_activity_from_missing():
    hist = {
        "yes_bid": {"close": "0.4000", "low": "0.4000", "high": "0.4000"},
        "yes_ask": {"close": "0.4700"},
        "volume": "0.00",
    }
    assert (
        minute(hist)["bid_cents"] == 40
        and minute(hist)["two_sided"]
        and not minute(hist)["active"]
    )
    assert minute(hist | {"volume": "0.01"})["active"]
    current = {
        "yes_bid": {
            "close_dollars": "0.4000",
            "low_dollars": "0.3700",
            "high_dollars": "0.4000",
        },
        "yes_ask": {"close_dollars": "0.4700"},
    }
    assert minute(current)["active"] and minute(current)["ask_cents"] == 47
    assert not minute(hist | {"yes_ask": {"close": "1.0000"}})["two_sided"]
    assert not minute(hist | {"yes_ask": {"close": "0.4000"}})["two_sided"]
    assert minute(None)["status"] == "absent minute"
    assert not minute({"price": {"previous": "0.9"}})["two_sided"]
