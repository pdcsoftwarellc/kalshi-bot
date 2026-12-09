"""Offline structural and price replay of points versus made threes after Q3."""

from __future__ import annotations

import argparse
import csv
import hashlib
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal

from research.edge_search_120.a_catalog import ROOT
from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.f_history_replay import quote

OUT = ROOT / "research/results/nba-threes-history"
PROTOCOL = "752c36fe84c82ba2d9a70d41e5b26c181eae0f1a351e558c12fc81453d34bc5f"
SERIES = ("KXNBAPTS", "KXNBA3PT")

# The two vendor suffix differences are unique on the same game roster. Check
# the NBA ID as well as both full names when using these mappings.
ROSTER_ALIASES = {
    ("MIA", "bobbyportis"): ("bobbyportisjr", "1626171"),
    ("CHA", "christianandersonjr"): ("christiananderson", "1643515"),
}


def normalized(name):
    letters = unicodedata.normalize("NFKD", name or "").lower().replace("ø", "o")
    return "".join(c for c in letters if c.isascii() and c.isalnum())


def contract(m, series):
    """Return common settlement wording only after validating the actual statistic."""
    stat = "points" if series == SERIES[0] else "made three-pointers"
    primary = m.get("rules_primary") or ""
    secondary = m.get("rules_secondary") or ""
    target = m.get("strike")
    if (
        target is None
        or m.get("market_type") != "binary"
        or m.get("strike_type") != "greater"
    ):
        return None
    target = int(target)
    if m.get("floor_strike") != target - 0.5 or not (
        m.get("player_uuid") and m.get("team_uuid")
    ):
        return None
    needle = f"records {target}+ {stat} in the "
    if needle not in primary or f"player's {stat} recorded" not in secondary:
        return None
    return (
        primary.replace(needle, "records [target] in the "),
        secondary.replace(f"player's {stat} recorded", "player's [stat] recorded"),
    )


def source_data():
    if hashlib.sha256((OUT / "protocol.md").read_bytes()).hexdigest() != PROTOCOL:
        raise ValueError("protocol changed")
    return load(OUT / "source/q3.json.gz")["games"], load(
        OUT / "markets/boards.json.gz"
    )


def build(primary=False):
    games, boards = source_data()
    plans = {}
    conflicts = set()
    if primary:
        conflicts = {
            (v["game_suffix"], str(v["nba_id"]))
            for v in load(OUT / "source/vendor-q3-disagreements.json")
        }
    for g in games.values():
        suffix = g["game_suffix"]
        row = {
            "game": suffix,
            "date": g["date"],
            "decision": g["decision_ts"],
            "arrival": g["arrival_ts"],
            "status": "ok",
            "counts": {},
            "pairs": [],
        }
        plans[suffix] = row
        counts = Counter()
        row["counts"] = counts
        if not g["usable_for_selection"]:
            row["status"] = "source unusable"
            continue
        rosters = defaultdict(list)
        for pid, player in g["players"].items():
            rosters[(player["team"], normalized(player["name"]))].append((pid, player))
        groups = []
        for s in SERIES:
            bd = boards.get(s + "-" + suffix)
            if bd is None or not bd["markets"]:
                row["status"] = "missing board"
                break
            grouped = defaultdict(list)
            for m in bd["markets"]:
                if not m["open_time"] or not m["close_time"]:
                    counts["market_clock_unknown"] += 1
                    continue
                if (
                    not stamp(m["open_time"])
                    <= row["decision"]
                    < stamp(m["close_time"])
                ):
                    continue
                # The acquisition superset retains boundary openings for audit.
                if primary and stamp(m["open_time"]) == row["decision"]:
                    counts["opened_at_decision"] += 1
                    continue
                counts["listed_open"] += 1
                rules = contract(m, s)
                if not rules:
                    counts["rules_unusable"] += 1
                    continue
                team = m.get("team") or m["ticker"].split("-")[-2][:3]
                identity = (team, normalized(m["player_name"]))
                players = rosters.get(identity, [])
                if not players and identity in ROSTER_ALIASES:
                    alternate, expected = ROSTER_ALIASES[identity]
                    players = [
                        p
                        for p in rosters.get((team, alternate), [])
                        if p[0] == expected
                    ]
                    if players:
                        counts["source_name_suffix_resolved"] += 1
                if len(players) != 1:
                    counts["player_not_uniquely_in_source"] += 1
                    continue
                pid, p = players[0]
                if (suffix, pid) in conflicts:
                    counts["conflicting_q3_stat"] += 1
                    continue
                if not p["entered_q3"] or not p["usable_for_selection"]:
                    counts["player_not_eligible"] += 1
                    continue
                groups_key = (pid, m["player_uuid"], m["team_uuid"], rules)
                grouped[groups_key].append(m)
            groups.append(grouped)
        if len(groups) != 2:
            continue
        for key in sorted(groups[0].keys() & groups[1].keys()):
            pid = key[0]
            p = g["players"][pid]
            for t in groups[1][key]:
                k = int(t["strike"])
                if k <= p["threes_q3"]:
                    continue
                bound = p["points_q3"] + 3 * (k - p["threes_q3"])
                for m in groups[0][key]:
                    j = int(m["strike"])
                    if p["points_q3"] < j <= bound:
                        row["pairs"].append(
                            {
                                "player": p["name"],
                                "nba_id": pid,
                                "q3_pts": p["points_q3"],
                                "q3_3pm": p["threes_q3"],
                                "pts_target": j,
                                "threes_target": k,
                                "implied_points": bound,
                                "points": m["ticker"],
                                "threes": t["ticker"],
                            }
                        )
        row["pairs"].sort(key=lambda p: (p["points"], p["threes"]))
        if len({(p["points"], p["threes"]) for p in row["pairs"]}) != len(row["pairs"]):
            raise ValueError("duplicate pair")
    return plans, {m["ticker"]: m for e in boards.values() for m in e["markets"]}


