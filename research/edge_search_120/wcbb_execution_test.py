"""Regression tests for the public-print, strict timing, opposite-side and missing-data gates."""

from research.edge_search_120.wcbb_execution_score import indicators, matrix


def tr(when="1970-01-01T00:01:43Z", side="yes", no="0.6900", block=False, size="1.00"):
    return ["t", when, side, block, "0.3100", no, size]


def test_no_bid_uses_opposite_aggressor_and_strict_price():
    r = indicators(
        [tr(), tr(side="no"), tr(no="0.7000"), tr(block=True), tr(size="0.99")],
        "no",
        70,
        100,
        110,
    )
    assert r["strict_trades"] == 1 and r["touch_trades"] == 1
    assert r["strict_volume"] == 1 and r["strict_prediction"] and r["blocks"] == 1


def test_time_endpoints_are_exclusive_and_touch_separate():
    r = indicators(
        [
            tr(when="1970-01-01T00:01:40Z"),
            tr(when="1970-01-01T00:01:50Z"),
            tr(no="0.7000"),
        ],
        "no",
        70,
        100,
        110,
    )
    assert r["strict_prediction"] is False and r["touch_or_strict_prediction"] is True


def test_uncertain_side_or_block_does_not_become_observed_miss():
    r = indicators([tr(block=None), tr(side=None)], "no", 70, 100, 110)
    assert r["strict_prediction"] is None and r["unknown_strict_fields"] == 2
    assert (
        matrix([{"filled_qty": 0, "p": None}, {"filled_qty": 3, "p": True}], "p")[
            "missing"
        ]
        == 1
    )
