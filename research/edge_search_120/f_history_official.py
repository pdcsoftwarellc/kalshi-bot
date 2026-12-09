"""Check the fixed ESPN selections against two published extracts of the NBA's own feeds."""

from __future__ import annotations
import argparse
import hashlib
from collections import Counter, defaultdict
from datetime import date
import statistics
import httpx
import pyarrow.parquet as pq
from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.f_history_source import OUT, CACHE, ALIAS
from research.edge_search_120.f_history_intents import canonical, RULE
from research.edge_search_120.f_history_recorder import clock_seconds

SOURCES = {
    0: (
        "https://github.com/ramirobentes/nba_data/releases/download/pbp/pbp_regular_2027.parquet",
        "4d6dea5d148165aedbb197e367448201578e2c066784bd1f5f1282f99fdabaf5",
        "2026-12-07T12:43:56Z",
        "https://api.github.com/repos/ramirobentes/nba_data/releases/assets/845520043",
    ),
    2: (
        "https://basketball-data.billmill.org/nba/stats/game_events/season=2027/data.parquet",
        "0e5df97a744ac71aed2622d3ccd5c179b287b1f69785bf32e9689dbafab8b025",
        "2026-12-07T16:45:03Z",
        "https://github.com/llimllib/nba_data",
    ),
}


def source(i, fetch):
    url, sha, published, at = SOURCES[i]
    p = CACHE / f"nba_mirror_{i}.parquet"
    if fetch and not p.exists():
        t = httpx.get(url, follow_redirects=True, timeout=30)
        t.raise_for_status()
        if hashlib.sha256(t.content).hexdigest() != sha:
            raise ValueError("Upstream changed; use pinned compact official inputs")
        p.write_bytes(t.content)
    if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != sha:
        raise ValueError("Pinned NBA source unavailable; use compact official inputs")
    return p


