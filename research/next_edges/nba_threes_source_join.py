"""Audit historical two-series identities and settled scoring without inspecting market prices."""

import argparse
import csv
import gzip
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from research.next_edges.nba_threes_source import (
    CACHE,
    ESPN,
    OUT,
    ROOT,
    namekey,
    sha,
    team,
)

MARKETS = ROOT / "research/results/nba-threes-history/markets"
# These are title/source display differences only. They require a unique same-team player observed in this fixture.
ALIASES = {
    ("MIA", "bobbyportis"): ("1626171", "bobbyportisjr"),
    ("CHA", "christianandersonjr"): ("1643515", "christiananderson"),
}
SERIES = ("KXNBAPTS", "KXNBA3PT")


def key(n):
    return namekey(n.lower().replace("ø", "o"))


def run(source, market, cache, espn_index):
    data = json.loads(gzip.decompress((source / "q3.json.gz").read_bytes()))["games"]
    games = {g["game_suffix"]: g for g in data.values()}
    boards = json.loads(gzip.decompress((market / "boards.json.gz").read_bytes()))
    ids = json.loads(gzip.decompress((market / "identity-pairs.json.gz").read_bytes()))
    dnp = {}
    for ref, item in json.loads(gzip.decompress(espn_index.read_bytes())).items():
        if not item["url"].endswith("/summary"):
            continue
        b = gzip.decompress((cache / (ref + ".json.gz")).read_bytes())
        assert sha(b) == item["sha256"]
        box = json.loads(b)
        roster = {}
        for g in box["boxscore"]["players"]:
            for s in g["statistics"]:
                for a in s["athletes"]:
                    pair = (
                        team(g["team"]["abbreviation"]),
                        key(a["athlete"]["displayName"]),
                    )
                    assert pair not in roster
                    roster[pair] = bool(a.get("didNotPlay"))
        dnp[str(box["header"]["id"])] = roster
    summary = Counter()
    by_series = defaultdict(Counter)
    identity_rows = []
    settle_exceptions = []
    uuid_ids = defaultdict(set)
    for suffix, group in sorted(ids.items()):
        g = games[suffix]
        roster = g["players"]
        cards = {}
        for se in SERIES:
            for m in boards[se + "-" + suffix]["markets"]:
                cards[m["ticker"]] = m
        for a in group:
            names, teams = a["names"], a["teams"]
            if len(names) != 1 or len(teams) != 1:
                raise ValueError("Ambiguous board instance")
            name, tm = names[0], teams[0]
            norm = key(name)
            exact = [
                (pid, p)
                for pid, p in roster.items()
                if p["team"] == tm and key(p["name"]) == norm
            ]
            how = "same_team_normalized" if len(exact) == 1 else "unmatched"
            if not exact and (tm, norm) in ALIASES:
                desired, nick = ALIASES[tm, norm]
                alt = [
                    (pid, p)
                    for pid, p in roster.items()
                    if p["team"] == tm and key(p["name"]) == nick
                ]
                if len(alt) == 1 and alt[0][0] == desired:
                    exact = alt
                    how = "same_team_verified_alias"
            if len(exact) > 1:
                how = "ambiguous"
            player = pid = None
            is_dnp = dnp[g["espn_game_id"]].get((tm, norm))
            if len(exact) == 1:
                pid, player = exact[0]
                uuid_ids[a["player_uuid"]].add(pid)
            if not player and how == "unmatched":
                if is_dnp is True:
                    how = "espn_did_not_play"
                elif is_dnp is False:
                    how = "espn_listed_with_no_matched_participant"
                else:
                    how = "not_in_same_team_nba_or_espn_box"
            summary[how] += 1
            identity_rows.append(
                {
                    "game": suffix,
                    "team": tm,
                    "kalshi_name": name,
                    "kalshi_player_uuid": a["player_uuid"],
                    "how": how,
                    "nba_person_id": pid,
                    "nba_name": player["name"] if player else None,
                    "entered_at_q3": player["entered_q3"] if player else None,
                    "espn_did_not_play": is_dnp,
                }
            )
            for ticker in a["points"] + a["threes"]:
                m = cards[ticker]
                se = ticker.partition("-")[0]
                s = by_series[se]
                s["markets"] += 1
                settlement = m.get("settlement_value_dollars")
                target = m.get("strike")
                if settlement in ("", None) or target is None:
                    s["missing_settlement_or_strike"] += 1
                    continue
                if player is None:
                    s["no_verified_game_participant"] += 1
                    continue
                s["matched_participant_settled_markets"] += 1
                field = "points" if se == "KXNBAPTS" else "threes"
                exp = Decimal(player[field + "_final"] >= target)
                paid = Decimal(settlement)
                s[
                    "expected_payout_agrees"
                    if paid == exp
                    else "expected_payout_disagrees"
                ] += 1
                raw = m.get("expiration_value")
                if raw not in ("", None) and re.fullmatch(
                    r"[0-9]+(?:\.[0-9]+)?", str(raw)
                ):
                    s["numerical_expiration_value_rows"] += 1
                    s[
                        "numerical_expiration_matches_official"
                        if Decimal(raw) == player[field + "_final"]
                        else "numerical_expiration_differs_from_official"
                    ] += 1
                confirmed = player["entered_q3"] and player[field + "_q3"] >= target
                if confirmed:
                    s["threshold_already_reached_by_q3"] += 1
                    s[
                        "q3_already_reached_paid_full"
                        if paid == 1
                        else "q3_already_reached_paid_other"
                    ] += 1
                if paid != exp:
                    settle_exceptions.append(
                        {
                            "game": suffix,
                            "ticker": ticker,
                            "series": se,
                            "player": player["name"],
                            "official_final": player[field + "_final"],
                            "strike": target,
                            "official_q3": player[field + "_q3"],
                            "paid_dollars": settlement,
                            "expiration_value": raw,
                        }
                    )
    assert not any(len(v) > 1 for v in uuid_ids.values())

    def dumpcsv(name, rows, fields):
        with (source / name).open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

    dumpcsv("identity-join.csv", identity_rows, list(identity_rows[0]))
    dumpcsv(
        "settlement-exceptions.csv",
        settle_exceptions,
        [
            "game",
            "ticker",
            "series",
            "player",
            "official_final",
            "strike",
            "official_q3",
            "paid_dollars",
            "expiration_value",
        ],
    )
    result = {
        "identity": summary,
        "settlement_by_series": by_series,
        "input_sha256": {
            f.name: sha(f.read_bytes())
            for f in [
                source / "q3.json.gz",
                market / "boards.json.gz",
                market / "identity-pairs.json.gz",
                espn_index,
            ]
        },
        "aliases_added": dict(
            Counter(
                r["kalshi_name"]
                for r in identity_rows
                if r["how"] == "same_team_verified_alias"
            )
        ),
        "cross_game_uuid_conflicts": sum(len(v) > 1 for v in uuid_ids.values()),
    }
    (source / "join-audit.json").write_text(
        json.dumps(result, sort_keys=True, indent=2) + "\n"
    )
    print(json.dumps(result, indent=2, sort_keys=True))