def csvout(path, rows):
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def payout(m):
    val = m.get("settlement_value_dollars")
    return float(100 * Decimal(str(val))) if val is not None and val != "" else None


def evidence(game, markets, candles, fees):
    tickers = {p[arm] for p in game["pairs"] for arm in ("points", "threes")}
    by = {}
    for tick in tickers:
        raw = {b[0]: b for b in candles.get(tick, [])}
        by[tick] = {}
        for kind in ("decision", "arrival"):
            when = game[kind]
            by[tick][kind] = quote(markets[tick], fees, when, raw.get(when))
    return by


def choose(pairs, by, flag):
    options = []
    for p in pairs:
        a = by[p["points"]]["decision"]
        b = by[p["threes"]]["decision"]
        if a[flag] and b[flag] and a["all_in"] is not None and b["all_in"] is not None:
            options.append((round(b["all_in"] - a["all_in"], 4), p))
    options.sort(key=lambda entry: (-entry[0], entry[1]["points"], entry[1]["threes"]))
    return options


def supports(prints, t, at, ask):
    amount = Decimal(0)
    for r in prints[t]:
        if not at < stamp(r["created_time"]) < at + 15:
            raise ValueError("Trade outside frozen window")
        direction = r.get("taker_outcome_side") or r.get("taker_side")
        if (
            r.get("is_block_trade") is False
            and direction == "yes"
            and 100 * Decimal(r["yes_price_dollars"]) <= Decimal(str(ask))
        ):
            amount += Decimal(r["count_fp"])
    return amount >= 1


def rank(plans, markets, bars, fees):
    for game in plans.values():
        ev = evidence(game, markets, bars.get(game["game"], {}), fees)
        yield (
            game,
            ev,
            choose(game["pairs"], ev, "active"),
            choose(game["pairs"], ev, "two_sided"),
        )


def replay(primary=True):
    plans, markets = build(primary=primary)
    bars = load(OUT / "bars.json.gz")
    fees = load(OUT / "fees.json")
    tape = load(OUT / "trades.json.gz")
    ledger = []
    pairrows = []
    for game, ev, options, wide in rank(plans, markets, bars, fees):
        obj = {k: game[k] for k in ("game", "date", "status", "decision", "arrival")}
        obj.update(game["counts"])
        obj.update(
            pairs=len(game["pairs"]),
            active_pairs=len(options),
            two_sided_pairs=len(wide),
            max_saving=options[0][0] if options else None,
            max_saving_stationary_allowed=wide[0][0] if wide else None,
            selected=False,
            arrival="no selection",
            fill="no selection",
        )
        obj["arrival_ts"] = game["arrival"]
        for p in game["pairs"]:
            yp = payout(markets[p["points"]])
            yt = payout(markets[p["threes"]])
            er = {
                "game": game["game"],
                "date": game["date"],
                **p,
                "points_payout": yp,
                "threes_payout": yt,
            }
            for stage in ("decision", "arrival"):
                for arm in ("points", "threes"):
                    q = ev[p[arm]][stage]
                    for key in ("bar_status", "ask", "all_in"):
                        er[f"{stage}_{arm}_{key}"] = q[key]
            pairrows.append(er)
        if options and options[0][0] >= 3:
            saving, p = options[0]
            a = ev[p["points"]]["arrival"]
            b = ev[p["threes"]]["arrival"]
            obj.update(
                selected=True,
                points=p["points"],
                threes=p["threes"],
                player=p["player"],
                decision_saving=saving,
                arrival="missing or inactive quote",
                fill="not evaluated",
            )
            if any(
                stamp(markets[p[arm]]["close_time"]) <= game["arrival"]
                for arm in ("points", "threes")
            ):
                obj["arrival"] = "closed"
            elif (
                a["active"]
                and b["active"]
                and a["all_in"] is not None
                and b["all_in"] is not None
            ):
                saving = round(b["all_in"] - a["all_in"], 4)
                obj["arrival_saving"] = saving
                obj["arrival"] = "lost 3c" if saving < 3 else "retained 3c"
                if saving >= 3:
                    for arm, q in (("points", a), ("threes", b)):
                        y = payout(markets[p[arm]])
                        obj[arm + "_cost"] = q["all_in"]
                        obj[arm + "_net"] = (
                            None if y is None else round(y - q["all_in"], 4)
                        )
                        obj[arm + "_print"] = supports(
                            tape, p[arm], game["arrival"], q["ask"]
                        )
                    obj["fill"] = (
                        "both supported"
                        if obj["points_print"] and obj["threes_print"]
                        else "partial or no print support"
                    )
        ledger.append(obj)
    prefix = "" if primary else "nba-source-only-"
    csvout(OUT / (prefix + "games.csv"), ledger)
    csvout(OUT / (prefix + "pairs.csv"), pairrows)
    return ledger, pairrows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "replay"])
    args = parser.parse_args()
    if args.action == "plan":
        p, _ = build()
        save(OUT / "plan.json.gz", p)
        print("Games", len(p), "pairs", sum(len(v["pairs"]) for v in p.values()))
    else:
        g, p = replay()
        print(
            "Games",
            len(g),
            "pairs",
            len(p),
            "decision states",
            Counter(v["arrival"] for v in g),
        )
