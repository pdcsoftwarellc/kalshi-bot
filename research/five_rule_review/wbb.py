"""Match the original orders to ESPN games, prior scoring leaders and foul substitutions."""

import json
from collections import defaultdict
from datetime import datetime
from statistics import mean
from zoneinfo import ZoneInfo

from .common import RAW, ROOT, write

CUTOFF = 1796774400
NY = ZoneInfo("America/New_York")
ALIASES = {
    "LINW": "LIN",
    "OKLA": "OU",
    "MCNS": "MCN",
    "MIZZ": "MIZ",
    "BSU": "BOIS",
    "MTU": "MTSU",
    "MOSU": "MOST",
}
BASE = ROOT / "research/results/edge-search-120/wcbb_execution"


def read(path):
    return json.loads(path.read_text())


def inventory():
    rows = []
    for o in read(ROOT / "data/paper/state.json")["orders"]:
        live = o.get("live", {})
        if (
            o["rule"] != "wcbb_low_rel15"
            or not live.get("order_id")
            or o.get("settled_at", float("inf")) > CUTOFF
        ):
            continue
        label = o["event"].split("-")[1]
        date = datetime.strptime(label[:7], "%y%b%d").strftime("%Y%m%d")
        yes = o["ticker"].split("-")[-1]
        no = (
            label[7:].removeprefix(yes)
            if label[7:].startswith(yes)
            else label[7:].removesuffix(yes)
        )
        teams = [ALIASES.get(t, t) for t in (yes, no)]
        assert o["side"] == "no"
        for e in read(RAW / f"wbb-board-{date}.json")["events"]:
            by_team = {
                v["team"]["abbreviation"]: v["team"]["id"]
                for v in e["competitions"][0]["competitors"]
            }
            if set(teams) == set(by_team):
                rows.append(
                    {
                        "event": o["event"],
                        "date": date,
                        "ticker": o["ticker"],
                        "espn": e["id"],
                        "team": by_team[teams[1]],
                        "placed": o["placed"],
                        "proxy_fill": o.get("filled_at"),
                        "filled": live["filled"],
                        "price": o["price"],
                        "settled": o["settled_at"],
                        "payout": 100 * o["payout"],
                        "control_cash": round(100 * live["pnl"] / live["filled"], 6)
                        if live["filled"]
                        else 0,
                    }
                )
                break
        else:
            raise ValueError(o["event"])
    return rows


def prior_ids(r):
    schedule = read(RAW / ("wbb-schedule-" + r["team"] + ".json"))["events"]
    return [
        e["id"]
        for e in sorted(schedule, key=lambda event: event["date"])
        if e["seasonType"]["type"] == 2
        and e["competitions"][0]["status"]["type"]["completed"]
        and datetime.fromisoformat(e["date"]).astimezone(NY).strftime("%Y%m%d")
        < r["date"]
    ]


def group(game, team):
    summary = read(RAW / f"wbb-box-{game}.json")
    return next(
        (
            g["statistics"][0]
            for g in summary.get("boxscore", {}).get("players", [])
            if g["team"]["id"] == team and g.get("statistics")
        ),
        None,
    )


def foul_windows(r):
    prior = prior_ids(r)
    scores = defaultdict(list)
    roster = set()
    for game in prior:
        box = group(game, r["team"])
        if not box or not box.get("athletes"):
            return {"missing": "prior box score", "game": game}
        roster = set()
        for a in box["athletes"]:
            aid = a["athlete"]["id"]
            roster.add(aid)
            if a.get("stats") and not a["didNotPlay"]:
                pts = a["stats"][box["keys"].index("points")]
                if pts.isdigit():
                    scores[aid].append(int(pts))
    ranked = sorted((-mean(scores[i]), i) for i in roster if scores[i])
    if not ranked or len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        return {"missing": "no unique leader"}
    ppg, leader = ranked[0]
    game = read(RAW / ("wbb-box-" + r["espn"] + ".json"))
    target = group(r["espn"], r["team"])
    player = (
        next((a for a in target["athletes"] if a["athlete"]["id"] == leader), None)
        if target
        else None
    )
    plays = game.get("plays", [])
    report = {
        "ppg": -ppg,
        "prior_games": len(prior),
        "leader_id": leader,
        "leader": player["athlete"]["displayName"] if player else None,
    }
    if not player or not plays:
        return dict(**report, missing="game play-by-play or leader identity")
    if player["didNotPlay"]:
        return dict(**report, windows=[], official_fouls=0)
    if "fouls" not in target["keys"] or not player["stats"]:
        return dict(**report, missing="leader box fouls")
    total = int(player["stats"][target["keys"].index("fouls")])
    if (
        not any(p.get("type", {}).get("text") == "Substitution" for p in plays)
        and total >= 2
    ):
        return dict(**report, missing="substitution feed", official_fouls=total)
    windows = []
    count = 0
    stops = {}
    start = None
    for p in sorted(plays, key=lambda p: int(p["sequenceNumber"])):
        if not any(
            a.get("athlete", {}).get("id") == leader for a in p.get("participants", [])
        ):
            continue
        period = p["period"]["number"]
        k = (period, p["clock"]["displayValue"])
        kind = p["type"]["text"]
        if kind in (
            "PersonalFoul",
            "Offensive Foul",
            "ShootingFoul",
            "FlagrantFoul",
            "TechnicalFoul",
            "Technical Foul",
        ) or p["text"].startswith("Foul on "):
            count += 1
            if count >= (2 if period <= 2 else 4):
                stops[k] = p.get("wallclock")
        if "subbing out" in p["text"] and k in stops and start is None:
            if not p.get("wallclock") or not stops[k]:
                return dict(**report, missing="unstamped exit")
            start = (
                max(
                    datetime.fromisoformat(t).timestamp()
                    for t in (p["wallclock"], stops[k])
                )
                + 2
            )
        if start is not None and "subbing in" in p["text"]:
            if not p.get("wallclock"):
                return dict(**report, missing="unstamped return")
            end = datetime.fromisoformat(p["wallclock"]).timestamp() + 2
            if end <= start:
                return dict(**report, missing="nonmonotone substitution clocks")
            windows.append((start, end))
            start = None
    if count != total:
        return dict(
            **report,
            missing="foul count mismatch",
            observed_fouls=count,
            official_fouls=total,
        )
    if start is not None:
        windows.append((start, r["settled"]))
    return dict(**report, windows=windows, official_fouls=total)


if __name__ == "__main__":
    rows = inventory()
    for r in rows:
        r.update(foul_windows(r))
    write("wcbb-orders.json", rows)
    for r in rows:
        print(
            r["event"],
            r.get("missing", "ok"),
            r.get("leader"),
            len(r.get("windows", [])),
            r["control_cash"],
            [
                (
                    round((s - r["proxy_fill"]) / 60, 1),
                    round((e - r["proxy_fill"]) / 60, 1),
                )
                for s, e in r.get("windows", [])
                if r["proxy_fill"]
            ],
        )
