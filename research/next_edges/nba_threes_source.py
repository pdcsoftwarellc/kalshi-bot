"""Offline Q3 scoring and elapsed-clock reconstruction from pinned NBA/ESPN archives."""

import argparse
import gzip
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/raw/edge-search-120-f-history"
ESPN = ROOT / "research/results/edge-search-120/f_history/espn_requests.json.gz"
OUT = ROOT / "research/results/nba-threes-history/source"
START = date(2026, 11, 21)
END = date(2026, 12, 6)
PINS = {
    "nba_mirror_0.parquet": (
        "4d6dea5d148165aedbb197e367448201578e2c066784bd1f5f1282f99fdabaf5",
        "https://github.com/ramirobentes/nba_data/releases/download/pbp/pbp_regular_2027.parquet",
        "2026-12-07T12:43:56Z",
    ),
    "nba_mirror_2.parquet": (
        "0e5df97a744ac71aed2622d3ccd5c179b287b1f69785bf32e9689dbafab8b025",
        "https://basketball-data.billmill.org/nba/stats/game_events/season=2027/data.parquet",
        "2026-12-07T16:45:03Z",
    ),
}
ALIASES = {
    "GS": "GSW",
    "NY": "NYK",
    "NO": "NOP",
    "SA": "SAS",
    "UTAH": "UTA",
    "WSH": "WAS",
    "PHO": "PHX",
    "BRK": "BKN",
}
CENTRAL_EASTERN = ZoneInfo("America/New_York")
CDN = [
    "game_date",
    "game_id",
    "team_home",
    "team_away",
    "number_event",
    "event_num",
    "period",
    "clock",
    "action_type",
    "sub_type",
    "shot_result",
    "shot_pts",
    "team_abb",
    "player1_name",
    "lineup_home",
    "lineup_away",
    "secs_played",
    "hs",
    "vs",
    "time_actual",
    "description",
]
STATS = [
    "game_id",
    "action_id",
    "action_number",
    "period",
    "action_type",
    "sub_type",
    "shot_result",
    "is_field_goal",
    "shot_value",
    "pts",
    "person_id",
    "team_id",
    "home_team_id",
    "away_team_id",
    "away_score",
    "home_score",
    "matches_box_score",
]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, obj):
    b = json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    if path.suffix == ".gz":
        b = gzip.compress(b, mtime=0)
    path.write_bytes(b)


def team(x):
    return ALIASES.get(x, x)


def namekey(name):
    s = unicodedata.normalize("NFKD", name)
    return re.sub(r"[^a-z0-9]", "", s.encode("ascii", "ignore").decode().lower())


def identity(raw):
    if not raw:
        return None
    pid, _, name = raw.partition(" ")
    return (pid, name) if pid.isdigit() and name else None


