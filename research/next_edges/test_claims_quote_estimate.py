from decimal import Decimal

from research.next_edges.claims_quote_estimate import arm


def test_one_contract_quotes_apply_dated_precision_and_actual_fractional_cash():
    r = {
        "candidate_side": "YES",
        "control_side": "NO",
        "priceable": True,
        "arrival_quote": {"bid_cents": 44, "ask_cents": 47},
        "arrival_et": "2025-09-17T10:01:00-04:00",
    }
    market = {"event_ticker": "KXJOBLESSCLAIMS-25SEP18"}
    fees = {
        "KXJOBLESSCLAIMS": {
            "fee_type": "quadratic",
            "fee_multiplier": 1,
            "changes": [],
        },
        "overrides": [],
    }
    old = arm("candidate", r, Decimal(".57"), market, fees, "0.01")
    new = arm("candidate", r, Decimal(".57"), market, fees, "0.0001")
    no = arm("control", r, Decimal(".57"), market, fees, "0.01")
    assert old["net_cents"] == 8 and old["fee_cents"] == 2
    assert new["net_cents"] == 8.25 and new["fee_cents"] == 1.75
    assert (
        old["one_cent_worse"]["net_cents"] == 7
        and no["payout_cents"] == 43
        and no["ask_cents"] == 56
    )
    assert (
        arm("candidate", r | {"priceable": False}, Decimal(".57"), market, fees, None)
        is None
    )
