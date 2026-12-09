"""Offline decomposition of the 33 previously priceable NBA player-points games."""

import argparse
import csv
import gzip
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/edge-forward/nba-margin-audit"
PIN = "f34b83c802b13959e40d06360b6a1e7186a8bd4c303eac5beadc65cdb6e26166"
D = Decimal


def interp(p, q, w):
    a, b = p / 100, q / 100
    return 100 / (
        1 + math.exp(-((1 - w) * math.log(a / (1 - a)) + w * math.log(b / (1 - b))))
    )


def descriptor(m):
    suffix = m["ticker"].rsplit("-", 1)[-1]
    if not suffix.isdigit():
        return None
    k = int(suffix)
    player = (m.get("custom_strike") or {}).get("basketball_player") or m[
        "ticker"
    ].rsplit("-", 1)[0]
    primary, n = re.subn(
        r"(?<!\d)" + str(k) + r"\+ points\b",
        "{strike}+ points",
        m["rules_primary"] or "",
    )
    rule = (
        (primary, m["rules_secondary"], m["strike_type"])
        if n == 1
        and m["market_type"] == "binary"
        and m["strike_type"] == "greater"
        and m["floor_strike"] == k - 0.5
        and m["rules_secondary"]
        else None
    )
    return player, k, rule


def fee(p, d):
    assert (
        d["fee_type"] == "quadratic" and not d["changes"] and d["fee_multiplier"] == 1
    )
    v = D(str(p)) / 100
    return float(
        ((v + D(".07") * v * (1 - v)).quantize(D(".0001"), rounding=ROUND_CEILING) - v)
        * 100
    )


def candle(t, b, at):
    if not b:
        return {"ticker": t, "quote_state": "missing candle", "active": False}
    raw = b["raw"]

    def cents(s, k):
        v = raw[s][k]
        return D(str(v)) * 100 if v not in (None, "") else None

    def moved(s):
        a, z = cents(s, "low"), cents(s, "high")
        return a is not None and z is not None and a != z

    mb, ma = moved("bid"), moved("ask")
    volume = D(str(raw["volume"] or 0))
    for s in ("bid", "ask"):
        v = cents(s, "close")
        assert b[s] == (None if v is None else round(float(v), 6))
    assert b["active"] == (mb or ma or volume > 0)
    bid, ask = b["bid"], b["ask"]
    state = (
        "wrong minute"
        if b["end"] != at
        else "inactive candle"
        if not b["active"]
        else "invalid active book"
        if bid is None or ask is None or not 0 < bid < ask < 100
        else "usable"
    )
    return {
        "ticker": t,
        "quote_state": state,
        "end": b["end"],
        "bid": bid,
        "ask": ask,
        "active": b["active"],
        "bid_moved": mb,
        "ask_moved": ma,
        "volume": str(volume),
        "evidence": ("range and volume" if volume > 0 else "range only")
        if mb or ma
        else ("volume only" if volume > 0 else "inactive"),
        "raw_bid_dollars": raw["bid"]["close"],
        "raw_ask_dollars": raw["ask"]["close"],
        "exact_close_preserved": all(
            cents(s, "close") == (D(str(b[s])) if b[s] is not None else None)
            for s in ("bid", "ask")
        ),
        "request_key": raw["key"],
    }


