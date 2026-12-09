"""Regression tests for unsupported execution evidence, strike floor and timeline."""

from research.edge_search_120.f_history_replay import quote, valid_print
from research.edge_search_120.f_history_intents import player_markets

FEES = {
    "KXNBAPTS": {"fee_type": "quadratic", "fee_multiplier": 1, "changes": []},
    "overrides": [],
}
MARKET = {"event_ticker": "KXNBAPTS-26NOV21TEST", "fee_waiver_expiration_time": None}


def test_wide_active_spread_is_valid_under_its_own_card():
    q = quote(MARKET, FEES, 140, [140, 20, 20, 20, 93, 92, 93, 0])
    assert q["active"] and q["ask_within_cap"] and q["all_in"] == 93.46


def test_missing_no_offer_and_over_cap_are_distinct():
    assert quote(MARKET, FEES, 100, None)["bar_status"] == "missing_candle"
    assert (
        quote(MARKET, FEES, 100, [100, 99, 99, 99, 100, 100, 100, 0])["bar_status"]
        == "ask_100_or_no_offer"
    )
    q = quote(MARKET, FEES, 100, [100, 93, 93, 93, 97, 97, 97, 100])
    assert q["active"] and not q["ask_within_cap"]


def test_print_requires_individual_size_side_price_block_and_time():
    tr = {
        "created_time": "1970-01-01T00:01:42Z",
        "count_fp": "1.00",
        "is_block_trade": False,
        "taker_outcome_side": "yes",
        "yes_price_dollars": "0.9400",
    }
    assert valid_print(tr, 100, 94)
    for key, value in (
        ("created_time", "1970-01-01T00:01:40Z"),
        ("created_time", "1970-01-01T00:01:55Z"),
        ("is_block_trade", True),
        ("is_block_trade", None),
        ("count_fp", "0.99"),
        ("yes_price_dollars", "0.9401"),
        ("taker_outcome_side", "no"),
    ):
        assert not valid_print({**tr, key: value}, 100, 94)


def test_written_floor_and_numeric_floor_must_agree():
    m = {
        "market_type": "binary",
        "strike_type": "greater",
        "floor_strike": 14.5,
        "rules_primary": "If José Smith records 15+ points in the test game",
        "custom_strike": {"basketball_player": "example"},
    }
    roster = {"42": {"name": "Jose Smith"}}
    players, omitted = player_markets([m], roster)
    assert players["42"][0][0] == 15
    assert not omitted
    players, omitted = player_markets([{**m, "floor_strike": 15.0}], roster)
    assert not players and omitted["unparsed_or_incompatible_rule"] == 1