def extract(fetch=False):
    rows = load(OUT / "primary_opportunities.json.gz")
    espn = load(OUT / "espn.json.gz")
    official = pq.read_table(
        source(0, fetch),
        filters=[
            ("game_date", ">=", date(2026, 11, 21)),
            ("game_date", "<=", date(2026, 12, 6)),
        ],
        columns=[
            "game_date",
            "game_id",
            "team_home",
            "team_away",
            "event_num",
            "number_event",
            "team_abb",
            "period",
            "clock",
            "player1_name",
            "description",
            "shot_pts",
            "hs",
            "vs",
            "time_actual",
        ],
    ).to_pylist()
    keyed = defaultdict(list)
    for p in official:
        key = (
            p["game_date"].isoformat(),
            ALIAS.get(p["team_away"], p["team_away"])
            + ALIAS.get(p["team_home"], p["team_home"]),
        )
        keyed[key].append(p)
    bygame = {
        r["event"]: keyed.get((r["date"], r["event"].partition("-")[2][7:]), [])
        for r in rows
    }
    gameids = {p[0]["game_id"] for p in bygame.values() if p}
    series = pq.read_table(
        source(2, fetch),
        filters=[("game_id", "in", list(gameids))],
        columns=[
            "game_id",
            "action_id",
            "action_number",
            "period",
            "time",
            "team_id",
            "person_id",
            "pts",
            "home_score",
            "away_score",
            "matches_box_score",
            "description",
        ],
    ).to_pylist()
    sgame = defaultdict(list)
    for p in series:
        sgame[p["game_id"]].append(p)
    result = {}
    missing_identities = []
    listings = load(OUT / "listings.json.gz")
    for r in rows:
        e = r["event"]
        cluster = sorted(bygame[e], key=lambda p: p["number_event"])
        official_ids = {p["game_id"] for p in cluster}
        if len(official_ids) != 1:
            result[e] = {"status": "ambiguous_or_missing_game"}
            continue
        espn_roster = {canonical(name["name"]) for name in espn[e]["box"].values()}
        credited_names = {
            canonical(p["player1_name"].partition(" ")[2]): p["player1_name"]
            for p in cluster
            if p["player1_name"] and p["shot_pts"]
        }
        for listing in listings[e]["listings"]:
            name, strike = RULE.match(listing["rules_primary"]).groups()
            who = canonical(name)
            if who in espn_roster:
                continue
            source_name = credited_names.get(who)
            if source_name is None and who.endswith("jr"):
                source_name = credited_names.get(who[:-2])
            target_total = 0
            times = []
            if source_name is not None:
                for action in cluster:
                    if action["player1_name"] != source_name:
                        continue
                    prior = target_total
                    target_total += int(action["shot_pts"] or 0)
                    if (
                        action["period"] >= 3
                        and prior < int(strike) + 3 <= target_total
                    ):
                        times.append(
                            {
                                "action_number": action["event_num"],
                                "wall_minus_selected_seconds": round(
                                    action["time_actual"].timestamp() - r["wall_ts"], 3
                                ),
                            }
                        )
            missing_identities.append(
                {
                    "event": e,
                    "ticker": listing["ticker"],
                    "listed_name": name,
                    "matched_nba_scoring_name": source_name,
                    "strike": int(strike),
                    "candidate_buffered_crosses": times,
                }
            )
        gameid = next(iter(official_ids))
        sg = sorted(sgame[gameid], key=lambda p: p["action_id"])
        no = int(r["sequence"])
        cand = [
            p
            for p in cluster
            if int(p["event_num"]) == no
            and int(p["period"]) == r["period"]
            and abs(clock_seconds(p["clock"]) - clock_seconds(r["game_clock"])) < 1
        ]
        stats = [
            p for p in sg if p["action_number"] == no and p["period"] == r["period"]
        ]
        if len(cand) != 1 or len(stats) != 1:
            result[e] = {
                "status": "unmatched_official_action",
                "nba_game_id": gameid,
                "cdn_matches": len(cand),
                "stats_matches": len(stats),
            }
            continue
        p = cand[0]
        s = stats[0]
        raw = next(v for v in espn[e]["plays"] if v["id"] == r["play_id"])
        target = {
            g["player1_name"].partition(" ")[0]
            for g in cluster
            if g.get("player1_name")
            and canonical(g["player1_name"].partition(" ")[2]) == canonical(r["scorer"])
        }
        name = p.get("player1_name") or ""
        pid, _, person = name.partition(" ")
        scored_by = [str(s["person_id"]), pid]
        sel = next(iter(target)) if len(target) == 1 else None
        prior_cdn = [
            [int(z["event_num"]), int(z["shot_pts"])]
            for z in cluster
            if z["number_event"] < p["number_event"]
            and z["player1_name"]
            and z["player1_name"].partition(" ")[0] == sel
            and z["shot_pts"]
        ]
        prior_stats = [
            [z["action_number"], int(z["pts"])]
            for z in sg
            if z["action_id"] < s["action_id"] and z["person_id"] == sel and z["pts"]
        ]
        before_cdn = sum(pts for _, pts in prior_cdn)
        before_stats = sum(pts for _, pts in prior_stats)
        after_cdn = before_cdn + (int(p["shot_pts"] or 0) if pid == sel else 0)
        after_stats = before_stats + (
            int(s["pts"] or 0) if str(s["person_id"]) == sel else 0
        )
        wall = p.get("time_actual")
        delta = wall.timestamp() - r["wall_ts"] if wall else None
        cross = bool(
            sel
            and before_cdn < r["threshold"] <= after_cdn
            and before_stats < r["threshold"] <= after_stats
        )
        result[e] = {
            "status": "both_nba_archives_matched",
            "nba_game_id": gameid,
            "nba_action_number": no,
            "nba_person_id_at_play": pid,
            "nba_stats_person_id_at_play": s["person_id"],
            "nba_scorer": person,
            "target_nba_id": sel,
            "both_agree_on_credited_player": len(set(scored_by)) == 1,
            "espn_player_matches_nba": sel == pid == str(s["person_id"]),
            "nba_cdn_target_points_before": before_cdn,
            "nba_cdn_target_points_after": after_cdn,
            "nba_stats_target_points_before": before_stats,
            "nba_cdn_prior_credit_actions": prior_cdn,
            "nba_stats_prior_credit_actions": prior_stats,
            "nba_stats_target_points_after": after_stats,
            "espn_credited_points_before": r["pts_before"],
            "espn_credited_points_after": r["pts_after"],
            "official_confirms_same_buffer_cross": cross,
            "nba_cdn_points_on_action": p["shot_pts"],
            "nba_stats_points_on_action": s["pts"],
            "nba_stats_box_matches": s["matches_box_score"],
            "public_play_timestamps": {
                "espn_wallclock": r["wall"],
                "nba_cdn_time_actual": wall.isoformat() if wall else None,
                "nba_minus_espn_seconds": round(delta, 6)
                if delta is not None
                else None,
            },
            "espn_score_pair": [raw["home"], raw["away"]],
            "official_cdn_score_pair": [p["hs"], p["vs"]],
            "official_stats_score_pair": [s["home_score"], s["away_score"]],
            "external_play_by_play": "https://www.nba.com/game/"
            + gameid
            + "/play-by-play",
            "cdn_action_ordinal": p["number_event"],
            "stats_action_ordinal": s["action_id"],
            "documented_snapshot_publication_is_post_game": True,
        }
    save(OUT / "official_correction_audit.json.gz", result)
    save(OUT / "unmatched_identity_audit.json.gz", missing_identities)
    save(
        OUT / "official_source_manifest.json",
        {
            "cdn_derived": {
                "url": SOURCES[0][0],
                "sha256": SOURCES[0][1],
                "upper_bound_utc": SOURCES[0][2],
                "object_identity": SOURCES[0][3],
            },
            "stats_derived": {
                "url": SOURCES[2][0],
                "sha256": SOURCES[2][1],
                "upper_bound_utc": SOURCES[2][2],
                "reader": SOURCES[2][3],
            },
            "filters": "101 original game IDs and preselected Q3 ESPN action. PBP archives are retrospective. No orderbook or market endpoint queried.",
        },
    )