def one_game(e, g, terms, all_quotes, all_triples):
    prior = g["published"]
    meta = g["schedule"]
    at = meta["decision"]
    pools = defaultdict(list)
    assert at - meta["heartbeat"] <= 90 and at <= meta["tip"] - 1800
    quotes = {t: candle(t, g["bars"].get(t), at) for t in g["markets"]}
    for t, m in g["markets"].items():
        q = quotes[t]
        all_quotes.append(dict(event=e, source=g["provenance"], **q))
        assert (
            datetime.fromisoformat(m["open_time"]).timestamp()
            <= at
            < datetime.fromisoformat(m["close_time"]).timestamp()
        )
        d = descriptor(m)
        if d:
            pools[d[0]].append((d[1], t, d[2], q))
    candidates = []
    counts = Counter()
    for player, ls in pools.items():
        ls.sort(key=lambda x: (x[0], x[1]))
        duplicate = len({x[0] for x in ls}) != len(ls)
        for i in range(1, len(ls) - 1):
            lo, mid, hi = ls[i - 1 : i + 2]
            k, t, rule, q = mid
            sq = [leg[3] for leg in (lo, mid, hi)]
            ruleok = bool(rule and rule == lo[2] == hi[2])
            states = {x["quote_state"] for x in sq}
            failures = []
            if duplicate:
                failures.append("duplicate strike in player group")
            if not ruleok:
                failures.append("rule mismatch")
            if not failures:
                counts["rule"] += 1
            failures.extend(
                st
                for st in (
                    "missing candle",
                    "wrong minute",
                    "inactive candle",
                    "invalid active book",
                )
                if st in states
            )
            basic = {
                "event": e,
                "source": g["provenance"],
                "player": player,
                "lower": lo[1],
                "middle": t,
                "higher": hi[1],
                "low_strike": lo[0],
                "strike": k,
                "high_strike": hi[0],
                "lower_quote": sq[0]["quote_state"],
                "middle_quote": q["quote_state"],
                "higher_quote": sq[2]["quote_state"],
            }
            if not failures:
                counts["fresh"] += 1
                l, h = sq[0], sq[2]
                if l["ask"] - l["bid"] > 10 or h["ask"] - h["bid"] > 10:
                    failures.append("neighbor spread over 10c")
                lm = mean((l["bid"], l["ask"]))
                hm = mean((h["bid"], h["ask"]))
                if lm < hm:
                    failures.append("neighbor midpoint increase")
            base = basic | {
                "eligibility": failures[0] if failures else "comparable",
                "overlapping_failures": " | ".join(failures),
            }
            if failures:
                all_triples.append(base)
                continue
            w = (k - lo[0]) / (hi[0] - lo[0])
            estimate = interp(l["bid"], h["bid"], w)
            lin = (1 - w) * lm + w * hm
            interpolated = interp(lm, hm, w)
            midpoint = mean((q["ask"], q["bid"]))
            cost = fee(q["ask"], terms)
            discount = estimate - q["ask"] - cost
            spread = round(q["ask"] - q["bid"], 6)
            half = spread / 2
            residual = lin - midpoint
            curve = interpolated - lin
            haircut = interpolated - estimate
            assert (
                abs((residual + curve - haircut - half - cost) - discount) < 0.0000011
            )
            stage = (
                "midpoint residual below 3c"
                if interpolated - midpoint < 3
                else "neighbor bid haircut"
                if estimate - midpoint < 3
                else "middle half-spread"
                if estimate - q["ask"] < 3
                else "taker fee"
                if discount < 3
                else "clears"
            )
            n_volume_only = sum(x["evidence"] == "volume only" for x in sq)
            evidence = (
                "all three show quote range"
                if n_volume_only == 0
                else "volume only on all three"
                if n_volume_only == 3
                else "mixed quote range and volume-only"
            )
            full = base | {
                "eligibility": "comparable",
                "middle_bid": q["bid"],
                "middle_ask": q["ask"],
                "middle_spread": spread,
                "lower_bid": l["bid"],
                "lower_ask": l["ask"],
                "higher_bid": h["bid"],
                "higher_ask": h["ask"],
                "weight": w,
                "linear_midpoint_est": lin,
                "logit_midpoint_est": interpolated,
                "logit_bid_est": estimate,
                "linear_midpoint_residual": residual,
                "logit_curvature_adjustment": curve,
                "midpoint_residual": interpolated - midpoint,
                "neighbor_bid_haircut": haircut,
                "middle_half_spread": half,
                "decision_taker_fee": cost,
                "fee_before_charge_discount": estimate - q["ask"],
                "discount": discount,
                "gap_to_3": 3 - discount,
                "unrounded_fee": float(
                    D(".07") * D(str(q["ask"])) * (1 - D(str(q["ask"])) / 100)
                ),
                "both_sides_ranged_on_three": all(
                    x["bid_moved"] and x["ask_moved"] for x in sq
                ),
                "fails_hurdle_at": stage,
                "evidence": evidence,
                "volume_only_legs": n_volume_only,
                "rounded_display_discount": round(discount, 2),
            }
            candidates.append(full)
            all_triples.append(full)
    assert (
        counts["rule"] == prior["rule_consistent_triples"]
        and counts["fresh"] == prior["three_fresh_books"]
        and len(candidates) == prior["comparable_triples"]
    )
    best = min(candidates, key=lambda c: (-c["discount"], c["middle"]))
    assert math.isclose(best["discount"], prior["best_discount_cents"], abs_tol=1e-10)
    # Control geometry only: the original gate is applied first and produced no candidate.
    matches = [
        x
        for x in candidates
        if x != best
        and abs(x["middle_ask"] - best["middle_ask"]) <= 5
        and abs(x["middle_spread"] - best["middle_spread"]) <= 2
    ]
    control = min(
        matches,
        key=lambda x: (
            abs(x["middle_ask"] - best["middle_ask"]),
            abs(x["middle_spread"] - best["middle_spread"]),
            x["middle"],
        ),
        default=None,
    )
    mids = max(c["midpoint_residual"] for c in candidates)
    bids = max(
        c["logit_bid_est"] - (c["middle_bid"] + c["middle_ask"]) / 2 for c in candidates
    )
    asks = max(c["fee_before_charge_discount"] for c in candidates)
    game_stage = (
        "midpoint residual below 3c"
        if mids < 3
        else "neighbor bid haircut"
        if bids < 3
        else "middle half-spread"
        if asks < 3
        else "taker fee"
        if best["discount"] < 3
        else "clears"
    )
    return {
        **best,
        "game_first_obstacle_any_triple": game_stage,
        "max_midpoint_residual": mids,
        "max_bid_est_minus_middle_mid": bids,
        "max_pre_fee_discount": asks,
        "schedule_decision": at,
        "tip": meta["tip"],
        "heartbeat_age_s": at - meta["heartbeat"],
        "game_listing_quote_age_s": at - meta["listing_quote_ts"],
        "game_schedule_receipt_age_s": at - meta["schedule_seen"],
        "listed_strikes": len(quotes),
        "fresh_books": sum(q["quote_state"] == "usable" for q in quotes.values()),
        "all_rule_consistent": counts["rule"],
        "all_fresh_triples": counts["fresh"],
        "comparable_triples": len(candidates),
        "control_if_best_were_selected": control["middle"] if control else None,
        "control_geometry_matches": len(matches),
        "actual_candidate_count": sum(x["discount"] >= 3 for x in candidates),
    }


