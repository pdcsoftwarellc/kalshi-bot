"""Select exactly one points-threshold opportunity per reconstructed game without prices."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter, defaultdict

from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.f_history_source import OUT

RULE = re.compile(r"^If (.+?) records (\d+)\+ points in ")


def canonical(s):
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", s).casefold() if ch.isalnum()
    )


def sorted_plays(summary):
    items = summary["plays"]
    if any(not str(p.get("sequence", "")).isdigit() for p in items):
        return items, ["missing_sequence"]
    seq = [int(x["sequence"]) for x in items]
    errors = ["duplicate_espn_sequence"] if len(set(seq)) != len(seq) else []
    if len({p["id"] for p in items}) != len(items):
        errors.append("duplicate_play_id")
    return sorted(items, key=lambda p: int(p["sequence"])), errors


def player_markets(listings, box):
    names = defaultdict(list)
    for aid, v in box.items():
        names[canonical(v["name"])].append(aid)
    players = defaultdict(list)
    omissions = Counter()
    ids = defaultdict(set)
    for m in listings:
        match = RULE.match(m["rules_primary"])
        if (
            not match
            or m["market_type"] != "binary"
            or m["strike_type"] != "greater"
            or float(m["floor_strike"]) != int(match[2]) - 0.5
        ):
            omissions["unparsed_or_incompatible_rule"] += 1
            continue
        player, strike = match[1], int(match[2])
        who = names[canonical(player)]
        if len(who) != 1:
            omissions["no_exact_roster_id" if not who else "ambiguous_roster_id"] += 1
            continue
        if not (m.get("custom_strike") or {}).get("basketball_player"):
            omissions["no_exchange_player_id"] += 1
            continue
        ids[who[0]].add(m["custom_strike"]["basketball_player"])
        players[who[0]].append((strike, m))
    for aid, exchange_ids in ids.items():
        if len(exchange_ids) > 1:
            omissions["exchange_identity_collision"] += len(players.pop(aid))
    return players, omissions


def reconstruct(event, g, s, *, require_open_at_play=True):
    row = {
        "event": event,
        "date": g["fixture_date"],
        "registered_markets": len(g["listings"]),
        "espn_game": g.get("espn", {}).get("id"),
        "status": "unmatched_ESPN_fixture" if not s else "no_cross",
        "scoring_uncertainty": False,
    }
    if not s:
        return row
    row["schedule_delta_seconds"] = (
        int(stamp(s["event_scheduled"]) - g["recorded_tip"])
        if g.get("recorded_tip")
        else None
    )
    box = s["box"]
    players, omissions = player_markets(g["listings"], box)
    row.update(
        exact_matched_markets=sum(map(len, players.values())),
        matched_athletes=len(players),
        name_rule_omissions=dict(omissions),
    )
    plays, prefix = sorted_plays(s)
    points = Counter()
    last_team_score = (0, 0)
    by_time = []
    first_period = min((p["period"] for p in plays if p.get("period")), default=None)
    if first_period != 1:
        prefix.append("missing_first_period")
    team_side = {value: key for key, value in s["teams"].items()}
    wall_previous = None
    reverse = []
    errors = []
    corrected = Counter()
    for ix, p in enumerate(plays):
        wall = stamp(p["wall"]) if p.get("wall") else None
        if wall is not None and wall_previous is not None and wall < wall_previous:
            reverse.append(ix)
        if wall is not None:
            wall_previous = wall
        pair = (p.get("home"), p.get("away"))
        delta = (
            None
            if None in pair or None in last_team_score
            else tuple(a - b for a, b in zip(pair, last_team_score))
        )
        last_team_score = pair
        if not p["scoring"]:
            if delta and delta != (0, 0):
                errors.append((ix, wall, "team_total_changed_on_nonscoring_play"))
            continue
        pts = p.get("score")
        aid = p["participants"][0] if p["participants"] else None
        if pts not in (1, 2, 3) or not aid or aid not in box:
            errors.append((ix, wall, "unknown_scoring_credit"))
            continue
        if p["team"] != box[aid]["team"]:
            errors.append((ix, wall, "scorer_team_mismatch"))
        side = team_side.get(p["team"])
        expected = (pts, 0) if side == "home" else (0, pts) if side == "away" else None
        if expected is None or (delta is not None and delta != expected):
            errors.append((ix, wall, "score_value_vs_team_increment_mismatch"))
        old = points[aid]
        points[aid] += pts
        by_time.append((ix, wall, aid, old, points[aid]))
        if row["status"] != "no_cross" or (p.get("period") or 0) < 3:
            continue
        hits = [
            (m["ticker"], strike, m)
            for strike, m in players.get(aid, [])
            if old < strike + 3 <= points[aid]
            and (
                not require_open_at_play
                or wall is None
                or stamp(m["open_time"]) <= wall < stamp(m["close_time"])
            )
        ]
        if not hits:
            continue
        ticker, strike, m = min(hits, key=lambda h: h[0])
        row.update(
            status="cross" if wall is not None else "first_cross_missing_wallclock",
            ticker=ticker,
            strike=strike,
            threshold=strike + 3,
            scorer=box[aid]["name"],
            scorer_id=aid,
            period=p["period"],
            game_clock=p["game_clock"],
            play_id=p["id"],
            sequence=p["sequence"],
            pts_before=old,
            pts_after=points[aid],
            wall=p["wall"],
            wall_ts=wall,
            cross_index=ix,
            simultaneous_eligible_strikes=len(hits),
        )
        if wall is not None:
            decision = math.ceil((wall + 120) / 60) * 60
            row.update(
                decision=decision,
                arrival=decision + 60,
                evidence_end=decision + 75,
                roundup_lag_seconds=round(decision - wall, 6),
                open_at_arrival=stamp(m["open_time"])
                <= decision + 60
                < stamp(m["close_time"]),
            )
    for aid, b in box.items():
        value = b.get("box_pts")
        if (
            value is not None
            and str(value).strip().isdigit()
            and points[aid] != int(value)
        ):
            corrected[aid] = points[aid] - int(value)
    row.update(
        total_plays=len(plays),
        scoring_plays=sum(p["scoring"] for p in plays),
        box_discrepancy_athletes=len(corrected),
        total_clock_reversals=len(reverse),
        total_anomalies=len(errors),
        sequence_flags=prefix,
    )
    if row["status"] == "cross":
        i = row["cross_index"]
        target = row["scorer_id"]
        arrival = row["arrival"]
        relevant = [
            err
            for ix, wall, err in errors
            if ix <= i or (wall is not None and wall <= arrival)
        ]
        extra_target = [
            t for ix, t, aid, _, _ in by_time if aid == target and ix > i and t is None
        ]
        pts_at_arrival = row["pts_after"]
        for ix, t, aid, v, w in by_time:
            if aid == target and ix > i and t is not None and t <= arrival:
                pts_at_arrival = w
        row.update(
            pts_at_arrival=pts_at_arrival,
            buffer_held=pts_at_arrival >= row["threshold"],
            prefix_anomaly_counts=dict(Counter(relevant)),
            scoring_uncertainty=bool(prefix or relevant or extra_target),
            clock_reversals_before_cross=sum(x <= i for x in reverse),
            scored_athlete_box_delta=corrected.get(target, 0),
        )
    return row


def build():
    ls = load(OUT / "listings.json.gz")
    raw = load(OUT / "espn.json.gz")
    rows = [
        reconstruct(e, g, raw.get(e))
        for e, g in sorted(ls.items(), key=lambda x: (x[1]["fixture_date"], x[0]))
    ]
    save(OUT / "opportunities.json.gz", rows)
    digest = hashlib.sha256((OUT / "opportunities.json.gz").read_bytes()).hexdigest()
    (OUT / "opportunities.sha256").write_text(digest + "  opportunities.json.gz\n")
    print(
        "events",
        len(rows),
        "statuses",
        Counter(r["status"] for r in rows),
        "uncertain",
        sum(r["scoring_uncertainty"] for r in rows),
        "digest",
        digest,
    )
    all_listed = [
        reconstruct(e, g, raw.get(e), require_open_at_play=False)
        for e, g in sorted(ls.items(), key=lambda x: (x[1]["fixture_date"], x[0]))
    ]
    save(OUT / "primary_opportunities.json.gz", all_listed)
    primary = hashlib.sha256(
        (OUT / "primary_opportunities.json.gz").read_bytes()
    ).hexdigest()
    (OUT / "primary_opportunities.sha256").write_text(
        primary + "  primary_opportunities.json.gz\n"
    )
    print(
        "primary",
        primary,
        "different",
        sum(
            a.get("ticker") != b.get("ticker") or a.get("play_id") != b.get("play_id")
            for a, b in zip(rows, all_listed)
        ),
    )
    for reason in ("prefix_anomaly_counts", "name_rule_omissions"):
        co = Counter()
        for r in rows:
            co.update(r.get(reason, {}))
        print(reason, co)


if __name__ == "__main__":
    build()
