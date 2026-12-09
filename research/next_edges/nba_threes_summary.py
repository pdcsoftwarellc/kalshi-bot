"""Summarize the frozen historical replay at the game, quote and settlement levels."""

import json
from collections import Counter
from statistics import median

from research.edge_search_120.a_source import load
from research.next_edges.nba_threes_history import OUT, replay


def summarize(games, pairs):
    def quote_sums(rows):
        costs = sum(r["points_cost"] for r in rows)
        net = sum(r["points_net"] for r in rows)
        paired = sum(r["points_net"] - r["threes_net"] for r in rows)
        best = max((r["points_net"] for r in rows), default=None)
        return {
            "n": len(rows),
            "points_cost": round(costs, 4),
            "points_net": round(net, 4),
            "threes_net": round(net - paired, 4),
            "points_minus_threes": round(paired, 4),
            "points_return_fraction": net / costs if costs else None,
            "points_net_one_cent_worse": round(net - len(rows), 4),
            "points_net_drop_best": round(net - best, 4) if len(rows) > 1 else None,
        }

    known = [p for p in pairs if None not in (p["points_payout"], p["threes_payout"])]
    yes = [p for p in known if p["threes_payout"] == 100]
    reverse = [p for p in known if p["points_payout"] < p["threes_payout"]]
    quoted = [
        g
        for g in games
        if g.get("points_net") is not None and g.get("threes_net") is not None
    ]
    full = [g for g in games if g["pairs"] and g["active_pairs"] == g["pairs"]]
    support = [g for g in quoted if g["points_print"] and g["threes_print"]]
    observed = [g for g in games if g["active_pairs"]]
    flat = [r for r in games if r["two_sided_pairs"]]
    joint = [
        p
        for p in pairs
        if all(
            str(p[k + "_bar_status"]) == "active_two_sided"
            for k in (
                "decision_points",
                "decision_threes",
                "arrival_points",
                "arrival_threes",
            )
        )
    ]
    weekly = {
        str(d): {
            "games": sum(r["date"] == d for r in games),
            "structural": sum(p["date"] == d for p in pairs),
            "active_decision": sum(
                p["date"] == d
                and all(
                    p[k + "_bar_status"] == "active_two_sided"
                    for k in ("decision_points", "decision_threes")
                )
                for p in pairs
            ),
            "selections": sum(g["date"] == d and g["selected"] for g in games),
        }
        for d in sorted({r["date"] for r in games})
    }
    bars = load(OUT / "bars.json.gz")
    economics = {
        "states": dict(Counter(g["arrival"] for g in games)),
        "quote_only": quote_sums(quoted),
        "both_tape_supported": quote_sums(support),
        "candidate_print_supported": sum(g["points_print"] for g in quoted),
        "control_print_supported": sum(g["threes_print"] for g in quoted),
        "best_observed_active_saving": max(
            (g["max_saving"] for g in observed), default=None
        ),
        "median_game_best_active_saving": median(g["max_saving"] for g in observed)
        if observed
        else None,
        "best_saving_stationary_allowed": max(
            (g["max_saving_stationary_allowed"] for g in flat), default=None
        ),
    }
    three_wins = {(p["game"], p["threes"]) for p in yes}
    return {
        "games": len(games),
        "fixture_dates": len(weekly),
        "games_with_pairs": sum(bool(g["pairs"]) for g in games),
        "structural_pairs": len(pairs),
        "games_with_positive_threes_payout": len({p["game"] for p in yes}),
        "distinct_winning_threes_contracts": len(three_wins),
        "known_settlement_pairs": len(known),
        "threes_yes_pairs": len(yes),
        "reverse_settlements": reverse,
        "points_yes_threes_no": sum(
            p["points_payout"] == 100 and p["threes_payout"] == 0 for p in known
        ),
        "fractional_pairs": sum(
            any(0 < v < 100 for v in (p["points_payout"], p["threes_payout"]))
            for p in known
        ),
        "games_all_structural_pairs_priceable": len(full),
        "games_any_active_pair": len(observed),
        "games_any_two_sided_pair": len(flat),
        "active_pairs": sum(g["active_pairs"] for g in games),
        "two_sided_pairs": sum(g["two_sided_pairs"] for g in games),
        "active_pair_at_both_times": len(joint),
        "games_selected": sum(g["selected"] for g in games),
        "stationary_inclusive_games_meeting_threshold": sum(
            g["max_saving_stationary_allowed"] >= 3 for g in flat
        ),
        "ticker_windows_requested": sum(len(b) for b in bars.values()),
        "timed_bars_recovered": sum(
            len(value) for group in bars.values() for value in group.values()
        ),
        "per_date": weekly,
        "economics": economics,
    }


if __name__ == "__main__":
    g, p = replay()
    summary = summarize(g, p)
    out = json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n"
    (OUT / "summary.json").write_text(out)
    print(out[:4500])
