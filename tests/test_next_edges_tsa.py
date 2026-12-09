from research.next_edges.tsa import compare, weekly_to_sunday


def test_rounded_weekly_cutoff_and_bracket_direction():
    event = "KXTSAW-26NOV22"
    week = {"floor_strike": 2000000, "strike_type": "greater", "ticker": event + "-W", "event_ticker": event}
    six_sum = 12000000
    sunday_min = weekly_to_sunday(week, six_sum)
    assert sunday_min == 2000004
    assert (six_sum + sunday_min - 1 + 3) // 7 == 2000000
    assert (six_sum + sunday_min + 3) // 7 == 2000001

    def daily(k):
        return {
            "floor_strike": k,
            "strike_type": "greater_or_equal",
            "ticker": f"KXTSAD-{k}",
            "event_ticker": "KXTSAD-26NOV22",
        }

    lo, hi = daily(1990000), daily(2010000)

    def bar(bid, ask):
        return {"end": 60, "bid": bid, "ask": ask, "active": True}

    w = {
        "checkpoint": 60,
        "weekly": [week],
        "daily": [lo, hi],
        "bars": {week["ticker"]: bar(24, 25), lo["ticker"]: bar(50, 51), hi["ticker"]: bar(40, 41)},
    }
    fees = {s: {"fee_type": "quadratic", "fee_multiplier": 1, "changes": []} for s in ("KXTSAD", "KXTSAW")}
    fees["overrides"] = []
    n, pairs = compare(w, six_sum, fees)
    assert n == 1
    cheap, expensive = pairs
    assert (cheap["weekly_side"], cheap["daily"]) == ("yes", hi["ticker"])
    assert cheap["cost"] == 25 + 60 + 1.32 + 1.68
    assert (expensive["weekly_side"], expensive["daily"]) == ("no", lo["ticker"])
    # A stale neighboring strike cannot complete that synthetic basket.
    w["bars"][hi["ticker"]]["end"] = 59
    assert len(compare(w, six_sum, fees)[1]) == 1
