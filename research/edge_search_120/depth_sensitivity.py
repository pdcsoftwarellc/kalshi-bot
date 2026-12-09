"""Bound several frozen decisions as displayed size varies at the archived arrival price."""

import csv
from collections import Counter

from research.edge_search_120.c_public import dump, load
from research.edge_search_120.ranking import OUT


def envelope(eligible, payoffs):
    if not eligible:
        return None
    return [
        sum(min(0, x) for x in payoffs) / eligible,
        sum(max(0, x) for x in payoffs) / eligible,
    ]


def main():
    out = {}
    for code, sub in (("A1", "a_epl"), ("A2", "a_laliga")):
        r = load(OUT / sub / "score.json")["holdout"]
        assert r["switches"] == 0
        out[code] = {
            "eligible": r["eligible"],
            "alternative_selections": r["switches"],
            "paired_bounds": [0, 0],
            "reason": "Candidate and control submit the identical default order on every eligible fixture.",
        }
    for code in ("c1", "c2"):
        rows = [
            r
            for r in load(OUT / code / "event_ledger.json.gz")
            if r["split"] == "holdout" and r.get("eligible")
        ]
        triggers = [r for r in rows if r["trigger"]]
        feasible = [
            r for r in triggers if "arrival_ask" in r and r["arrival_ask"] <= r["cap"]
        ]
        assert all("arrival_ask" in r for r in triggers)
        # Both frozen cohorts have complete actual grades/fee schedules on all in-cap selected rows.
        assert all("fee" in r and "settle" in r for r in feasible)
        payoffs = [r["settle"] - r["arrival_ask"] - r["fee"] for r in feasible]
        out[code.upper()] = {
            "eligible": len(rows),
            "candidate_selections": len(triggers),
            "within_cap": len(feasible),
            "known_in_cap_net_cents_if_filled": payoffs,
            "arbitrary_displayed_size_net_per_eligible": envelope(len(rows), payoffs),
            "status": dict(Counter(r["status"] for r in triggers)),
        }
    with (OUT / "d_soccer/events.csv").open() as f:
        soccer = list(csv.DictReader(f))
    for rule in ("D1", "D2"):
        rows = [
            r
            for r in soccer
            if r["rule"] == rule
            and r["split"] == "later_dates"
            and (rule == "D2" or r["standalone_grade"] == "True")
            and r["trigger"] in ("True", "False")
        ]
        triggers = [r for r in rows if r["trigger"] == "True"]
        assert all(r["arrival_ask"] and r["ask"] for r in triggers)
        feasible = [r for r in triggers if float(r["arrival_ask"]) <= float(r["ask"])]
        assert all(r["official_payout"] and r["fill_fee"] for r in feasible)
        payoffs = [
            float(r["official_payout"]) - float(r["arrival_ask"]) - float(r["fill_fee"])
            for r in feasible
        ]
        out[rule] = {
            "eligible": len(rows),
            "candidate_selections": len(triggers),
            "within_cap": len(feasible),
            "known_in_cap_net_cents_if_filled": payoffs,
            "arbitrary_displayed_size_net_per_eligible": envelope(len(rows), payoffs),
            "source_verified": rule == "D1",
        }
    dump(
        OUT / "depth_sensitivity.json",
        {
            "assumptions": "Hold archived decision quotes, arrival prices and eligibility fixed. Allow zero to one contract at each in-cap selected price. Scope excludes absence of decision quotes. C/D bounds are absolute net on all eligible events. A bounds are paired because both arms submitted the same order. Weather decision quotes could not be identified and are omitted.",
            "rules": out,
        },
    )
    print(
        {
            k: v.get(
                "arbitrary_displayed_size_net_per_eligible", v.get("paired_bounds")
            )
            for k, v in out.items()
        }
    )


if __name__ == "__main__":
    main()
