from copy import deepcopy

import pytest

from research.next_edges.mortgage_week_review import (
    EVENT,
    RELEASE_DAY,
    REVIEW_END,
    A,
    D,
    evaluate,
    render,
)


def book(at):
    return {
        "book_status": "two_sided",
        "valid": True,
        "sent": at,
        "received": at + 1,
        "yes_bid": "42",
        "yes_bid_size": "2",
        "yes_ask": "49",
        "yes_ask_size": "1",
        "no_bid": "51",
        "no_bid_size": "1",
        "no_ask": "58",
        "no_ask_size": "2",
    }


def fixture():
    ticker = EVENT + "-T7.21"
    m = {
        "ticker": ticker,
        "event_ticker": EVENT,
        "floor_strike": 7.21,
        "strike_type": "greater",
        "market_type": "binary",
        "open_time": "2026-12-07T13:00:00Z",
        "close_time": "2026-12-10T18:00:00Z",
        "rules_primary": "Freddie Mac 30-year rate above the strike",
        "rules_secondary": "First published value.",
    }
    return {
        "prior_rate": "7.21",
        "selection": {
            "market": m,
            "received": D - 1,
            "strike": "7.21",
            "fee_info": {
                "KX30YMORTW": {
                    "fee_type": "quadratic",
                    "fee_multiplier": 1,
                    "changes": [],
                },
                "overrides": [],
            },
        },
        "mba": {
            "current": "7.01",
            "previous": "7.00",
            "received": D,
            "release_date": "2026-12-09",
        },
        "freddie": {
            "rate": "7.21",
            "received": RELEASE_DAY,
            "release_date": "2026-12-10",
        },
        "decision_book": book(D),
        "arrival_book": book(A),
        "settled_market": m
        | {
            "status": "finalized",
            "settlement_value_dollars": "0.0000",
            "expiration_value": "7.21",
            "result": "no",
        },
    }


def test_full_comparison_and_repriced_stress():
    st = fixture()
    before = deepcopy(st)
    r = evaluate(st)
    c = r["candidate"]
    b = r["control"]
    assert st == before and c["side"] == "yes" and b["side"] == "no"
    assert (
        c["error_bp"] == 1
        and b["error_bp"] == 0
        and r["absolute_error_improvement_bp"] == -1
    )
    assert (
        r["grade"]["matches_freddie_strict_grade"] is True
        and c["correct_vs_freddie"] is False
    )
    assert (
        c["entry_price_cents"] == 49
        and c["required_funding_cents"] == 50.75
        and c["net_cents"] == -50.75
    )
    assert c["worse_net_cents"] == -51.75 and b["net_cents"] == 40.29
    assert r["paired_net_improvement_cents"] == -91.04
    assert "displayed one-lot" in render(r)
    st["mba"]["previous"] = st["mba"]["current"]
    assert evaluate(st)["paired_net_improvement_cents"] == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("received", D + 0.001),
        ("received", None),
        ("previous", None),
        ("release_date", "2026-12-02"),
    ],
)
def test_candidate_cannot_retroactively_use_mba_and_control_still_works(field, value):
    st = fixture()
    st["mba"][field] = value
    r = evaluate(st)
    assert (
        r["candidate"]["forecast_percent"] is None
        and r["candidate"]["net_cents"] is None
    )
    assert (
        r["control"]["net_cents"] == 40.29 and r["paired_net_improvement_cents"] is None
    )


@pytest.mark.parametrize(
    ("t", "s", "r"),
    [
        ("decision_book", D - 0.001, D + 1),
        ("arrival_book", A + 3, A + 2),
        ("arrival_book", A, A + 10.001),
    ],
)
def test_request_window_boundaries(t, s, r):
    st = fixture()
    st[t].update(sent=s, received=r)
    report = evaluate(st)
    assert report["candidate"]["supported_one_lot"] is None
    st[t].update(
        sent=D if t == "decision_book" else A,
        received=(D if t == "decision_book" else A) + 10,
    )
    assert evaluate(st)["candidate"]["supported_one_lot"] is True


def test_one_sided_vs_unknown_and_small_depth():
    st = fixture()
    st["decision_book"].update(
        book_status="only_yes_bid",
        valid=False,
        no_bid=None,
        no_bid_size="0",
        yes_ask=None,
        yes_ask_size="0",
    )
    st["arrival_book"] = None
    st["settled_market"] = None
    r = evaluate(st)
    assert r["candidate"]["decision_quote"]["status"] == "observed empty ask"
    assert (
        r["control"]["decision_quote"]["status"] == "observed ask without opposite bid"
    )
    assert (
        r["candidate"]["net_cents"] == r["control"]["net_cents"] == 0
        and r["paired_net_improvement_cents"] == 0
    )
    st["decision_book"].update(book_status="stale_http")
    assert evaluate(st)["candidate"]["net_cents"] is None
    st = fixture()
    st["arrival_book"]["yes_ask_size"] = "0.99"
    r = evaluate(st)
    assert (
        r["candidate"]["supported_one_lot"] is False
        and r["candidate"]["net_cents"] == 0
        and r["control"]["supported_one_lot"] is True
    )


