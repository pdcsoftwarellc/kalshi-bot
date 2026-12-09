"""Offline draw-rule replay, cluster statistics, and one-contract decision gates."""

import argparse
import csv
import math
from collections import Counter
from statistics import NormalDist

import numpy as np

from research.edge_discovery.rules import fee
from research.edge_search_120.c_public import dump, load
from research.edge_search_120.d_data import OUT, SERIES, fixture_day
from research.edge_search_120.d_quotes import good, link_fixtures

CONTROLLED_ALPHA = 0.05 / 8


def estimate(history, r, branch):
    if branch == "D2":
        try:
            o = list(map(float, r["odds"]))
        except (ValueError, TypeError):
            return None
        if any(not math.isfinite(x) or x <= 1 for x in o):
            return None
        return 100 / o[1] / sum(1 / p for p in o)
    usable = [
        x
        for x in history
        if x["dt"] <= r["dt"] - 7 * 86400 and x["result"] in ("H", "A", "D")
    ]
    league = [x for x in usable if x["dt"] >= r["dt"] - 365 * 86400]
    clubs = [
        [x for x in usable if team in (x["home"], x["away"])][-20:]
        for team in (r["home"], r["away"])
    ]
    if not league or any(len(c) < 10 for c in clubs):
        return None
    league_rate = sum(x["result"] == "D" for x in league) / len(league)
    return (
        100
        * (sum(x["result"] == "D" for c in clubs for x in c) + 40 * league_rate)
        / (sum(map(len, clubs)) + 40)
    )


def quote_status(q):
    if not q:
        return "no completed candle"
    if q["bid"] is None or q["ask"] is None:
        return "missing bid or ask"
    if not 0 < q["bid"] <= q["ask"] < 100:
        return "boundary or crossed"
    return "fresh" if q["active"] else "no recorded minute activity"


def score(*, development_only=False):
    inv = load(OUT / "inventory.json.gz")
    fixtures = load(OUT / "fixtures.json.gz")["divisions"]
    paired, left = link_fixtures(fixtures, inv["markets"])
    quotes = load(OUT / "quotes.json.gz")["rows"]
    trades = load(OUT / "tape.json.gz")["rows"]
    schedule = load(OUT / "schedule_evidence.json.gz")["claims"]
    rows = []
    src_div = {s: d for d, s in SERIES.items()}
    for branch, offset in [("D1", -30), ("D2", 5)]:
        for e, m in sorted(inv["markets"].items()):
            division = src_div[e.split("-")[0]]
            day = fixture_day(e).isoformat()
            analysis_day = paired.get(e, {}).get("date", day)
            if development_only and analysis_day >= "2026-11-01":
                continue
            r = {
                "rule": branch,
                "event": e,
                "original_date": day,
                "date": day,
                "division": division,
            }
            rows.append(r)
            if e not in paired:
                r["status"] = left[e]
                continue
            f = paired[e]
            at = int(f["dt"]) // 60 * 60 + 60 * offset
            key = m["ticker"] + "|" + str(at)
            r.update(
                date=f["date"],
                home=f["home"],
                away=f["away"],
                fixture_start=f["dt"],
                decision=at,
                ticker=m["ticker"],
                fair_cents=estimate(fixtures[division], f, branch),
            )
            dated = schedule.get(division + "|" + f["home"] + "|" + f["away"], {})
            r["prior_schedule_agrees"] = bool(dated.get("agrees"))
            r["schedule_commit"] = dated.get("sha")
            r["scheduled_in_revision"] = dated.get("known_start")
            r["standalone_grade"] = branch == "D1" and r["prior_schedule_agrees"]
            if m.get("settlement_value_dollars") is not None:
                r["official_payout"] = float(m["settlement_value_dollars"]) * 100
            r["split"] = (
                "development"
                if r["date"] < "2026-11-01"
                else (
                    "prior_study_dates" if r["date"] <= "2026-11-25" else "later_dates"
                )
            )
            if r["fair_cents"] is None:
                r["status"] = "predictor unavailable"
                continue
            window = quotes.get(key, {})
            q = window.get("bars", {}).get(str(at))
            a = window.get("bars", {}).get(str(at + 60))
            r["decision_quote_status"] = quote_status(q)
            r["arrival_quote_status"] = quote_status(a)
            if not good(q):
                r["status"] = (
                    window.get("status", "")
                    if window.get("status") not in (None, "ok")
                    else "missing fresh decision quote"
                )
                continue
            r.update(bid=q["bid"], ask=q["ask"], spread=q["ask"] - q["bid"])
            df = fee(inv["fees"], e, at, q["ask"], False)
            if df is None:
                r["status"] = "missing dated fee"
                continue
            trigger = r["fair_cents"] - r["ask"] - df >= 3 - 1e-9
            r.update(trigger=trigger, discount=r["fair_cents"] - r["ask"] - df)
            if not trigger:
                r.update(candidate=0.0, candidate_fills=0, candidate_cost=0.0)
            if not good(a):
                r["status"] = "missing fresh arrival quote"
                continue
            r["arrival_ask"] = a["ask"]
            filled = False
            if a["ask"] > q["ask"]:
                r["status"] = "observed cap miss"
            elif key not in trades:
                r["status"] = "missing trade window"
                continue
            else:
                tape = trades[key]
                r["support_volume"] = sum(
                    float(t["size"])
                    for t in tape
                    if t["block"] is False
                    and t["side"] == "yes"
                    and t["yes"] <= a["ask"] + 1e-8
                )
                filled = r["support_volume"] >= 1 - 1e-9
                if not filled and any(
                    (t["block"] is None or t["side"] not in ("yes", "no"))
                    and t["yes"] <= a["ask"] + 1e-8
                    for t in tape
                ):
                    r["status"] = "missing trade attributes"
                    continue
                r["status"] = "supported fill" if filled else "observed tape miss"
            if filled:
                a_fee = fee(inv["fees"], e, at + 60, a["ask"], False)
                if a_fee is None or m.get("settlement_value_dollars") is None:
                    r["status"] = "missing fee or settlement"
                    continue
                payout = 100 * float(m["settlement_value_dollars"])
                cost = a["ask"] + a_fee
                worse_price = min(100, a["ask"] + 1)
                worse_fee = fee(inv["fees"], e, at + 60, worse_price, False)
                r.update(
                    fill_fee=a_fee,
                    payout=payout,
                    control_cost=cost,
                    control=payout - cost,
                    control_fills=1,
                    worse_cost_delta=worse_price + worse_fee - cost,
                )
            else:
                r.update(
                    control_cost=0.0, control=0.0, control_fills=0, worse_cost_delta=0.0
                )
            if trigger:
                r.update(
                    candidate=r["control"],
                    candidate_fills=r["control_fills"],
                    candidate_cost=r["control_cost"],
                )
            r["difference"] = r["candidate"] - r["control"]
    return rows