def describe(rows):
    return {
        "n": len(rows),
        "stage": Counter(r["fails_hurdle_at"] for r in rows),
        "positive_fee_inclusive": sum(r["discount"] > 0 for r in rows),
        "at_least_2_cents": sum(r["discount"] >= 2 for r in rows),
        "min_discount": min(r["discount"] for r in rows),
        "median_discount": median(r["discount"] for r in rows),
        "max_discount": max(r["discount"] for r in rows),
        "stage_passes": {
            "midpoint": sum(r["midpoint_residual"] >= 3 for r in rows),
            "after_neighbor": sum(
                r["logit_bid_est"] - (r["middle_bid"] + r["middle_ask"]) / 2 >= 3
                for r in rows
            ),
            "before_fee": sum(r["fee_before_charge_discount"] >= 3 for r in rows),
            "after_fee": sum(r["discount"] >= 3 for r in rows),
        },
        "threshold_flips_at_2dp": sum(
            (r["discount"] >= 3) != (r["rounded_display_discount"] >= 3) for r in rows
        ),
        "medians": {
            k: median(r[k] for r in rows)
            for k in (
                "linear_midpoint_residual",
                "logit_curvature_adjustment",
                "midpoint_residual",
                "neighbor_bid_haircut",
                "middle_half_spread",
                "decision_taker_fee",
            )
        },
        "evidence": Counter(r["evidence"] for r in rows),
    }