def espn_inputs(cache, manifest):
    ref = json.loads(gzip.decompress(manifest.read_bytes()))
    records = {}
    sources = {}
    scheduled = set()
    for key, r in ref.items():
        path = cache / (key + ".json.gz")
        body = gzip.decompress(path.read_bytes())
        assert sha(body) == r["sha256"]
        obj = json.loads(body)
        sources[key] = {
            "url": r["url"],
            "params": r["params"],
            "raw_sha256": r["sha256"],
        }
        if r["url"].endswith("scoreboard"):
            for ev in obj.get("events", []):
                comp = ev["competitions"][0]
                d = (
                    datetime.fromisoformat(comp["date"])
                    .astimezone(CENTRAL_EASTERN)
                    .date()
                )
                if START <= d <= END:
                    tm = {
                        x["homeAway"]: team(x["team"]["abbreviation"])
                        for x in comp["competitors"]
                    }
                    scheduled.add((d.isoformat(), tm["away"], tm["home"]))
            continue
        if not r["url"].endswith("/summary"):
            continue
        comp = obj["header"]["competitions"][0]
        d = datetime.fromisoformat(comp["date"]).astimezone(CENTRAL_EASTERN).date()
        tm = {
            x["homeAway"]: team(x["team"]["abbreviation"]) for x in comp["competitors"]
        }
        key_game = (d.isoformat(), tm["away"], tm["home"])
        assert key_game not in records
        boxes = {}
        for group in obj["boxscore"]["players"]:
            ab = team(group["team"]["abbreviation"])
            for group_stats in group["statistics"]:
                labels = group_stats["labels"]
                for a in group_stats["athletes"]:
                    player = a["athlete"]
                    vals = dict(zip(labels, a["stats"], strict=False))
                    if "PTS" not in vals or "3PT" not in vals:
                        continue
                    boxes[ab, namekey(player["displayName"])] = (
                        player["id"],
                        int(vals["PTS"]),
                        int(vals["3PT"].split("-")[0]),
                    )
        end = [
            p.get("wallclock")
            for p in obj.get("plays", [])
            if p.get("period", {}).get("number") == 3
            and "end of the 3rd quarter" in (p.get("text") or "").lower()
            and p.get("wallclock")
        ]
        end = sorted(set(end))
        records[key_game] = {
            "id": str(obj["header"]["id"]),
            "box": boxes,
            "ends": end,
            "key": key,
        }
    return records, sources, scheduled


