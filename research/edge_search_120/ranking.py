"""Normalize the eight registered test summaries without pooling events or clocks."""

import csv
import json
import math

from research.edge_search_120.c_public import ROOT, load

OUT = ROOT / "research/results/edge-search-120"


def rank_rows():
    rows = []
    for code, directory, label in (
        ("A1", "a_epl", "EPL full-game goal routing"),
        ("A2", "a_laliga", "La Liga first-half goal routing"),
    ):
        r = load(OUT / directory / "score.json")["holdout"]
        fraction = r["fee_inclusive_return"]
        rows.append(
            {
                "rule": code,
                "name": label,
                "cohort": "Nov 19–Dec 6, soccer fixtures",
                "events": r["eligible"],
                "paired_events": r["paired_known"],
                "dates": r["days"],
                "source_valid": True,
                "candidate_net": r["candidate_net"],
                "control_net": r["control_net"],
                "paired_improvement": r["paired"],
                "net_ci": r["candidate_ci"],
                "paired_ci": r["paired_ci"],
                "net_known_events": r["eligible"],
                "paired_known_events": r["paired_known"],
                "known_candidate_mean": r["candidate_net"],
                "known_paired_mean": r["paired"],
                "full_eligible_net_bounds": r["candidate_net_bounds"],
                "full_eligible_paired_bounds": r["paired_bounds"],
                "fills": r["candidate_fills"],
                "switched_fills": r["switched_candidate_fill"],
                "monthly_fills": r["by_month"],
                "monthly_rate": r["candidate_fills"] * 30.4375 / 18,
                "return_pct": 100 * fraction if fraction is not None else None,
                "worse_net": r["all_candidate_fills_one_cent_worse"],
                "no_best_net": r["without_best_absolute_candidate"],
                "worse_net_per_eligible": r["all_candidate_fills_one_cent_worse"],
                "removed_best_net_per_eligible": r["without_best_absolute_candidate"],
                "power_events": None,
                "decision": "drop",
            }
        )
    for r in load(OUT / "b_weather/scores.json"):
        if r["timing"] != "verified receipt" or r["split"] != "later":
            continue
        rows.append(
            {
                "rule": r["kind"],
                "name": "Afternoon high after climate bulletin"
                if r["kind"] == "B1"
                else "Dawn six-hour low",
                "cohort": "Nov 22–Dec 5, verified city-days",
                "events": r["preprice_eligible"],
                "paired_events": r["paired"]["events"],
                "dates": r["eligible_dates"],
                "source_valid": True,
                "candidate_net": None,
                "control_net": None,
                "paired_improvement": r["paired"]["mean"],
                "net_ci": None,
                "paired_ci": r["paired"]["adjusted_ci"],
                "net_known_events": r["candidate_known"]["events"],
                "paired_known_events": r["paired"]["events"],
                "known_candidate_mean": r["candidate_known"]["mean"],
                "known_paired_mean": r["paired"]["mean"],
                "supported_yield": r["supported_pnl_cents"] / r["preprice_eligible"],
                "fills": r["fills"],
                "monthly_fills": {"2026-11": 0, "2026-12": 0},
                "monthly_rate": 0.0,
                "return_pct": None,
                "worse_net": None,
                "no_best_net": None,
                "power_events": None,
                "decision": "drop",
            }
        )
    for code, label in (
        ("c1", "BTC hourly/quarter-hour thresholds"),
        ("c2", "ETH response to BTC"),
    ):
        raw = load(OUT / code / "summary.json")
        r = raw["holdout"]
        actual = r.get("actual", {})
        arms = actual.get("candidate", {})
        b = r.get("uncertainty_99_375") or {}
        power = raw["dev"].get("power") or {}
        p = power.get("cluster") or {}
        known = r.get("known_eligible", {})
        bounds = r.get("missing_eligible_sensitivity", {})
        candidate_values = [
            x.get("candidate_net_actual", 0)
            for x in load(OUT / code / "event_ledger.json.gz")
            if x["split"] == "holdout"
            and x.get("eligible")
            and ("candidate_net_actual" in x or x["trigger"] is False)
        ]
        full = len(candidate_values) == r["eligible"] and bool(candidate_values)
        rows.append(
            {
                "rule": code.upper(),
                "name": label,
                "cohort": "Nov 22–Dec 7 partial, UTC hours",
                "source_valid": True,
                "events": r["eligible"],
                "paired_events": r["scorable"],
                "dates": r["observed_dates"],
                "candidate_net": arms.get("net_per_event"),
                "control_net": actual.get("control", {}).get("net_per_event"),
                "paired_improvement": actual.get("paired_per_event"),
                "net_ci": b.get("date", {}).get("candidate"),
                "paired_ci": b.get("date", {}).get("paired"),
                "net_known_events": known.get("candidate_events"),
                "paired_known_events": known.get("paired_events"),
                "known_candidate_mean": known.get("candidate_net_per_event"),
                "known_paired_mean": known.get("paired_per_event"),
                "full_eligible_net_bounds": bounds.get("candidate"),
                "full_eligible_paired_bounds": bounds.get("paired"),
                "fills": r.get("candidate_fills", 0),
                "monthly_fills": r.get("supported_fills_by_calendar_month"),
                "monthly_rate": r.get("candidate_fills_per_month"),
                "return_pct": arms.get("return_pct"),
                "worse_net": r.get("worse", {})
                .get("candidate", {})
                .get("net_per_event"),
                "no_best_net": r.get("remove_best_candidate", {}).get("net_per_event"),
                "power_events": p.get("events"),
                "worse_net_per_eligible": r["worse"]["candidate"]["net_cents"]
                / len(candidate_values)
                if full
                else None,
                "removed_best_net_per_eligible": (
                    sum(candidate_values) - max(candidate_values)
                )
                / (len(candidate_values) - 1)
                if full and len(candidate_values) > 1
                else None,
                "power_days": p.get("days"),
                "decision": "drop",
            }
        )
    for code, label in (
        ("D1", "Pregame team draw rates"),
        ("D2", "Bookmaker closing draw price"),
    ):
        raw = load(OUT / "d_soccer/metrics.json")[code]
        r = raw["later_source_verified" if code == "D1" else "later_temporal"]
        dev = raw["development_source_verified" if code == "D1" else "development"]
        known = r.get("known_eligible", {})
        rows.append(
            {
                "rule": code,
                "name": label,
                "cohort": "Nov 26–Dec 7, "
                + (
                    "schedule-verified fixtures"
                    if code == "D1"
                    else "retrospective fixtures"
                ),
                "source_valid": code == "D1",
                "events": r["eligible_decision_events"],
                "universe_events": r["universe_events"],
                "paired_events": r["paired_events"],
                "dates": r.get("dates", 0),
                "candidate_net": r.get("candidate_mean"),
                "control_net": r.get("control_mean"),
                "paired_improvement": r.get("diff_mean"),
                "net_ci": r.get("net_interval"),
                "paired_ci": r.get("diff_interval"),
                "net_known_events": known.get("candidate_events"),
                "paired_known_events": known.get("paired_events"),
                "known_candidate_mean": known.get("candidate_net_per_event"),
                "known_paired_mean": known.get("paired_per_event"),
                "full_eligible_net_bounds": known.get("candidate_all_eligible_bounds"),
                "full_eligible_paired_bounds": known.get("paired_all_eligible_bounds"),
                "fills": r.get("candidate_fills", 0),
                "monthly_fills": r.get("months", {}),
                "monthly_rate": r.get("candidate_fills", 0) * 30.4375 / 12,
                "return_pct": r.get("return_pct"),
                "worse_net": r.get("worse_candidate"),
                "no_best_net": r.get("remove_best_candidate"),
                "power_events": dev.get("observed_cluster_power_n1"),
                "worse_net_per_eligible": known.get("worse_net_per_eligible"),
                "removed_best_net_per_eligible": known.get(
                    "removed_best_net_per_eligible"
                ),
                "decision": "drop",
                "power_days": (
                    math.ceil(
                        dev["observed_cluster_power_n1"] * 92 / dev["paired_events"]
                    )
                    if dev.get("observed_cluster_power_n1") and dev["paired_events"]
                    else None
                ),
            }
        )

    for r in rows:
        r["net_per_eligible"] = (
            r["known_candidate_mean"] if r["net_known_events"] == r["events"] else None
        )
        r["paired_per_eligible"] = (
            r["known_paired_mean"] if r["paired_known_events"] == r["events"] else None
        )

    def order(r):
        valid_pair = r.get("paired_improvement") is not None
        return (
            not r["source_valid"],
            not valid_pair,
            -(r.get("paired_improvement") or 0),
            -(r.get("candidate_net") or 0),
            r["rule"],
        )

    return sorted(rows, key=order)


def main():
    rows = rank_rows()
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    fields = [
        "rank",
        "rule",
        "name",
        "net_per_eligible",
        "paired_improvement",
        "paired_per_eligible",
        "decision",
        "cohort",
        "candidate_net",
        "net_ci",
        "paired_ci",
        "events",
        "paired_events",
        "net_known_events",
        "paired_known_events",
        "known_candidate_mean",
        "known_paired_mean",
        "dates",
        "fills",
        "monthly_rate",
        "return_pct",
        "worse_net",
        "no_best_net",
        "power_events",
    ]
    fields += sorted({k for r in rows for k in r} - set(fields))
    with (OUT / "ranked.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    k: json.dumps(v, sort_keys=True, separators=(",", ":"))
                    if isinstance(v, (list, dict))
                    else v
                    for k, v in r.items()
                }
            )


if __name__ == "__main__":
    main()
