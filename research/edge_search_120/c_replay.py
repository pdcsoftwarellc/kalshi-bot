"""Offline replay against the pinned markets, completed minute bars and trade IDs."""

import argparse
import hashlib
import math
from collections import Counter
from datetime import datetime
from statistics import NormalDist

import numpy as np

from research.edge_discovery.rules import fee, quote
from research.edge_search_120 import c1_backfill, c2_backfill
from research.edge_search_120.c1_backfill import ASOF, CUT, START, iso
from research.edge_search_120.c_public import ROOT, dump, load

MONTH = 365.2425 / 12
PROB = 0.05 / 8


def quote_evidence(bar):
    if not bar:
        return "absent_completed_bar"
    if bar["ask"] is None or bar["bid"] is None:
        return "missing_quoted_side"
    if not 0 < bar["bid"] < bar["ask"] < 100:
        return "observed_boundary_or_crossed"
    if not bar["active"]:
        return "no_observed_minute_activity"
    return "fresh_interior"


def event_row(name, meta, staged, costs):
    close = meta["close"]
    at = close - (300 if name == "c1" else 360)
    arrival = at + 60
    r = {
        "close": iso(close),
        "date": iso(close)[:10],
        "split": "dev" if close < CUT else "holdout",
        "decision": iso(at),
        "arrival": iso(arrival),
        "expiry": iso(arrival + 15),
        "status": meta["status"],
    }
    if not meta["eligible"]:
        return r
    bars = staged["bars"]
    roles = ("quarter", "lower", "higher") if name == "c1" else ("btc", "eth")
    offsets = (0,) if name == "c1" else (-60, 0)
    r["decision_quotes"] = {
        f"{role}_{off}": quote_evidence(
            bars.get(meta[role]["ticker"], {}).get(str(at + off))
        )
        for role in roles
        for off in offsets
    }
    sel, reason = (
        c1_backfill.select(meta, bars, costs)
        if name == "c1"
        else c2_backfill.select(meta, bars)
    )
    assert sel == staged["selection"] and reason == staged["status"]
    if not sel:
        return {**r, "status": reason}
    trigger = sel["advantage"] >= 3 if name == "c1" else sel["trigger"]
    r.update(
        sel, trigger=trigger, event=meta[sel["role"]]["event_ticker"], eligible=True
    )
    if name == "c1":
        r["opening_reference"] = meta["reference"]
        r["reference_published"] = meta["reference_settlement_ts"]
    arrival_bar = bars.get(sel["ticker"], {}).get(str(arrival))
    r["arrival_quote_evidence"] = quote_evidence(arrival_bar)
    q = quote(arrival_bar, arrival)
    if not q:
        return {**r, "status": "missing_arrival_quote"}
    r["arrival_ask"] = round(q[1] if sel["side"] == "yes" else 100 - q[0], 6)
    if r["arrival_ask"] > sel["cap"]:
        status = "observed_over_cap"
    else:
        tape = staged["trades"]
        supported = [
            x
            for x in tape
            if x["block"] is False
            and x["side"] == sel["side"]
            and float(x["size"]) >= 1
            and x[sel["side"]] <= r["arrival_ask"]
            and arrival < x["ts"] <= arrival + 15
        ]
        r["window_prints"] = len(tape)
        if not supported and any(
            x["block"] is None or x["side"] not in {"yes", "no"} for x in tape
        ):
            return {**r, "status": "incomplete_tape_metadata"}
        status = "supported_fill" if supported else "observed_no_print"
        if supported:
            r["support_print"] = supported[0]
    if status == "supported_fill":
        val = meta[sel["role"]].get("settlement_value_dollars")
        if val is None:
            return {**r, "status": "missing_settlement"}
        settlement = round(
            float(val) * 100 if sel["side"] == "yes" else (1 - float(val)) * 100, 6
        )
        paid = fee(costs, r["event"], arrival, r["arrival_ask"], False)
        if paid is None:
            return {**r, "status": "missing_fee"}
        r.update(settle=settlement, fee=paid)
        for k, px in [
            ("actual", r["arrival_ask"]),
            ("worse", min(100, r["arrival_ask"] + 1)),
            ("cap", r["cap"]),
        ]:
            f = fee(costs, r["event"], arrival, px, False)
            basis = round(px + f, 6)
            net = round(settlement - basis, 6)
            r["control_cost_" + k] = basis
            r["control_net_" + k] = net
            r["candidate_cost_" + k] = basis if trigger else 0
            r["candidate_net_" + k] = net if trigger else 0
    else:
        for arm in ("control", "candidate"):
            for k in ("actual", "worse", "cap"):
                r[f"{arm}_cost_{k}"] = 0
                r[f"{arm}_net_{k}"] = 0
    r.update(
        status=status,
        scorable=True,
        control_fill=status == "supported_fill",
        candidate_fill=status == "supported_fill" and trigger,
    )
    r["paired"] = round(r["candidate_net_actual"] - r["control_net_actual"], 6)
    return r