def reconstruct(game, secondary, espn):
    rows = sorted(game, key=lambda r: r["number_event"])
    first = rows[0]
    d = first["game_date"]
    away, home = team(first["team_away"]), team(first["team_home"])
    ends = [
        r
        for r in rows
        if r["period"] == 3
        and r["action_type"] == "period"
        and r["sub_type"] == "end"
        and r["clock"] == "00:00.00"
    ]
    markers = {(r["time_actual"], r["hs"], r["vs"]) for r in ends}
    clock = next(iter(markers))[0] if len(markers) == 1 else None
    ts = clock.timestamp() if clock else None
    decision = math.ceil(ts / 60) * 60 if ts is not None else None
    game_flags = []
    if clock is None:
        game_flags.append("missing_or_ambiguous_q3_end")
    if not secondary:
        game_flags.append("missing_secondary_q3_feed")
    # Public archive play times are retrospective. No presence of a late or final-only player authorizes a Q3 entry.
    all_names = defaultdict(set)
    early_names = defaultdict(set)
    pos = defaultdict(set)
    early_teams = defaultdict(set)
    evidence = defaultdict(set)
    pts = Counter()
    threes = Counter()
    qpts = Counter()
    q3pm = Counter()
    qsec = defaultdict(set)
    team_q = Counter()
    team_final = Counter()
    scoreids = Counter()
    early_scoring = set()
    late_q = 0
    miss_wall = 0
    ambiguous_points = False
    q4_times = []
    for r in rows:
        early = r["period"] <= 3
        tick = r["time_actual"]
        when = tick.timestamp() if tick else None
        if (
            r["period"] == 4
            and r["action_type"] == "period"
            and r["sub_type"] == "start"
            and when is not None
        ):
            q4_times.append(when)
        for where, ab in (("lineup_home", home), ("lineup_away", away)):
            for raw in (r[where] or "").split(", "):
                ident = identity(raw)
                if not ident:
                    continue
                pid, name = ident
                all_names[pid].add(name)
                pos[pid].add(ab)
                if (
                    early
                    and when is not None
                    and decision is not None
                    and when <= decision
                ):
                    early_names[pid].add(name)
                    early_teams[pid].add(ab)
                    if r["secs_played"] and r["secs_played"] > 0:
                        evidence[pid].add("positive_playing_interval")
                        qsec[pid].add(when)
        points = int(r["shot_pts"] or 0)
        if not points:
            continue
        scored = identity(r["player1_name"])
        ab = team(r["team_abb"])
        if not scored or ab not in (home, away):
            if early:
                ambiguous_points = True
            continue
        pid, name = scored
        all_names[pid].add(name)
        pos[pid].add(ab)
        assert (
            points in (1, 2, 3)
            and r["shot_result"] == "Made"
            and r["action_type"] == {1: "freethrow", 2: "2pt", 3: "3pt"}[points]
        )
        pts[pid] += points
        threes[pid] += int(points == 3)
        team_final[ab] += points
        if early:
            scoreids[int(r["event_num"])] += 1
            early_scoring.add((int(r["event_num"]), pid, ab, points))
            qpts[pid] += points
            q3pm[pid] += int(points == 3)
            team_q[ab] += points
            if when is None:
                miss_wall += 1
            elif decision is not None and when > decision:
                late_q += 1
            else:
                early_names[pid].add(name)
                early_teams[pid].add(ab)
                if points in (2, 3):
                    evidence[pid].add("made_field_goal")
                    qsec[pid].add(when)
    if miss_wall:
        game_flags.append("unknown_q3_credit_clock")
    if late_q:
        game_flags.append("q3_credit_wall_after_decision")
    if ambiguous_points:
        game_flags.append("unattributed_q3_credit")
    if any(n != 1 for n in scoreids.values()):
        game_flags.append("duplicate_q3_score_action")
    if clock is not None and (team_q[home], team_q[away]) != (
        ends[0]["hs"],
        ends[0]["vs"],
    ):
        game_flags.append("q3_team_score_mismatch")
    secq = Counter()
    sec3 = Counter()
    secfinal = Counter()
    secfinal3 = Counter()
    secactions = set()
    check_box = set()
    for r in secondary:
        check_box.add(r["matches_box_score"])
        points = int(r["pts"] or 0)
        if not points:
            continue
        pid = str(r["person_id"])
        ab = (
            home
            if r["team_id"] == r["home_team_id"]
            else away
            if r["team_id"] == r["away_team_id"]
            else None
        )
        if not ab:
            if r["period"] <= 3:
                game_flags.append("unattributed_secondary_q3_credit")
            continue
        three = int(points == 3 and r["is_field_goal"] and r["shot_result"] == "Made")
        secfinal[pid] += points
        secfinal3[pid] += three
        if r["period"] <= 3:
            secq[pid] += points
            sec3[pid] += three
            secactions.add((int(r["action_number"]), pid, ab, points))
    conflicts = early_scoring.symmetric_difference(secactions)
    conflict_players = {s[1] for s in conflicts}
    end4 = next(
        (r for r in reversed(rows) if r["action_type"] in ("game", "period")), rows[-1]
    )
    players = {}
    espn_boxes = dict(espn["box"]) if espn else {}
    for pid in sorted(set(all_names) | set(secq)):
        names = early_names.get(pid) or all_names[pid]
        teams = early_teams.get(pid) or pos[pid]
        player_name = next(iter(names)) if len(names) == 1 else None
        ab = next(iter(teams)) if len(teams) == 1 else None
        flags = []
        if not evidence[pid]:
            flags.append("no_verified_q3_entry")
        if len(early_names[pid]) != 1 or len(early_teams[pid]) != 1:
            flags.append("ambiguous_or_missing_q3_identity")
        if qpts[pid] != secq[pid] or q3pm[pid] != sec3[pid]:
            flags.append("q3_secondary_totals_disagree")
        if pid in conflict_players:
            flags.append("q3_scoring_action_disagreement")
        ckey = namekey(player_name) if player_name else ""
        box = espn_boxes.get((ab, ckey))
        match_type = "exact_normalized_name" if box else None
        if box is None and ckey:

            def unsuffix(x):
                return re.sub(r"(?:jr|sr|iii|ii|iv)$", "", x)

            options = [
                b
                for (team_, k), b in espn_boxes.items()
                if team_ == ab and unsuffix(k) == unsuffix(ckey)
            ]
            if len(options) == 1:
                box = options[0]
                match_type = "unique_normalized_suffix"
        players[pid] = {
            "name": player_name,
            "team": ab,
            "entered_q3": bool(evidence[pid]),
            "entered_evidence": sorted(evidence[pid]),
            "first_observed_on_court_ts": min(qsec[pid], default=None),
            "points_q3": qpts[pid],
            "threes_q3": q3pm[pid],
            "usable_for_selection": not game_flags and not flags,
            "selection_flags": flags,
            "secondary_q3_points": secq[pid],
            "secondary_q3_threes": sec3[pid],
            "points_final": pts[pid],
            "threes_final": threes[pid],
            "secondary_final_points": secfinal[pid],
            "secondary_final_threes": secfinal3[pid],
            "final_secondary_agrees": (pts[pid], threes[pid])
            == (secfinal[pid], secfinal3[pid])
            if secondary
            else None,
            "espn_final_box_points": box[1] if box else None,
            "espn_final_box_threes": box[2] if box else None,
            "espn_final_box_match": match_type,
            "final_espn_agrees": (pts[pid], threes[pid]) == (box[1], box[2])
            if box
            else None,
        }
    espend = espn["ends"] if espn else []
    et = datetime.fromisoformat(espend[0]).timestamp() if len(espend) == 1 else None
    return {
        "nba_game_id": first["game_id"],
        "date": d.isoformat(),
        "away": away,
        "home": home,
        "game_suffix": d.strftime("%y%b%d").upper() + away + home,
        "q3_end_ts": ts,
        "q3_end_utc": clock.isoformat() if clock else None,
        "decision_ts": decision,
        "arrival_ts": decision + 60 if decision is not None else None,
        "usable_for_selection": not game_flags,
        "status": "ok" if not game_flags else "ambiguous_q3_state",
        "selection_flags": sorted(set(game_flags)),
        "q3_end_records": len(ends),
        "distinct_end_time_score": len(markers),
        "q3_end_action_numbers": [int(r["event_num"]) for r in ends],
        "q3_home_score": team_q[home],
        "q3_away_score": team_q[away],
        "primary_q3_credit_count": len(early_scoring),
        "q3_source_credit_disagreement": [list(s) for s in sorted(conflicts)],
        "unclocked_q3_credits": miss_wall,
        "q3_credits_after_decision": late_q,
        "q4_start_ts": min(q4_times, default=None),
        "official_final_team_scores_agree": (team_final[home], team_final[away])
        == (end4["hs"], end4["vs"]),
        "nba_stats_final_box_flag_values": sorted(str(v) for v in check_box),
        "espn_game_id": espn["id"] if espn else None,
        "espn_q3_end_utc_values": espend,
        "espn_minus_nba_end_seconds": round(et - ts, 3)
        if et is not None and ts is not None
        else None,
        "espn_end_same_ceiling_minute": math.ceil(et / 60) * 60 == decision
        if et is not None and decision is not None
        else None,
        "actual_first_receipt_ts": None,
        "players": players,
    }