def linked(plan, source, markets):
    raw = plan.read_bytes()
    pin = "3d7a55f9531b30c99baf529e0caf37f10480e795b241f8abc0f421730984d4dd"
    if sha(raw) != pin:
        raise ValueError("Use the frozen 6,075-link supplementary plan.")
    plans = json.loads(gzip.decompress(raw))
    boards = json.loads(gzip.decompress((markets / "boards.json.gz").read_bytes()))
    receipts = {
        m["ticker"]: Decimal(m["settlement_value_dollars"])
        for b in boards.values()
        for m in b["markets"]
        if m["settlement_value_dollars"] is not None
    }
    differences = {
        (r["game_suffix"], r["nba_id"]): r
        for r in json.loads((source / "vendor-q3-disagreements.json").read_text())
    }
    with (source / "settlement-exceptions.csv").open() as f:
        exceptions = {r["ticker"] for r in csv.DictReader(f)}
    affected = []
    failure = []
    total = 0
    for suffix, g in plans.items():
        for r in g["pairs"]:
            total += 1
            a, b = receipts[r["points"]], receipts[r["threes"]]
            if a < b:
                failure.append([r["points"], r["threes"]])
            d = differences.get((suffix, r["nba_id"]))
            if d:
                p, t = d["espn_points"], d["espn_threes"]
                j, k = r["pts_target"], r["threes_target"]
                affected.append(
                    dict(
                        r,
                        game_suffix=suffix,
                        espn_pts=p,
                        espn_threes=t,
                        still_unresolved_es=bool(t < k and p < j),
                        still_linked_es=bool(t < k and p < j <= p + 3 * (k - t)),
                        points_actual_payout_dollars=str(a),
                        threes_actual_payout_dollars=str(b),
                        exception_market_intersection=sorted(
                            exceptions.intersection((r["points"], r["threes"]))
                        ),
                    )
                )
    assert total == 6075
    output = {
        "original_plan_sha256": pin,
        "nba_source_only_pairs": total,
        "confirmed_primary_pairs": total - len(affected),
        "actual_implication_violations": failure,
        "vendor_disputed_pairs": affected,
        "disputed_pairs_with_changed_eligibility": sum(
            not r["still_linked_es"] for r in affected
        ),
    }
    (source / "linked-settlement-check.json").write_text(
        json.dumps(output, sort_keys=True, indent=2) + "\n"
    )


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--source", type=Path, default=OUT)
    a.add_argument("--markets", type=Path, default=MARKETS)
    a.add_argument("--cache", type=Path, default=CACHE)
    a.add_argument("--espn-index", type=Path, default=ESPN)
    a.add_argument(
        "--plan", type=Path, help="optional frozen supplementary NBA-only link plan"
    )
    opts = a.parse_args()
    run(opts.source, opts.markets, opts.cache, opts.espn_index)
    if opts.plan:
        linked(opts.plan, opts.source, opts.markets)