def grouped(observed):
    days = {}
    for r in observed:
        if r["date"] not in days:
            days[r["date"]] = np.zeros(4)
        days[r["date"]] += np.array(
            [1, r["candidate_net_actual"], r["control_net_actual"], r["paired"]]
        )
    return days


def intervals(rows, days):
    if not rows or len(days) < 2:
        return None
    # Preserve empty calendar days in serial-block resampling.
    grouped_values = grouped(rows)
    mat = np.array([grouped_values.get(day, np.zeros(4)) for day in days])
    n = len(mat)
    rng = np.random.default_rng(2026120801)
    result = {}
    for length, label in ((1, "date"), (3, "three_date")):
        # Circular blocks give each day exactly the same inclusion probability.
        starts = rng.integers(0, n, size=(50000, math.ceil(n / length)))
        picks = (starts[:, :, None] + np.arange(length)) % n
        picks = picks.reshape(len(starts), -1)[:, :n]
        agg = mat[picks].sum(axis=1)
        agg = agg[agg[:, 0] > 0]
        ci = np.quantile(agg[:, 1:] / agg[:, 0, None], [PROB / 2, 1 - PROB / 2], axis=0)
        result[label] = {
            k: ci[:, i].round(6).tolist()
            for i, k in enumerate(["candidate", "control", "paired"])
        }
    return result


def planning(rows, days):
    by = grouped(rows)
    if len(by) < 2 or len(rows) < 2:
        return None
    arr = np.array([by.get(d, np.zeros(4)) for d in days])
    n = len(rows)
    D = len(days)
    mu = sum(r["paired"] for r in rows) / n
    z = NormalDist().inv_cdf(1 - PROB / 2) + NormalDist().inv_cdf(0.8)
    resid = arr[:, 3] - mu * arr[:, 0]
    a = float(resid @ resid / (D - 1))
    # Newey-West/Bartlett adjacent-day dependence through two lags.
    b = a + 2 * sum(
        (1 - i / 3) * float(resid[i:] @ resid[:-i]) / (D - 1) for i in [1, 2] if D > i
    )

    def estimate(variance):
        if variance <= 1e-12:
            return None
        required = max(1, math.ceil(z * z * variance / (n / D)))
        return {"events": required, "days": math.ceil(required / (n / D))}

    return {
        "cluster": estimate(a),
        "three_day_HAC": estimate(b),
        "dev_events": n,
        "dev_dates": D,
        "dev_events_per_calendar_day": n / D,
        "alpha": PROB,
        "power": 0.8,
        "effect_cents": 1,
    }