def main(cache, espn_manifest, out):
    out.mkdir(parents=True, exist_ok=True)
    if (
        sha(espn_manifest.read_bytes())
        != "15b99126fcbf3d0b0b6fdc19c1598de4c03c97c115fd45ca790b4c2dc0a4bb0d"
    ):
        raise ValueError("Pinned ESPN source index changed")
    source = {}
    for name, (h, url, pub) in PINS.items():
        path = cache / name
        if sha(path.read_bytes()) != h:
            raise ValueError(f"Pinned source hash changed for {name}")
        source[name] = {"sha256": h, "url": url, "publication_utc": pub}
    cdn = pq.read_table(
        cache / "nba_mirror_0.parquet",
        columns=CDN,
        filters=[("game_date", ">=", START), ("game_date", "<=", END)],
    ).to_pylist()
    groups = defaultdict(list)
    by_stats = defaultdict(list)
    for r in cdn:
        groups[r["game_id"]].append(r)
    stats = pq.read_table(
        cache / "nba_mirror_2.parquet",
        columns=STATS,
        filters=[("game_id", "in", list(groups))],
    ).to_pylist()
    for r in stats:
        by_stats[r["game_id"]].append(r)
    espn, espn_refs, scheduled = espn_inputs(cache, espn_manifest)
    games = {}
    cdnkeys = set()
    for gid, rows in sorted(groups.items()):
        first = rows[0]
        date_ = first["game_date"].isoformat()
        home = team(first["team_home"])
        away = team(first["team_away"])
        key = (date_, away, home)
        assert key not in cdnkeys
        cdnkeys.add(key)
        games["_".join(key)] = reconstruct(rows, by_stats[gid], espn.get(key))
    game_rows = list(games.values())
    players = [p for g in game_rows for p in g["players"].values()]
    comparisons = [
        g["espn_minus_nba_end_seconds"]
        for g in game_rows
        if g["espn_minus_nba_end_seconds"] is not None
    ]
    coverage = {
        "start": START.isoformat(),
        "end": END.isoformat(),
        "nba_games": len(groups),
        "nba_stats_games": len(by_stats),
        "espn_cached_summaries": len(espn),
        "espn_scoreboard_fixtures": len(scheduled),
        "nba_missing_from_espn_scoreboards": sorted(cdnkeys - scheduled),
        "espn_scoreboard_unmatched_nba": sorted(scheduled - cdnkeys),
        "games_usable": sum(g["usable_for_selection"] for g in game_rows),
        "usable_player_games": sum(p["usable_for_selection"] for p in players),
        "verified_entered_player_games": sum(p["entered_q3"] for p in players),
        "all_player_games": len(players),
        "q3_clock_games": sum(g["q3_end_ts"] is not None for g in game_rows),
        "duplicate_identical_marker_games": sum(
            g["q3_end_records"] > 1 and g["distinct_end_time_score"] == 1
            for g in game_rows
        ),
        "any_secondary_q3_credit_conflict_games": sum(
            bool(g["q3_source_credit_disagreement"]) for g in game_rows
        ),
        "game_selection_flags": Counter(
            flag for g in game_rows for flag in g["selection_flags"]
        ),
        "player_selection_flags": Counter(
            flag for p in players for flag in p["selection_flags"]
        ),
        "final_espn_agreement": Counter(str(p["final_espn_agrees"]) for p in players),
        "final_secondary_agreement": Counter(
            str(p["final_secondary_agrees"]) for p in players
        ),
        "final_team_agreement": Counter(
            str(g["official_final_team_scores_agree"]) for g in game_rows
        ),
        "espn_q3_clocks": len(comparisons),
        "espn_clock_offset_s_min_median_max": [
            min(comparisons),
            median(comparisons),
            max(comparisons),
        ]
        if comparisons
        else None,
        "espn_q3_minute_agreement": Counter(
            str(g["espn_end_same_ceiling_minute"]) for g in game_rows
        ),
        "real_first_receipt_games": 0,
        "cdn_rows": len(cdn),
        "nba_stats_rows": len(stats),
        "source": source,
        "espn_archived_request_index_sha256": sha(espn_manifest.read_bytes()),
    }
    save(
        out / "q3.json.gz",
        {
            "schema": 1,
            "source_kind": "retrospective NBA CDN period-end action time_actual; no historical first receipt",
            "games": games,
        },
    )
    save(out / "coverage.json", coverage)
    save(out / "espn-input-refs.json.gz", espn_refs)
    files = ("coverage.json", "q3.json.gz", "espn-input-refs.json.gz")
    (out / "SHA256SUMS").write_text(
        "".join(f"{sha((out / f).read_bytes())}  {f}\n" for f in files)
    )
    print(json.dumps({k: v for k, v in coverage.items() if k != "source"}, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=CACHE)
    p.add_argument("--espn-index", type=Path, default=ESPN)
    p.add_argument("--output", type=Path, default=OUT)
    a = p.parse_args()
    main(a.cache, a.espn_index, a.output)
