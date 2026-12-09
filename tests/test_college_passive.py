from research.next_edges.college_replay import endpoint, score

FEES = {
    "KXNCAAMBGAME": {"fee_type": "quadratic_with_maker_fees", "fee_multiplier": 1, "changes": []},
    "overrides": [],
}
ROW = {
    "event": "KXNCAAMBGAME-26NOV21AB",
    "date": "2026-11-21",
    "side": "no",
    "disposition": "accepted settled",
    "signal": 80,
    "tip": 100,
    "ask": 48,
    "bid": 47,
    "actual_price": 48,
    "actual_fee": 1.75,
    "payout": 100,
}


def trade(t, no, side="yes"):
    return {"id": str(t), "ts": t, "no": no, "yes": 100 - no, "side": side, "block": False, "size": "1.00"}


def test_early_tip_touch_and_latency_do_not_prove_passive_fill():
    inp = {"trades": [trade(82, 46), trade(90, 47), trade(95, 46, "no"), trade(100, 46)], "bar": None}
    r = score(ROW, inp, FEES)
    assert r["expiry"] == 100
    assert r["passive_status"] == "no qualifying through-print"
    assert r["touch_size"] == 1
    assert endpoint(r, "envelope conditional", True) == 0
    assert endpoint(r, "queue sensitivity including touches", True) > 0


def test_no_ask_derived_from_high_low_yes_bid_respects_post_only_reject():
    inp = {
        "trades": [trade(90, 46)],
        "bar": {"end_period_ts": 120, "yes_bid": {"low_dollars": "0.54", "high_dollars": "0.56"}},
    }
    r = score(ROW, inp, FEES)
    assert (r["arrival_ask_low"], r["arrival_ask_high"]) == (44, 46)
    assert r["passive_status"] == "candle supports rejection"
    assert endpoint(r, "envelope conditional", True) == 0
    assert endpoint(r, "all through acceptance unknown", True) > 0