def summary(rows, label):
    observed = [r for r in rows if r.get("scorable")]
    eligible = [r for r in rows if r.get("eligible")]
    days = sorted({r["date"] for r in rows})
    n = len(observed)
    lower = START if label == "dev" else CUT
    upper = CUT if label == "dev" else ASOF
    span = (upper - lower) / 86400
    s = {
        "scheduled": len(rows),
        "eligible": len(eligible),
        "scorable": n,
        "missing_eligible": len(eligible) - n,
        "calendar_days": span,
        "observed_dates": len({r["date"] for r in observed}),
        "date_spread": days,
        "statuses": Counter(r["status"] for r in rows),
        "candidate_signals": sum(r["trigger"] for r in eligible),
        "ambiguous_candidate_signals": sum(
            r["trigger"] for r in eligible if not r.get("scorable")
        ),
    }
    s["execution_coverage"] = {}
    for arm in ("candidate", "control"):
        selected = [r for r in eligible if arm == "control" or r["trigger"]]
        in_cap = [
            r for r in selected if "arrival_ask" in r and r["arrival_ask"] <= r["cap"]
        ]
        s["execution_coverage"][arm] = {
            "selected": len(selected),
            "missing_arrival_quote": sum(
                r["status"] == "missing_arrival_quote" for r in selected
            ),
            "observed_over_cap": sum(
                r["status"] == "observed_over_cap" for r in selected
            ),
            "fresh_in_cap": len(in_cap),
            "confirmed_print_supported": sum(
                r["status"] == "supported_fill" for r in in_cap
            ),
            "in_cap_without_support": sum(
                r["status"] == "observed_no_print" for r in in_cap
            ),
            "in_cap_empty_tape": sum(r.get("window_prints") == 0 for r in in_cap),
            "in_cap_nonempty_but_without_support": sum(
                r["status"] == "observed_no_print" and r.get("window_prints", 0) > 0
                for r in in_cap
            ),
        }
    s["eligible_arrival_quote_evidence"] = Counter(
        r["arrival_quote_evidence"] for r in eligible
    )
    s["missing_decision_detail"] = Counter(
        "|".join(sorted(set(r["decision_quotes"].values()) - {"fresh_interior"}))
        for r in rows
        if r["status"] == "missing_decision_quote"
    )
    if not n:
        return s
    s["candidate_fills"] = sum(r["candidate_fill"] for r in observed)
    s["control_fills"] = sum(r["control_fill"] for r in observed)
    fills = s["candidate_fills"]
    s["calendar_collection"] = {
        "days_for_16_supported_fills_at_observed_pace": math.ceil(16 * span / fills)
        if fills
        else None,
        "days_for_remaining_minimum_at_observed_pace": math.ceil(
            max(0, 16 - fills) * span / fills
        )
        if fills
        else None,
        "one_sided_95_poisson_upper_fills_per_day_when_zero": -math.log(0.05) / span
        if not fills
        else None,
        "days_for_30_known_paired_at_observed_pace": math.ceil(30 * span / n),
    }
    months = sorted({r["date"][:7] for r in rows})
    s["supported_fills_by_calendar_month"] = {
        m: {
            "candidate": sum(
                r["candidate_fill"] for r in observed if r["date"].startswith(m)
            ),
            "control": sum(
                r["control_fill"] for r in observed if r["date"].startswith(m)
            ),
            "event_slots": sum(r["date"].startswith(m) for r in rows),
        }
        for m in months
    }
    s["candidate_fills_per_month"] = s["candidate_fills"] / span * MONTH
    s["control_fills_per_month"] = s["control_fills"] / span * MONTH
    for version in ["actual", "worse", "cap"]:
        both = {}
        for arm in ["candidate", "control"]:
            nets = sum(r[f"{arm}_net_{version}"] for r in observed)
            basis = sum(r[f"{arm}_cost_{version}"] for r in observed)
            both[arm] = {
                "net_cents": nets,
                "net_per_event": nets / n,
                "basis_cents": basis,
                "return_pct": 100 * nets / basis if basis else None,
            }
        both["paired_per_event"] = (
            both["candidate"]["net_per_event"] - both["control"]["net_per_event"]
        )
        s[version] = both
    s["candidate_only_one_cent_worse_paired"] = (
        s["worse"]["candidate"]["net_per_event"]
        - s["actual"]["control"]["net_per_event"]
    )
    if n >= 2:
        paired_best = max(observed, key=lambda r: (r["paired"], r["close"]))
        candidate_best = max(
            observed, key=lambda r: (r["candidate_net_actual"], r["close"])
        )
        s["remove_best_paired"] = {
            "close": paired_best["close"],
            "paired_per_event": (
                sum(r["paired"] for r in observed) - paired_best["paired"]
            )
            / (n - 1),
        }
        s["remove_best_candidate"] = {
            "close": candidate_best["close"],
            "net_per_event": (
                sum(r["candidate_net_actual"] for r in observed)
                - candidate_best["candidate_net_actual"]
            )
            / (n - 1),
            "paired_per_event": (
                sum(r["paired"] for r in observed) - candidate_best["paired"]
            )
            / (n - 1),
        }
    s["uncertainty_99_375"] = intervals(observed, days)
    if label == "dev":
        s["power"] = planning(observed, days)
    s["candidate_fill_dates"] = len(
        {r["date"] for r in observed if r["candidate_fill"]}
    )
    s["minimum_information"] = (
        n >= 30 and s["observed_dates"] >= 10 and s["candidate_fills"] >= 16
    )
    # Bound missing arrival/P&L only for known filtered/unfiltered opportunities.
    missing = len(eligible) - n
    missing_triggers = sum(r["trigger"] for r in eligible if not r.get("scorable"))
    if eligible:
        net = s["actual"]["candidate"]["net_cents"]
        paired = sum(r["paired"] for r in observed)
        # A skipped candidate is structural zero even when its control lacks a quote.
        # When both arms submit the same order, their paired change is structural zero.
        candidate_known = len(eligible) - missing_triggers
        paired_known = n + missing_triggers
        s["known_eligible"] = {
            "candidate_events": candidate_known,
            "candidate_net_per_event": net / candidate_known
            if candidate_known
            else None,
            "paired_events": paired_known,
            "paired_per_event": paired / paired_known if paired_known else None,
        }
        known_bands = {}
        for metric, column, target in (
            ("candidate", "candidate_net_actual", "candidate_net_per_event"),
            ("paired", "paired", "paired_per_event"),
        ):
            known = []
            for row in eligible:
                if row.get("scorable"):
                    known.append(row)
                elif (metric == "candidate" and not row["trigger"]) or (
                    metric == "paired" and row["trigger"]
                ):
                    # A skipped order always earns zero. Identical orders always have
                    # zero differential, including when their common return is unknown.
                    known.append(
                        {
                            "date": row["date"],
                            "candidate_net_actual": 0,
                            "control_net_actual": 0,
                            "paired": 0,
                        }
                    )
            assert len(known) == s["known_eligible"][metric + "_events"]
            bands = intervals(known, days)
            if bands:
                assert (
                    abs(
                        sum(row[column] for row in known) / len(known)
                        - s["known_eligible"][target]
                    )
                    < 1e-8
                )
                known_bands[metric] = {
                    kind: values[metric] for kind, values in bands.items()
                }
        s["known_eligible"]["uncertainty_99_375"] = known_bands
        s["missing_eligible_sensitivity"] = {
            "candidate": [
                (net - 102 * missing_triggers) / len(eligible),
                (net + 100 * missing_triggers) / len(eligible),
            ],
            "paired": [
                (paired - 100 * (missing - missing_triggers)) / len(eligible),
                (paired + 102 * (missing - missing_triggers)) / len(eligible),
            ],
        }
    return s