def report():
    checks = load(OUT / "official_correction_audit.json.gz")
    got = [v for v in checks.values() if v["status"] == "both_nba_archives_matched"]
    intents = {r["event"]: r for r in load(OUT / "primary_opportunities.json.gz")}
    for event, v in checks.items():
        if v["status"] != "both_nba_archives_matched":
            continue
        thresholds = []
        for feed, credit in (
            ("nba_cdn", "nba_person_id_at_play"),
            ("nba_stats", "nba_stats_person_id_at_play"),
        ):
            before = sum(pts for _, pts in v[feed + "_prior_credit_actions"])
            after = before + (
                v[feed + "_points_on_action"] if v[credit] == v["target_nba_id"] else 0
            )
            if (
                before != v[feed + "_target_points_before"]
                or after != v[feed + "_target_points_after"]
            ):
                raise ValueError("official archive credit prefix disagrees")
            thresholds.append(before < intents[event]["threshold"] <= after)
        if all(thresholds) != v["official_confirms_same_buffer_cross"]:
            raise ValueError("buffer cross disagrees")
    delta = [
        v["public_play_timestamps"]["nba_minus_espn_seconds"]
        for v in got
        if v["public_play_timestamps"]["nba_minus_espn_seconds"] is not None
    ]
    summary = {
        "n": len(checks),
        "matched_games_actions": len(got),
        "status": dict(Counter(v["status"] for v in checks.values())),
        "exact_credit_agreement": sum(v["espn_player_matches_nba"] for v in got),
        "official_crosses_at_exact_play": sum(
            v["official_confirms_same_buffer_cross"] for v in got
        ),
        "independent_archive_agreement": sum(
            v["both_agree_on_credited_player"] for v in got
        ),
        "scorer_mismatches": [
            e for e, v in checks.items() if v.get("espn_player_matches_nba") is False
        ],
        "buffer_disagreements": [
            e
            for e, v in checks.items()
            if v.get("official_confirms_same_buffer_cross") is False
        ],
        "nba_wall_minus_espn_seconds_min_median_max": [
            min(delta),
            statistics.median(delta),
            max(delta),
        ]
        if delta
        else [],
        "official_stats_box_match_flag": sum(
            bool(v["nba_stats_box_matches"]) for v in got
        ),
    }
    espn = load(OUT / "espn.json.gz")
    ages = {}
    for e, v in checks.items():
        if not v.get("official_confirms_same_buffer_cross"):
            continue
        q = intents[e]
        points = 0
        for seq, increment in v["nba_cdn_prior_credit_actions"]:
            points += increment
            if points >= q["strike"]:
                break
        else:
            raise ValueError(
                "three-point buffered trigger requires an earlier unbuffered crossing"
            )
        play = next((p for p in espn[e]["plays"] if p["sequence"] == str(seq)), None)
        elapsed = (
            q["wall_ts"] - stamp(play["wall"]) if play and play.get("wall") else None
        )
        ages[e] = {
            "strike": q["strike"],
            "unbuffered_official_action_number": seq,
            "unbuffered_espn_event_wall": play["wall"] if play else None,
            "buffered_event_wall": q["wall"],
            "lead_seconds": elapsed,
        }
    lags = [v["lead_seconds"] for v in ages.values() if v["lead_seconds"] is not None]
    summary["lead_time_from_first_official_strike_credit_to_buffered_cross"] = {
        "observations": len(lags),
        "seconds_min_median_max": [min(lags), statistics.median(lags), max(lags)],
        "at_least_300s": sum(x >= 300 for x in lags),
    }
    save(OUT / "official_threshold_age.json.gz", ages)
    save(OUT / "official_summary.json", summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--extract", action="store_true")
    p.add_argument("--fetch", action="store_true")
    args = p.parse_args()
    if args.extract or args.fetch:
        extract(args.fetch)
    report()
