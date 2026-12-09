"""Recompute the teammate selector from pre-announcement, season-to-date team boxes."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from statistics import mean
from zoneinfo import ZoneInfo

from .common import NBA, ROOT, get, write

NY = ZoneInfo("America/New_York")
SOURCES = ROOT / "data/paper/injury-sources"


def game_box(game):
    cached = SOURCES / f"box-{game}.json"
    if cached.exists():
        return json.loads(cached.read_text())
    return get(NBA + "summary", event=game)["boxscore"]["players"]


def evaluate(team, date, absent, control):
    schedule = get(NBA + f"teams/{team}/schedule", season=2027)["events"]
    ids = [
        e["id"]
        for e in sorted(schedule, key=lambda e: e["date"])
        if datetime.fromisoformat(e["date"]).astimezone(NY).date().isoformat() < date
        and e["seasonType"]["type"] == 2
        and e["competitions"][0]["status"]["type"]["completed"]
    ]
    games, roster = [], set()
    with ThreadPoolExecutor(4) as pool:
        for box in pool.map(game_box, ids):
            group = next(t for t in box if t["team"]["id"] == team)["statistics"][0]
            slots = group["keys"]
            roster = set()
            players = {}
            for a in group["athletes"]:
                name = a["athlete"]["displayName"]
                roster.add(name)
                played = (
                    a["stats"]
                    and not a["didNotPlay"]
                    and a["stats"][slots.index("minutes")] != "--"
                )
                players[name] = (
                    (
                        float(a["stats"][slots.index("minutes")]),
                        int(
                            a["stats"][
                                slots.index("fieldGoalsMade-fieldGoalsAttempted")
                            ].split("-")[1]
                        ),
                    )
                    if played
                    else (0, 0)
                )
            games.append(players)
    groups = {
        key: [i for i, g in enumerate(games) if (g.get(absent, (0, 0))[0] > 0) == key]
        for key in (True, False)
    }
    ranking = []
    if all(groups.values()):
        for name in sorted(roster - {absent}):
            # Compare only games in which this teammate belonged to this team.
            samples = [
                [games[i][name] for i in groups[k] if name in games[i]]
                for k in (False, True)
            ]
            if all(samples):
                minutes, attempts = (
                    mean(x[j] for x in samples[0]) - mean(x[j] for x in samples[1])
                    for j in (0, 1)
                )
                if minutes > 0 and attempts > 0:
                    ranking.append(
                        {
                            "player": name,
                            "minutes_gain": minutes,
                            "attempts_gain": attempts,
                        }
                    )
    ranking.sort(key=lambda x: (-x["attempts_gain"], -x["minutes_gain"], x["player"]))
    return {
        "day": date,
        "team": team,
        "out": absent,
        "control": control,
        "present_games": len(groups[True]),
        "absent_games": len(groups[False]),
        "absence_ids": [ids[i] for i in groups[False]],
        "ranking": ranking,
        "prior_game_ids": ids,
    }


if __name__ == "__main__":
    cases = [
        ("19", "2026-11-28", "Anthony Black", "Franz Wagner"),
        ("22", "2026-12-05", "Jrue Holiday", "Deni Avdija"),
        ("16", "2026-12-06", "Jaden McDaniels", "Ayo Dosunmu"),
    ]
    rows = [evaluate(*case) for case in cases]
    write("nba-selector.json", rows)
    print(
        [
            (r["out"], r["present_games"], r["absent_games"], r["ranking"][:3])
            for r in rows
        ]
    )