def run(name):
    out = ROOT / "research/results/edge-search-120" / name
    pinned_files = (
        "coverage.json",
        "markets.json.gz",
        "fees.json",
        "execution.json.gz",
        "execution_requests.json.gz",
    )
    digests = {
        f: hashlib.sha256((out / f).read_bytes()).hexdigest() for f in pinned_files
    }
    manifest = out / "input_sha256.json"
    if manifest.exists():
        if digests != load(manifest):
            raise ValueError(
                f"Input checksum mismatch in {out}; preserve or restore the dated extract"
            )
    else:
        dump(manifest, digests)
    univ = load(out / "markets.json.gz")
    execution = load(out / "execution.json.gz")
    costs = load(out / "fees.json")
    rows = [
        event_row(name, meta, execution.get(key, {}), costs)
        for key, meta in sorted(univ.items())
    ]
    dump(out / "event_ledger.json.gz", rows)
    score = {
        label: summary([r for r in rows if r["split"] == label], label)
        for label in ("dev", "holdout")
    }
    score["evidence_sha256"] = {
        f: hashlib.sha256((out / f).read_bytes()).hexdigest()
        for f in (
            "coverage.json",
            "markets.json.gz",
            "fees.json",
            "execution.json.gz",
            "execution_requests.json.gz",
            "event_ledger.json.gz",
        )
    }
    score["card_sha256"] = hashlib.sha256(
        (ROOT / f"research/edge_search_120/{name}_protocol.md").read_bytes()
    ).hexdigest()
    if name == "c1":
        for label, split in score.items():
            if label not in ("dev", "holdout"):
                continue
            checks = Counter()
            advantages = []
            for e in rows:
                if e["split"] != label:
                    continue
                if "advantage" in e:
                    advantages.append(e["advantage"])
                meta = univ[str(round(datetime.fromisoformat(e["close"]).timestamp()))]
                if not meta["eligible"]:
                    continue
                vals = [
                    meta[k]["settlement_value_dollars"]
                    for k in ("lower", "quarter", "higher")
                ]
                if any(v is None for v in vals):
                    checks["no_complete_settlements"] += 1
                    continue
                lo, decision, hi = map(float, vals)
                checks["settlement_triads"] += 1
                checks["dominance_violations"] += not (lo >= decision >= hi)
                checks["fractional_settlement_triads"] += any(
                    v not in (0, 1) for v in [lo, decision, hi]
                )
            split["rule_payoff_check"] = checks
            split["maximum_fee_inclusive_discount"] = max(advantages, default=None)
    held = score["holdout"]
    if held.get("scorable"):
        bounds = held.get("uncertainty_99_375") or {}
        power = score["dev"].get("power") or {}
        sizes = [
            x["events"] for x in [power.get("cluster"), power.get("three_day_HAC")] if x
        ]
        post = held.get("remove_best_candidate") or {}
        gates = {
            "minimum_events_dates_fills": held["minimum_information"],
            "independent_date_lower_net_and_pair_positive": all(
                (bounds.get("date") or {}).get(key, [0])[0] > 0
                for key in ("candidate", "paired")
            ),
            "three_day_lower_net_and_pair_positive": all(
                (bounds.get("three_date") or {}).get(key, [0])[0] > 0
                for key in ("candidate", "paired")
            ),
            "positive_after_one_cent_worse": held["worse"]["candidate"]["net_per_event"]
            > 0
            and held["candidate_only_one_cent_worse_paired"] > 0,
            "positive_after_best_removed": post.get("net_per_event", 0) > 0
            and (held.get("remove_best_paired") or {}).get("paired_per_event", 0) > 0,
            "dev_planned_event_count_met": bool(sizes)
            and held["scorable"] >= max(sizes),
        }
        score["statistical_gates"] = gates
        score["all_historical_statistical_gates_pass"] = all(gates.values())
    score["as_of"] = iso(ASOF)
    dump(out / "summary.json", score)
    for label in ("dev", "holdout"):
        s = score[label]
        print(
            name,
            label,
            {
                k: s.get(k)
                for k in (
                    "scheduled",
                    "eligible",
                    "scorable",
                    "missing_eligible",
                    "candidate_signals",
                    "candidate_fills",
                    "control_fills",
                    "minimum_information",
                )
            },
            s.get("actual"),
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("test", choices=["c1", "c2", "both"], default="both", nargs="?")
    arg = p.parse_args()
    for name in ["c1", "c2"] if arg.test == "both" else [arg.test]:
        run(name)
