from research.edge_discovery.replay import nba_event
from research.edge_discovery.rules import crossed, flow, selection

EVENT = "KXNBAPTS-26DEC01AB"
FEES = {"KXNBAPTS": {"fee_type": "quadratic", "fee_multiplier": 1, "changes": []}, "overrides": []}


def test_nearest_neighbors_matched_before_fill_including_fractional_settlement():
    markets = []
    bars = {}
    for player, prices in [("A", [80, 40, 35]), ("B", [60, 41, 22])]:
        for strike, bid in zip([10, 15, 20], prices, strict=True):
            ticker = f"{EVENT}-{player}-{strike}"
            markets.append(
                {
                    "ticker": ticker,
                    "custom_strike": {"basketball_player": player},
                    "market_type": "binary",
                    "strike_type": "greater",
                    "floor_strike": strike - 0.5,
                    "rules_primary": f"If {player} records {strike}+ points",
                    "rules_secondary": "Score includes overtime.",
                    "settlement_value_dollars": "0.6750",
                    "settlement_ts": "2026-12-02T00:00:00Z",
                }
            )
            bars[ticker] = {"end": 120, "bid": bid, "ask": bid + 1, "active": True}
    selected = f"{EVENT}-A-15"
    matched = f"{EVENT}-B-15"
    # Only the treated leg has an arrival book. The missing control must survive as unknown.
    row = nba_event(
        EVENT,
        {"decision": 120, "reason": "ok"},
        {
            "markets": markets,
            "decision": bars,
            "arrival": {selected: {"end": 180, "bid": 44, "ask": 45, "active": True}},
        },
        FEES,
    )
    assert (row["selected"], row["matched"]) == (selected, matched)
    assert row["candidate"]["cost"] == 46.74
    assert row["candidate"]["payout"] == 67.5
    assert row["control"]["net"] is None
    bars[f"{EVENT}-A-10"]["active"] = False
    assert selection(EVENT, 120, markets, bars, FEES)[0] == {}


def test_flow_and_through_print_use_opposite_sides_and_strict_boundaries():
    def trade(ts, size, side, no=35, block=False):
        return {
            "id": str(ts),
            "ts": ts,
            "side": side,
            "size": size,
            "no": no,
            "yes": 100 - no,
            "block": block,
        }

    placed = 3600
    tape = [trade(0, 8, "yes"), trade(1, 4, "no"), trade(2, 50, "no", block=True), trade(3600, 100, "no")]
    assert flow(tape, placed) == (12, 8, True)
    tape.extend(
        [
            trade(3602, 2, "yes"),
            trade(3603, 2, "yes", no=36),
            trade(3604, 2, "no"),
            trade(3605, 1, "yes", block=True),
            trade(3606, 0.25, "yes"),
            trade(3607, 0.75, "yes"),
        ]
    )
    assert crossed(tape, "no", 36, 3602, 3607) is None
    assert crossed(tape, "no", 36, 3602, 3608)["id"] == "3607"