def test_missing_or_fractional_exchange_grade_and_forecast_independence():
    st = fixture()
    st["settled_market"].update(
        settlement_value_dollars="0.3750", expiration_value="7.20"
    )
    r = evaluate(st)
    assert r["candidate"]["net_cents"] == -13.25 and r["control"]["net_cents"] == 2.79
    assert len(r["grade"]["discrepancies"]) == 3 and r["candidate"]["error_bp"] == 1
    st["settled_market"]["ticker"] = "OTHER"
    r = evaluate(st)
    assert (
        r["candidate"]["net_cents"] is None
        and r["candidate"]["required_funding_cents"] == 50.75
        and r["grade"]["settlement_status"] == "settlement ticker mismatch"
    )
    st["settled_market"] = None
    assert evaluate(st)["control"]["error_bp"] == 0
    st["freddie"]["received"] = RELEASE_DAY - 1
    assert evaluate(st)["candidate"]["error_bp"] is None
    st["freddie"]["received"] = REVIEW_END + 1
    assert evaluate(st)["grade"]["freddie_rate_percent"] is None


def test_historical_overrides_waiver_unknown_fee_and_unpurchasable_stress():
    st = fixture()
    m = st["selection"]["market"]
    f = st["selection"]["fee_info"]
    f["overrides"] = [
        {
            "event_ticker": EVENT,
            "scheduled_ts": "2026-12-09T15:00:30Z",
            "fee_multiplier_override": 2,
        }
    ]
    assert evaluate(st)["candidate"]["taker_fee_cents"] == 3.5
    m["fee_waiver_expiration_time"] = "2026-12-09T15:01:01Z"
    assert evaluate(st)["candidate"]["taker_fee_cents"] == 0
    m.pop("fee_waiver_expiration_time")
    st["selection"]["fee_info"] = None
    c = evaluate(st)["candidate"]
    assert (
        c["supported_one_lot"] is True
        and c["entry_price_cents"] == 49
        and c["required_funding_cents"] is None
        and c["net_cents"] is None
    )
    st = fixture()
    st["arrival_book"].update(yes_ask="99", no_bid="1")
    r = evaluate(st)
    assert (
        r["candidate"]["worse_net_cents"] == 0
        and "no legal purchase" in r["candidate"]["worse_status"]
    )


def test_no_selection_forecast_survives_and_malformed_books_are_unknown():
    st = fixture()
    st["selection"] = None
    r = evaluate(st)
    assert (
        r["candidate"]["error_bp"] == 1
        and r["candidate"]["side"] is None
        and r["grade"]["actual_yes_payout_cents"] is None
    )
    st = fixture()
    st["decision_book"]["yes_ask_size"] = None
    assert evaluate(st)["candidate"]["supported_one_lot"] is None
    st = fixture()
    st["decision_book"]["yes_bid"] = "55"
    assert evaluate(st)["candidate"]["supported_one_lot"] is None
    st = fixture()
    st["settlement_receipt"] = {"received": REVIEW_END + 1}
    assert evaluate(st)["candidate"]["net_cents"] is None


def test_verified_fee_with_missing_release_or_payout_and_terminal_status():
    st = fixture()
    st["freddie"] = None
    r = evaluate(st)
    assert r["candidate"]["net_cents"] == -50.75 and r["candidate"]["error_bp"] is None
    st["settled_market"] = None
    st["stages"] = {
        "freddie": {"status": "missing"},
        "settled_market": {"status": "missing"},
    }
    r = evaluate(st)
    assert (
        r["candidate"]["required_funding_cents"] == 50.75
        and r["candidate"]["net_cents"] is None
    )
    assert "missing at final checkpoint" in render(r)
    st = fixture()
    st["selection"]["received"] = D
    assert evaluate(st)["candidate"]["side"] is None


def test_precise_iso_utc_book_clocks_and_only_no_bid_mapping():
    st = fixture()
    b = st["decision_book"]
    b.update(
        sent="2026-12-09T15:00:00Z",
        received="2026-12-09T15:00:10.000000+00:00",
        book_status="only_no_bid",
        valid=False,
        yes_bid=None,
        yes_bid_size="0",
        no_ask=None,
        no_ask_size="0",
    )
    r = evaluate(st)
    assert (
        r["candidate"]["decision_quote"]["status"]
        == "observed ask without opposite bid"
    )
    assert r["control"]["decision_quote"]["status"] == "observed empty ask"
    b["received"] = "2026-12-09T15:00:10.000001+00:00"
    r = evaluate(st)
    assert r["control"]["supported_one_lot"] is None
