from research.next_edges.nba_total_routing import route, sample

D = 1796144400


def market(s):
    return {
        "event_ticker": s + "-26DEC01ATLMIA",
        "ticker": s + "-26DEC01ATLMIA-220",
        "floor_strike": 219.5,
    }


def candle(at, bid, ask):
    return {
        "end_period_ts": at,
        "yes_bid": {"close_dollars": bid},
        "yes_ask": {"close_dollars": ask},
        "volume_fp": "1.0",
    }


def inputs():
    std, alt = (market(s) for s in ("KXNBATOTAL", "KXNBATOTALPRECISE"))
    args = {
        "status": "matched",
        "standard": std,
        "precise": alt,
        "decision_ts": D,
        "arrival_ts": D + 60,
    }
    qa = {}
    for name, m, p1, p2 in (
        ("standard", std, "0.53", "0.48"),
        ("precise", alt, "0.51", "0.55"),
    ):
        qa[m["ticker"]] = {
            "decision_ts": D,
            "arrival_ts": D + 60,
            "decision_bar": candle(D, "0.45", p1),
            "arrival_bar": candle(D + 60, "0.45", p2),
        }
    fees = {
        s: {"fee_type": "quadratic", "fee_multiplier": 1, "changes": []}
        for s in ("KXNBATOTAL", "KXNBATOTALPRECISE")
    }
    fees.update(overrides=[], event_fee_evidence={})
    return args, qa, fees


def test_route_is_frozen_before_arrival_and_costs_are_recomputed():
    s, q, f = inputs()
    r = route("26DEC01ATLMIA", s, q, f)
    assert (
        r["route"] == "precise"
        and r["savings"] == -6.99
        and r["stressed_savings"] == -7.98
    )
    sums = sample([r])
    assert sums["switch_reversed"] == 1 and sums["date_interval_97p5"] is None


def test_tied_decision_routes_to_standard_and_missing_is_unknown():
    s, q, f = inputs()
    a = q[s["precise"]["ticker"]]
    a["decision_bar"] = q[s["standard"]["ticker"]]["decision_bar"]
    r = route("26DEC01ATLMIA", s, q, f)
    assert r["route"] == "standard" and r["savings"] == r["stressed_savings"] == 0
    a["arrival_bar"] = None
    r = route("26DEC01ATLMIA", s, q, f)
    assert r["decision_pair"] and not r["arrival_pair"] and r["savings"] is None
