"""Cross-check historical ESPN scoring credits through Q3; no market-data inputs."""

import argparse
import gzip
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from research.next_edges.nba_threes_source import CACHE, ESPN, OUT, namekey, save, sha

ESPN_INDEX_PIN = "15b99126fcbf3d0b0b6fdc19c1598de4c03c97c115fd45ca790b4c2dc0a4bb0d"
NBA_INPUT_PIN = "e4e06457c75606285191508ff886a39810e2c4f41e81e398da62c86026d0208b"


def compare(cache, index, source):
    assert sha(index.read_bytes()) == ESPN_INDEX_PIN
    q3 = source / "q3.json.gz"
    assert sha(q3.read_bytes()) == NBA_INPUT_PIN
    archive = json.loads(gzip.decompress(q3.read_bytes()))["games"]
    fixtures = {g["espn_game_id"]: g for g in archive.values()}
    checked = []
    gamechecks = []
    credit_lists = {}
    for key, ref in json.loads(gzip.decompress(index.read_bytes())).items():
        if not ref["url"].endswith("/summary"):
            continue
        raw = gzip.decompress((cache / (key + ".json.gz")).read_bytes())
        assert sha(raw) == ref["sha256"]
        summary = json.loads(raw)
        eid = summary["header"]["id"]
        g = fixtures[eid]
        teams = {
            x["homeAway"]: str(x["team"]["id"])
            for x in summary["header"]["competitions"][0]["competitors"]
        }
        club = {teams["home"]: g["home"], teams["away"]: g["away"]}
        direct = defaultdict(list)
        trims = defaultdict(list)
        squads = {}
        for team in summary["boxscore"]["players"]:
            ab = club[str(team["team"]["id"])]
            for stat in team["statistics"]:
                for athlete in stat["athletes"]:
                    if not athlete["stats"]:
                        continue
                    who = str(athlete["athlete"]["id"])
                    name = athlete["athlete"]["displayName"]
                    norm = namekey(name.replace("ø", "o"))
                    direct[ab, norm].append(who)
                    trims[ab, re.sub(r"(jr|sr|iii|ii|iv)$", "", norm)].append(who)
                    squads[who] = str(team["team"]["id"])
        score = Counter()
        threes = Counter()
        clubscore = Counter()
        records = defaultdict(list)
        worries = []
        seen = set()
        for play in summary["plays"]:
            if play["period"]["number"] > 3 or not play.get("scoringPlay"):
                continue
            v = play.get("scoreValue")
            part = play.get("participants", [])
            clock = play.get("wallclock")
            ab = str(play.get("team", {}).get("id", ""))
            if v not in (1, 2, 3) or not part or ab not in club:
                worries.append("unidentified_scoring_play")
                continue
            pid = str(part[0].get("athlete", {}).get("id", ""))
            if play["id"] in seen:
                worries.append("duplicate_scoring_play_id")
                continue
            seen.add(play["id"])
            if squads.get(pid) != ab:
                worries.append("scorer_team_identity_unconfirmed")
                continue
            if (
                not clock
                or datetime.fromisoformat(clock).timestamp() > g["decision_ts"]
            ):
                worries.append("not_on_time_in_espn_wallclock")
                continue
            score[pid] += v
            threes[pid] += int(v == 3)
            clubscore[ab] += v
            records[pid].append(
                {
                    "id": play["id"],
                    "period": play["period"]["number"],
                    "game_clock": play["clock"]["displayValue"],
                    "wall": clock,
                    "points": v,
                    "text": play["text"],
                }
            )
        if (clubscore[teams["home"]], clubscore[teams["away"]]) != (
            g["q3_home_score"],
            g["q3_away_score"],
        ):
            worries.append("team_score_check_failed")
        if g["q3_end_ts"] is None:
            worries.append("missing_nba_q3_clock")
        idmap = Counter()
        temp = []
        for pid, p in g["players"].items():
            norm = namekey(p["name"].replace("ø", "o"))
            matches = direct[p["team"], norm]
            how = "direct"
            if not matches:
                matches = trims[p["team"], re.sub(r"(jr|sr|iii|ii|iv)$", "", norm)]
                how = "unique_team_suffix"
            ep = matches[0] if len(matches) == 1 else None
            if ep:
                idmap[ep] += 1
            temp.append((pid, p, ep, how))
        for pid, p, ep, how in temp:
            row = {
                "game_suffix": g["game_suffix"],
                "nba_id": pid,
                "name": p["name"],
                "team": p["team"],
                "nba_points": p["points_q3"],
                "nba_threes": p["threes_q3"],
                "espn_id": ep,
                "espn_points": score[ep] if ep else None,
                "espn_threes": threes[ep] if ep else None,
                "name_match": how if ep else None,
                "espn_game_id": eid,
            }
            status = (
                "missing_corroboration"
                if worries or not ep or idmap[ep] != 1
                else "confirmed"
                if (p["points_q3"], p["threes_q3"]) == (score[ep], threes[ep])
                else "positive_disagreement"
            )
            row["status"] = status
            checked.append(row)
            if status == "positive_disagreement":
                credit_lists[g["game_suffix"] + "_" + pid] = records[ep]
        gamechecks.append(
            {
                "game_suffix": g["game_suffix"],
                "espn_game_id": eid,
                "espn_raw_body_sha256": ref["sha256"],
                "unique_q3_scoring_actions": len(seen),
                "flags": worries,
            }
        )
    checked.sort(key=lambda r: (r["game_suffix"], r["nba_id"]))
    dif = [r for r in checked if r["status"] == "positive_disagreement"]
    # Keep the primary mask as a flat, stable array keyed by game and NBA person ID.
    out = source / "vendor-q3-disagreements.json"
    text = json.dumps(dif, indent=2, sort_keys=True) + "\n"
    if out.exists() and out.read_text() != text:
        raise ValueError("Existing source mask differs")
    out.write_text(text)
    save(
        source / "vendor-q3-checks.json.gz",
        {
            "players": checked,
            "games": sorted(gamechecks, key=lambda r: r["game_suffix"]),
            "differing_scorer_plays": credit_lists,
        },
    )
    return dif, Counter(r["status"] for r in checked)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=CACHE)
    p.add_argument("--espn-index", type=Path, default=ESPN)
    p.add_argument("--source", type=Path, default=OUT)
    a = p.parse_args()
    d, c = compare(a.cache, a.espn_index, a.source)
    print(c, sha((a.source / "vendor-q3-disagreements.json").read_bytes()))
