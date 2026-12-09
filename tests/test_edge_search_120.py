"""Regression checks for the as-of inputs and executable-price comparisons."""

from decimal import Decimal

from research.edge_search_120.d_quotes import link_fixtures, summarize
from research.edge_search_120.d_replay import estimate
from research.edge_search_120.depth_calibration_replay import accessible, clipped_tape
from research.edge_search_120.e_replay import label


def test_soccer_feature_excludes_results_inside_publication_lag():
    day = 86400
    game = {"dt": 400 * day, "home": "A", "away": "B"}
    history = [{"dt": d * day, "home": "A", "away": "B", "result": "H"} for d in range(370, 390)]
    # All six recent draws lie inside the feature embargo.
    history += [{"dt": d * day, "home": "A", "away": "B", "result": "D"} for d in range(394, 400)]
    assert estimate(history, game, "D1") == 0
    assert estimate(history[-6:], game, "D1") is None


def test_rescheduled_duplicate_market_is_ambiguous_even_if_the_clubs_match():
    market = {
        "ticker": "test",
        "outcomes": ["Monaco", "Lyon", "Tie"],
        "rules_primary": "If Tie after 90 minutes plus stoppage time",
    }
    market_ids = ("KXLIGUE1GAME-26OCT31AAABBB", "KXLIGUE1GAME-26NOV01AAABBB")
    fixtures = {"F1": [{"dt": 1, "date": "2026-11-01", "home": "Monaco", "away": "Lyon"}]}
    joined, missing = link_fixtures(fixtures, dict.fromkeys(market_ids, market))
    assert not joined
    assert set(missing) == set(market_ids)


def test_archived_dollar_fields_and_direct_fractional_depth():
    raw = {
        "end_period_ts": 120,
        "yes_bid": {"close": "0.3400", "low": "0.3300", "high": "0.3400"},
        "yes_ask": {"close_dollars": "0.3500", "low_dollars": "0.3500", "high_dollars": "0.3500"},
    }
    assert summarize(raw) == {"end": 120, "bid": 34.0, "ask": 35.0, "active": True, "volume": 0.0}
    book = {"body": {"orderbook_fp": {"no_dollars": [["0.6000", "0.60"], ["0.5900", "0.70"]]}}}
    assert accessible(book, "yes", 40) is None
    assert accessible(book, "yes", 41) == 40.4


def test_first_and_last_tape_timestamps_and_duplicate_ids():
    def trade(i, second):
        return {
            "trade_id": i,
            "created_time": f"1970-01-01T00:01:{second:02}Z",
            "taker_side": "yes",
            "yes_price_dollars": "0.20",
            "no_price_dollars": "0.80",
            "count_fp": "1.0",
            "is_block_trade": False,
        }

    raw = [{"body": {"trades": [trade("start", 0), trade("end", 15), trade("late", 16), trade("end", 15)]}}]
    assert clipped_tape(raw, 60) == [("yes", 20.0, 80.0, 1.0, False)]


def test_gas_changes_keep_full_published_precision_and_written_boundaries():
    values = ["-1.5", "-1.4999", "-0.5", "-0.4999", "0.4999", "0.5", "1.4999", "1.5"]
    assert [label(Decimal(v)) for v in values] == ["LD", "SD", "SD", "MC", "MC", "SI", "SI", "LI"]