def metrics(rows, seed=1208):
    pairs = [r for r in rows if r.get("difference") is not None]
    counts = {
        "universe_events": len(rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "signals": sum(r.get("trigger", False) for r in rows),
        "paired_events": len(pairs),
        "eligible_decision_events": sum("trigger" in r for r in rows),
        "standalone_known_candidate": sum("candidate" in r for r in rows),
        "standalone_candidate_mean": (
            sum(r["candidate"] for r in rows if "candidate" in r)
            / sum("candidate" in r for r in rows)
        )
        if any("candidate" in r for r in rows)
        else None,
    }
    eligible = [r for r in rows if "trigger" in r]
    if eligible:
        n_eligible = len(eligible)
        candidate_known = [r["candidate"] for r in eligible if "candidate" in r]
        paired_known = [
            r.get("difference", 0.0)
            for r in eligible
            if "difference" in r or r["trigger"]
        ]
        missing_candidate = n_eligible - len(candidate_known)
        missing_paired = n_eligible - len(paired_known)
        counts["known_eligible"] = {
            "candidate_events": len(candidate_known),
            "candidate_net_per_event": sum(candidate_known) / len(candidate_known)
            if candidate_known
            else None,
            "paired_events": len(paired_known),
            "paired_per_event": sum(paired_known) / len(paired_known)
            if paired_known
            else None,
            "candidate_all_eligible_bounds": [
                (sum(candidate_known) - 102 * missing_candidate) / n_eligible,
                (sum(candidate_known) + 100 * missing_candidate) / n_eligible,
            ],
            "paired_all_eligible_bounds": [
                (sum(paired_known) - 100 * missing_paired) / n_eligible,
                (sum(paired_known) + 102 * missing_paired) / n_eligible,
            ],
        }
        if len(candidate_known) == n_eligible:
            stressed = sum(
                r["candidate"] - r.get("worse_cost_delta", 0) * r["candidate_fills"]
                for r in eligible
            )
            counts["known_eligible"].update(
                worse_net_per_eligible=stressed / n_eligible,
                removed_best_net_per_eligible=(
                    sum(candidate_known) - max(candidate_known)
                )
                / (n_eligible - 1)
                if n_eligible > 1
                else None,
            )
    graded = [
        r
        for r in rows
        if r.get("official_payout") is not None
        and r.get("bid") is not None
        and r.get("fair_cents") is not None
    ]
    if graded:
        counts["forecast_checks"] = {
            "matched_events": len(graded),
            "signal_brier": sum(
                ((r["fair_cents"] - r["official_payout"]) / 100) ** 2 for r in graded
            )
            / len(graded),
            "kalshi_mid_brier": sum(
                (((r["bid"] + r["ask"]) / 2 - r["official_payout"]) / 100) ** 2
                for r in graded
            )
            / len(graded),
        }
    if not pairs:
        return counts
    # Sort for reproducibility of date indices and the removal of tied best events.
    pairs = sorted(pairs, key=lambda r: (r["date"], r["event"]))
    days = sorted({r["date"] for r in pairs})
    idx = {d: i for i, d in enumerate(days)}
    n = len(pairs)
    mat = np.zeros((len(days), 4))
    for r in pairs:
        mat[idx[r["date"]]] += [1, r["candidate"], r["control"], r["difference"]]
    stats = mat.sum(axis=0)
    cnt, cand, ctl, diff = stats
    draws = np.random.default_rng(seed).integers(0, len(days), size=(10000, len(days)))
    sample = mat[draws].sum(axis=1)
    means = sample[:, 1:] / sample[:, :1]
    lo, hi = 100 * CONTROLLED_ALPHA / 2, 100 * (1 - CONTROLLED_ALPHA / 2)
    f = sum(r["candidate_fills"] for r in pairs)
    fc = sum(r["control_fills"] for r in pairs)
    candidate_stress = sum(r["worse_cost_delta"] * r["candidate_fills"] for r in pairs)
    control_stress = sum(r["worse_cost_delta"] * r["control_fills"] for r in pairs)
    costs = sum(r["candidate_cost"] for r in pairs)
    best = min(pairs, key=lambda r: (-r["candidate"], r["event"]))
    residuals = mat[:, 3] - mat[:, 0] * diff / cnt
    se2 = float((residuals**2).sum()) * len(days) / max(1, len(days) - 1) / n**2
    z = NormalDist().inv_cdf(1 - CONTROLLED_ALPHA / 2) + NormalDist().inv_cdf(0.8)
    n1 = math.ceil(z * z * n * se2) if len(days) >= 2 and se2 > 0 else None
    return counts | {
        "dates": len(days),
        "candidate_mean": cand / cnt,
        "control_mean": ctl / cnt,
        "diff_mean": diff / cnt,
        "net_interval": np.percentile(means[:, 0], [lo, hi]).tolist()
        if len(days) >= 2
        else None,
        "diff_interval": np.percentile(means[:, 2], [lo, hi]).tolist()
        if len(days) >= 2
        else None,
        "candidate_fills": f,
        "control_fills": fc,
        "candidate_net": cand,
        "candidate_cost": costs,
        "return_pct": 100 * cand / costs if costs else None,
        "months": dict(
            sorted(
                Counter(r["date"][:7] for r in pairs if r["candidate_fills"]).items()
            )
        ),
        "worse_candidate": (cand - candidate_stress) / cnt,
        "worse_diff": (diff - candidate_stress + control_stress) / cnt,
        "worse_candidate_only_diff": (diff - candidate_stress) / cnt,
        "all_in_plus_one_candidate": (cand - f) / cnt,
        "best_removed": best["event"],
        "remove_best_candidate": (cand - best["candidate"]) / (cnt - 1)
        if cnt > 1
        else None,
        "remove_best_diff": (diff - best["difference"]) / (cnt - 1)
        if cnt > 1
        else None,
        "observed_cluster_power_n1": n1,
    }


def pin_development_power():
    rows = score(development_only=True)
    planned = {}
    for rule in ("D1", "D2"):
        candidates = [
            r
            for r in rows
            if r["rule"] == rule and (rule == "D2" or r.get("standalone_grade"))
        ]
        summary = metrics(candidates)
        planned[rule] = {
            key: summary.get(key)
            for key in (
                "universe_events",
                "paired_events",
                "dates",
                "candidate_fills",
                "observed_cluster_power_n1",
            )
        }
    dump(OUT / "development_power.json", planned)
    print(planned)


def main():
    rows = score()
    fields = sorted({k for r in rows for k in r})
    with (OUT / "events.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    results = {}
    for b in ("D1", "D2"):
        bb = [r for r in rows if r["rule"] == b]
        groups = {
            "all": bb,
            "registered_holdout": [r for r in bb if r["date"] >= "2026-11-01"],
            "development": [r for r in bb if r["date"] < "2026-11-01"],
            "prestudied_november": [
                r for r in bb if "2026-11-01" <= r["date"] <= "2026-11-25"
            ],
            "later_temporal": [r for r in bb if r["date"] > "2026-11-25"],
            "later_source_verified": [
                r for r in bb if r["date"] > "2026-11-25" and r.get("standalone_grade")
            ],
            "development_source_verified": [
                r for r in bb if r["date"] < "2026-11-01" and r.get("standalone_grade")
            ],
        }
        results[b] = {k: metrics(v) for k, v in groups.items()}
    planned = load(OUT / "development_power.json")
    for rule, facts in planned.items():
        dev = results[rule][
            "development_source_verified" if rule == "D1" else "development"
        ]
        for key, value in facts.items():
            assert dev.get(key) == value, (rule, key, value, dev.get(key))
    dump(OUT / "metrics.json", results)
    for b, d in results.items():
        for k in ("all", "development", "later_temporal", "later_source_verified"):
            print(
                b,
                k,
                {
                    x: d[k].get(x)
                    for x in (
                        "universe_events",
                        "paired_events",
                        "candidate_fills",
                        "candidate_mean",
                        "diff_mean",
                        "observed_cluster_power_n1",
                    )
                },
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--plan",
        action="store_true",
        help="compute planned sample sizes from development dates alone",
    )
    if parser.parse_args().plan:
        pin_development_power()
    else:
        main()
