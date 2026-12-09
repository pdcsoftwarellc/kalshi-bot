"""Audit ESPN cumulative credits, recorded timestamps and block-level closure without market prices."""

from collections import Counter
from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.f_history_intents import sorted_plays
from research.edge_search_120.f_history_source import OUT


def quality(r, s, g):
    plays, flags = sorted_plays(s)
    i = r["cross_index"]
    chosen = plays[i]
    assert str(chosen["id"]) == str(r["play_id"])
    scores = Counter()
    max_wall = {}
    missing_clock = Counter()
    prefix_scoring = 0
    late = 0
    corrections = 0
    shifted = []
    stale = []
    next_target = []
    for j, p in enumerate(plays):
        if not p["scoring"]:
            continue
        side = next(
            (role for role, tid in s["teams"].items() if tid == p["team"]), None
        )
        if side and p["score"] in (1, 2, 3):
            scores[side] += p["score"]
        if j > i:
            if p["wall"] and stamp(p["wall"]) < r["wall_ts"]:
                shifted.append(j)
            if (
                p["participants"]
                and p["participants"][0] == r["scorer_id"]
                and p["wall"]
            ):
                next_target.append(stamp(p["wall"]) - r["wall_ts"])
            continue
        prefix_scoring += 1
        if not p["participants"]:
            corrections += 1
        if scores["home"] != p["home"] or scores["away"] != p["away"]:
            stale.append(j)
        for scope in (
            ["all", "scorer"]
            if p["participants"] and p["participants"][0] == r["scorer_id"]
            else ["all"]
        ):
            if p["wall"]:
                w = stamp(p["wall"])
                max_wall[scope] = max(max_wall.get(scope, 0), w)
                if scope == "all" and w > r["decision"]:
                    late += 1
            else:
                missing_clock[scope] += 1
    if flags:
        raise ValueError(flags)
    m = next(m for m in g["listings"] if m["ticker"] == r["ticker"])
    return {
        "espn_prefix_scoring_plays": prefix_scoring,
        "prefix_scoring_missing_wall": missing_clock["all"],
        "prefix_credit_after_decision_count": late,
        "prefix_unattributed_count": corrections,
        "prefix_scoring_scoreboard_mismatch_count": len(stale),
        "chosen_scoring_scoreboard_mismatch": i in stale,
        "later_sequence_scorings_dated_before_cross": len(shifted),
        "scorer_later_scoring_negative_lag": sum(v < 0 for v in next_target),
        "seconds_from_play_to_close": round(stamp(m["close_time"]) - r["wall_ts"], 6),
        "seconds_from_arrival_to_close": round(
            stamp(m["close_time"]) - r["arrival"], 6
        ),
        "max_attributed_prior_scorer_wall_after_cross_seconds": max_wall.get(
            "scorer", r["wall_ts"]
        )
        - r["wall_ts"],
        "max_prior_scoring_wall_after_cross_seconds": max_wall.get("all", r["wall_ts"])
        - r["wall_ts"],
    }


def build():
    source = load(OUT / "espn.json.gz")
    games = load(OUT / "listings.json.gz")
    for prefix in ("", "primary_"):
        r = load(OUT / (prefix + "opportunities.json.gz"))
        q = {
            row["event"]: quality(row, source[row["event"]], games[row["event"]])
            for row in r
            if row["status"] == "cross"
        }
        save(OUT / (prefix + "quality.json.gz"), q)
        print(
            prefix or "open at play",
            {
                k: sum(v[k] > 0 for v in q.values())
                for k in list(next(iter(q.values())).keys())[:8]
            },
        )


if __name__ == "__main__":
    build()
