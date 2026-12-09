"""Match independently timestamped local NBA team-score states for timing diagnostics."""

from __future__ import annotations
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from research.edge_discovery.inventory import SNAP, ASOF
from research.edge_search_120.a_source import load, save
from research.edge_search_120.f_history_intents import sorted_plays
from research.edge_search_120.f_history_source import OUT


def clock_seconds(t):
    try:
        m, sec = t.split(":")
        return int(m) * 60 + float(sec)
    except (AttributeError, ValueError):
        return None


def run():
    intents = {r["event"]: r for r in load(OUT / "primary_opportunities.json.gz")}
    espn = load(OUT / "espn.json.gz")
    seen = defaultdict(list)
    beats = []
    expected = {}
    for e, r in intents.items():
        s = espn[e]
        plays, _ = sorted_plays(s)
        i = r["cross_index"]
        p = plays[i]
        score = Counter()
        for prev in plays[:i]:
            if prev["scoring"] and prev["score"] in (1, 2, 3):
                score[prev["team"]] += prev["score"]
        before = (score[s["teams"]["home"]], score[s["teams"]["away"]])
        score[p["team"]] += p["score"]
        after = (score[s["teams"]["home"]], score[s["teams"]["away"]])
        expected[e] = before, after
    for f in sorted((SNAP / "raw/live-games-heartbeat").glob("*.jsonl")):
        for line in f.open("rb"):
            r = json.loads(line)
            if "open_events" in r and r["ts"] <= ASOF:
                beats.append(r["ts"])
    beats.sort()
    for f in sorted((SNAP / "raw/live-games").glob("*.jsonl")):
        for line in f.open("rb"):
            if b'"KXNBAGAME-' not in line:
                continue
            p = json.loads(line)
            e = p["event"].replace("KXNBAGAME-", "KXNBAPTS-")
            if e not in intents or p["ts"] > ASOF:
                continue
            r = intents[e]
            if abs(p["ts"] - r["wall_ts"]) > 300:
                continue
            s = p.get("state") or {}
            if s.get("period") != r["period"]:
                continue
            pair = (s.get("home_points"), s.get("away_points"))
            clock = clock_seconds(s.get("period_remaining_time"))
            target = clock_seconds(r["game_clock"])
            if None in pair or None in (clock, target):
                continue
            seen[e].append(
                (
                    p["ts"],
                    pair,
                    clock,
                    s.get("score_last_updated_ts"),
                    s.get("provider"),
                )
            )
    result = {}
    for e, r in intents.items():
        before, after = expected[e]
        target = clock_seconds(r["game_clock"])
        seq = sorted(seen[e])
        q = {"before": before, "after": after, "window_team_rows": len(seq)}
        for label, t in (
            ("play", r["wall_ts"]),
            ("decision", r["decision"]),
            ("arrival", r["arrival"]),
        ):
            j = bisect_right(beats, t) - 1
            q[label + "_last_heartbeat_age_s"] = (
                round(t - beats[j], 4) if j >= 0 else None
            )
        matched = [z for z in seq if z[1] == after and abs(z[2] - target) <= 30]
        if matched:
            first = matched[0]
            prior = [
                z
                for z in seq
                if z[0] < first[0] and z[1] == before and abs(z[2] - target) <= 90
            ]
            q.update(
                first_recorded_team_score=first[0],
                seconds_from_espn_wall_to_team_receipt=round(
                    first[0] - r["wall_ts"], 4
                ),
                seconds_from_team_provider_stamp_to_receipt=round(
                    first[0] - first[3], 4
                )
                if first[3]
                else None,
                recorded_period_remaining_seconds=first[2],
                preceding_recorded_exact_prior_pair=bool(prior),
                provider=first[4],
            )
        result[e] = q
    save(OUT / "recorder_timing.json.gz", result)
    matching = [v for v in result.values() if "first_recorded_team_score" in v]
    strict = [v for v in matching if v["preceding_recorded_exact_prior_pair"]]
    print("near-score", len(matching), "with exact prior", len(strict))
    for f in (
        "play_last_heartbeat_age_s",
        "decision_last_heartbeat_age_s",
        "arrival_last_heartbeat_age_s",
    ):
        print(f, "gaps", sum(v[f] is None or v[f] > 90 for v in result.values()))
    for name, b in (("all", matching), ("prior_pair", strict)):
        v = sorted(row["seconds_from_espn_wall_to_team_receipt"] for row in b)
        print(
            name,
            [v[round((len(v) - 1) * q)] for q in (0, 0.25, 0.5, 0.75, 1)] if v else [],
        )


if __name__ == "__main__":
    run()
