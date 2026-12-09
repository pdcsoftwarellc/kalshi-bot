"""Compare original Q3 selections against the opposing bid, with single-leg cash accounting."""

import json
from collections import Counter
from decimal import Decimal
from statistics import median

import numpy as np

from research.edge_search_120.a_replay import dated_fee
from research.next_edges.nba_threes_history import (
    OUT,
    build,
    csvout,
    load,
    payout,
    rank,
    stamp,
    supports,
)


def spread_and_cash():
    plans, markets = build(True)
    prints = load(OUT / "trades.json.gz")
    bars = load(OUT / "bars.json.gz")
    fees = load(OUT / "fees.json")
    panel = []
    for g, ev, opt, wide in rank(plans, markets, bars, fees):
        state = {
            "game": g["game"],
            "date": g["date"],
            "observable_pairs": len(opt),
            "status": "no 3c signal in observed pairs",
            "points_net": 0,
            "threes_net": 0,
            "points_filled": False,
            "threes_filled": False,
            "points_cost": 0,
            "threes_cost": 0,
        }
        panel.append(state)
        if not opt or opt[0][0] < 3:
            continue
        p = opt[0][1]["points"]
        t = opt[0][1]["threes"]
        state.update(points=p, threes=t)
        for key in ("decision", "arrival"):
            a = ev[p][key]
            b = ev[t][key]
            when = g[key]
            if not a["active"] or not b["active"] or None in (a["all_in"], b["all_in"]):
                continue
            no_ask = round(100 - b["bid"], 4)
            no_fee = dated_fee(fees, markets[t], when, no_ask)
            state[key + "_threes_spread"] = round(b["ask"] - b["bid"], 4)
            state[key + "_points_spread"] = round(a["ask"] - a["bid"], 4)
            state[key + "_saved"] = round(b["all_in"] - a["all_in"], 4)
            state[key + "_bid_margin"] = (
                round(100 - a["all_in"] - no_ask - no_fee, 4)
                if no_fee is not None
                else None
            )
        if any(stamp(markets[tick]["close_time"]) <= g["arrival"] for tick in (p, t)):
            state["status"] = "closed"
            continue
        if "arrival_saved" not in state:
            state["status"] = "arrival unknown"
            state["points_net"] = state["threes_net"] = None
            continue
        if state["arrival_saved"] < 3:
            state["status"] = "lost advantage"
            continue
        state["status"] = "retained"
        for arm, tick in (("points", p), ("threes", t)):
            q = ev[tick]["arrival"]
            filled = supports(prints, tick, g["arrival"], q["ask"])
            state[arm + "_filled"] = filled
            state[arm + "_paid_if_filled"] = q["all_in"]
            state[arm + "_payout"] = payout(markets[tick])
            if filled:
                state[arm + "_cost"] = q["all_in"]
                state[arm + "_net"] = round(payout(markets[tick]) - q["all_in"], 4)
        no_ask = 100 - Decimal(str(ev[t]["arrival"]["bid"]))
        no_quantity = sum(
            (
                Decimal(r["count_fp"])
                for r in prints[t]
                if r["is_block_trade"] is False
                and (r.get("taker_outcome_side") or r.get("taker_side")) == "no"
                and 100 * (1 - Decimal(r["yes_price_dollars"])) <= no_ask
            ),
            Decimal(0),
        )
        state["threes_no_print"] = no_quantity >= 1
        state["two_legs_supported"] = (
            state["points_filled"] and state["threes_no_print"]
        )
        state["complementary_net_if_both_paid"] = round(
            payout(markets[p]) - payout(markets[t]) + state["arrival_bid_margin"], 4
        )

    csvout(OUT / "execution.csv", panel)
    known = [
        r for r in panel if r["points_net"] is not None and r["threes_net"] is not None
    ]
    retained = [r for r in known if r["status"] == "retained"]
    byday = {}
    for r in known:
        key = r["date"]
        if key not in byday:
            byday[key] = [0, 0, 0]
        byday[key][0] += 1
        byday[key][1] += r["points_net"]
        byday[key][2] += r["points_net"] - r["threes_net"]
    a = np.array(list(byday.values()))
    sample = a[np.random.default_rng(1208).integers(len(a), size=(5000, len(a)))].sum(
        axis=1
    )
    ci = np.percentile(sample[:, 1:] / sample[:, :1], [1.25, 98.75], axis=0)
    best = max(known, key=lambda r: (r["points_net"], r["game"]))
    positive = [
        r
        for r in retained
        if r["decision_bid_margin"] > 0 and r["arrival_bid_margin"] > 0
    ]

    def total(key):
        return round(sum(r[key] for r in known), 4)

    pnet = total("points_net")
    tnet = total("threes_net")
    pc = total("points_cost")
    pf = sum(r["points_filled"] for r in known)
    tf = sum(r["threes_filled"] for r in known)
    results = {
        "as_priceable_games_with_known_arrival_or_observed_skip": len(known),
        "missing_arrival": len(panel) - len(known),
        "statuses": dict(Counter(r["status"] for r in panel)),
        "retained": len(retained),
        "fill_pattern_on_retained": dict(
            Counter(
                f"pts_{int(r['points_filled'])}_3s_{int(r['threes_filled'])}"
                for r in retained
            )
        ),
        "points_print_fills": pf,
        "threes_print_fills": tf,
        "points_cost": pc,
        "threes_cost": total("threes_cost"),
        "points_net": pnet,
        "threes_net": tnet,
        "paired_change": round(pnet - tnet, 4),
        "points_net_per_known_game": pnet / len(known),
        "paired_change_per_known_game": (pnet - tnet) / len(known),
        "points_return_fraction": pnet / pc if pc else None,
        "net_97_5_date_interval_conditional": ci[:, 0].tolist(),
        "change_97_5_date_interval_conditional": ci[:, 1].tolist(),
        "worse_one_cent_per_known_game": (pnet - pf) / len(known),
        "worse_one_cent_change_per_known_game": (pnet - pf - tnet + tf) / len(known),
        "remove_best_net_per_known_game": (pnet - best["points_net"])
        / (len(known) - 1),
        "remove_best_change_per_known_game": (
            pnet - tnet - best["points_net"] + best["threes_net"]
        )
        / (len(known) - 1),
        "removed_best": best["game"],
        "points_fills_by_month": dict(
            Counter(r["date"][:7] for r in retained if r["points_filled"])
        ),
        "threes_fills_by_month": dict(
            Counter(r["date"][:7] for r in retained if r["threes_filled"])
        ),
        "positive_complementary_margin_both_clocks": len(positive),
        "positive_complementary_cost_both_clocks_and_both_prints": sum(
            r["two_legs_supported"] for r in positive
        ),
        "positive_complementary_selected_games": [r["game"] for r in positive],
        "retained_median_threes_spread": median(
            r["arrival_threes_spread"] for r in retained
        )
        if retained
        else None,
        "retained_median_points_spread": median(
            r["arrival_points_spread"] for r in retained
        )
        if retained
        else None,
        "retained_median_ask_saving": median(r["arrival_saved"] for r in retained)
        if retained
        else None,
        "retained_median_complementary_margin": median(
            r["arrival_bid_margin"] for r in retained
        )
        if retained
        else None,
    }
    (OUT / "execution-summary.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n"
    )
    return results


if __name__ == "__main__":
    print(json.dumps(spread_and_cash(), indent=2, sort_keys=True))