def csvfile(path, arr):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=list(dict.fromkeys(k for r in arr for k in r)),
            lineterminator="\n",
        )
        w.writeheader()
        w.writerows(arr)


def main(source, output):
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Unexpected input hash")
    z = json.loads(gzip.decompress(raw))
    manifest = z["manifest"]
    tr = []
    qs = []
    gs = []
    for e, g in z["games"].items():
        gs.append(one_game(e, g, manifest["fee"], qs, tr))
    comparable = [r for r in tr if r["eligibility"] == "comparable"]
    gs.sort(key=lambda r: (-r["discount"], r["event"]))
    assert len(gs) == 33 and all(not r["actual_candidate_count"] for r in gs)
    summary = {
        "input_sha256": PIN,
        "source_statuses": {
            k: v
            for k, v in manifest.items()
            if "statuses" in k or k == "unique_listed_events"
        },
        "priceable_games": len(gs),
        "candle_requests": len(manifest["raw_request_manifest"]),
        "comparable_triples": describe(comparable),
        "game_bests": describe(gs),
        "game_first_obstacle_any_triple": Counter(
            r["game_first_obstacle_any_triple"] for r in gs
        ),
        "all_three_show_both_bid_and_ask_ranges": sum(
            r["both_sides_ranged_on_three"] for r in comparable
        ),
        "max_fee_rounding_component": max(
            r["decision_taker_fee"] - r["unrounded_fee"] for r in comparable
        ),
        "fee_rounding_hurdle_flips": sum(
            (r["fee_before_charge_discount"] - r["unrounded_fee"] >= 3)
            != (r["discount"] >= 3)
            for r in comparable
        ),
        "eligibility": Counter(r["eligibility"] for r in tr),
        "quote_state": Counter(r["quote_state"] for r in qs),
        "quote_activity": Counter(r["evidence"] for r in qs if "evidence" in r),
        "raw_close_precision_mismatches": sum(
            r.get("exact_close_preserved") is False for r in qs
        ),
        "control_geometry_games": sum(r["control_geometry_matches"] > 0 for r in gs),
        "noninteger_cent_closes": sum(
            D(str(r[k])) % 1 != 0
            for r in qs
            for k in ("bid", "ask")
            if r.get(k) is not None
        ),
        "raw_nonempty_closes": sum(
            r.get(k) is not None for r in qs for k in ("bid", "ask")
        ),
        "evidence_by_triple_group": {
            s: describe([r for r in comparable if r["evidence"] == s])
            for s in sorted({r["evidence"] for r in comparable})
        },
        "original_vs_extension": {
            s: describe([r for r in gs if r["source"] == s])
            for s in ("original", "extension")
        },
    }
    output.mkdir(parents=True, exist_ok=True)
    csvfile(output / "games.csv", gs)
    csvfile(output / "triples.csv", tr)
    csvfile(output / "quotes.csv", qs)
    (output / "summary.json").write_text(
        json.dumps(summary, sort_keys=True, indent=2) + "\n"
    )
    (output / "source-manifest.json").write_text(
        json.dumps(manifest, sort_keys=True, indent=2) + "\n"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=OUT / "decision-inputs.json.gz")
    p.add_argument("--output", type=Path, default=OUT)
    a = p.parse_args()
    main(a.source, a.output)
