"""Offline diagnostic on the frozen claims coverage ledger and public settlement evidence."""

import argparse
from collections import Counter
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from statistics import mean

import numpy as np

from research.edge_forward.nba_rules import taker_fee
from research.next_edges.claims_coverage import OUT, atomic, digest, number, read, save

HUNDRED = Decimal(100)
ARMS = ("candidate", "control")


def arm(leg, row, payout, market, fees, cost_quantum_dollars):
    side = row[leg + "_side"]
    if not row["priceable"] or payout is None or not market:
        return None
    q = row["arrival_quote"]
    ask = number(q["ask_cents"]) if side == "YES" else HUNDRED - number(q["bid_cents"])
    when = datetime.fromisoformat(row["arrival_et"]).timestamp()
    cash = payout * HUNDRED if side == "YES" else (1 - payout) * HUNDRED

    def leg_at(px):
        if px >= HUNDRED:
            return None
        f = number(taker_fee(fees, market, when, px))
        if f is None:
            return None
        quantum_cents = Decimal(str(cost_quantum_dollars)) * HUNDRED
        cost = ((px + f) / quantum_cents).to_integral_value(
            rounding=ROUND_CEILING
        ) * quantum_cents
        return {
            "ask_cents": float(px),
            "fee_cents": float(cost - px),
            "cost_cents": float(cost),
            "net_cents": float(cash - cost),
        }

    normal = leg_at(ask)
    if not normal:
        return None
    return {**normal, "payout_cents": float(cash), "one_cent_worse": leg_at(ask + 1)}


def signature(out):
    registration = read(out / "quote-estimate-registration.json")
    for file, k in (
        ("event-ledger.json", "event_ledger_sha256"),
        ("forecasts.json", "forecasts_sha256"),
        ("candles.json.gz", "quotes_archive_sha256"),
        ("quote-estimate-protocol.md", "protocol_sha256"),
    ):
        if digest((out / file).read_bytes()) != registration[k]:
            raise ValueError(f"Registered file changed: {file}")


def score(out):
    signature(out)
    base = read(out / "event-ledger.json")
    evidence = read(out / "entry-evidence.json")
    official = read(out / "outcomes.json")
    if set(official) != {r["event"] for r in base}:
        raise ValueError("Official-release universe mismatch")
    if set(evidence["tape"]) != {r["selected"] for r in base if r["priceable"]}:
        raise ValueError("Tape universe mismatch")
    if set(evidence["settlements"]) != {r["selected"] for r in base if r["selected"]}:
        raise ValueError("Settlement universe mismatch")
    rows = []
    for r in base:
        s = evidence["settlements"].get(r["selected"], {})
        payout = number(s.get("settlement_value_dollars"))
        if s and (s["ticker"] != r["selected"] or s["event_ticker"] != r["event"]):
            raise ValueError("Wrong settlement identity")
        if (
            s.get("status") not in ("finalized", "settled")
            or payout is None
            or not 0 <= payout <= 1
        ):
            payout = None
        o = official[r["event"]]
        obs = o.get("initial_claims")
        exp = number(s.get("expiration_value"))
        tape = evidence["tape"].get(r["selected"]) or {}
        entry = {
            "event": r["event"],
            "ticker": r["selected"],
            "target_week": r["expected_target_week"],
            "threshold": r["threshold"],
            "candidate_forecast": r["four_week_average"],
            "control_forecast": r["weekly_claims"],
            "official_initial_claims": obs,
            "source_quality": o.get("source_quality"),
            "exchange_expiration_value": str(exp) if exp is not None else None,
            "official_exchange_values_differ": (exp != number(obs))
            if obs is not None and exp is not None
            else None,
            "actual_yes_payout_cents": float(payout * HUNDRED)
            if payout is not None
            else None,
            "settlement_status": s.get("status"),
            "priceable": r["priceable"],
            "both_minutes_active": r["priceable_with_activity"],
            "disagreement": r["disagreement"],
            "tape_complete": tape.get("complete"),
            "prints": tape.get("print_count"),
            "ambiguous_prints": tape.get("ambiguous_count"),
            "fee_verified": tape.get("fee_verified"),
            "fee_evidence_status": tape.get("fee_evidence_status"),
            "cost_quantum_dollars": tape.get("cost_quantum_dollars"),
        }
        official_yes = None
        if obs is not None:
            official_yes = (
                obs >= r["threshold"]
                if r["comparator"] == ">="
                else obs > r["threshold"]
            )
        entry["official_cash_grade_differs"] = (
            (Decimal(int(official_yes)) != payout)
            if official_yes is not None and payout is not None
            else None
        )
        for leg in ARMS:
            side = r[leg + "_side"]
            entry[leg + "_side"] = side
            forecast = entry[leg + "_forecast"]
            entry[leg + "_absolute_error"] = (
                abs(forecast - obs) if obs is not None else None
            )
            entry[leg + "_exchange_correct"] = (
                (side == ("YES" if payout == 1 else "NO")) if payout in (0, 1) else None
            )
            entry[leg + "_print_supported"] = tape.get(leg + "_supported")
            entry[leg] = arm(
                leg,
                r,
                payout,
                s,
                evidence["fee_info"],
                tape.get("cost_quantum_dollars"),
            )
        if all(entry[a] for a in ARMS):
            entry["paired_net_cents"] = round(
                entry["candidate"]["net_cents"] - entry["control"]["net_cents"], 6
            )
        else:
            entry["paired_net_cents"] = None
        rows.append(entry)
    return rows


def stats(rows):
    if not rows:
        return {"n": 0}
    if len({r["event"][-7:] for r in rows}) != len(rows):
        raise ValueError("Bootstrap requires one release per calendar date")
    result = {"n": len(rows)}
    ix = np.random.default_rng(1208).integers(0, len(rows), size=(10000, len(rows)))
    diffs = np.array([r["paired_net_cents"] for r in rows])
    for leg in ARMS:
        vals = np.array([r[leg]["net_cents"] for r in rows])
        costs = [r[leg]["cost_cents"] for r in rows]
        result[leg + "_mean_net"] = float(vals.mean())
        result[leg + "_mean_net_ci97p5"] = np.quantile(
            vals[ix].mean(axis=1), [0.0125, 0.9875]
        ).tolist()
        result[leg + "_return_pct"] = float(100 * vals.sum() / sum(costs))
        result[leg + "_net_at_one_cent_worse"] = (
            mean(r[leg]["one_cent_worse"]["net_cents"] for r in rows)
            if all(r[leg]["one_cent_worse"] for r in rows)
            else None
        )
    result["mean_paired_net"] = float(diffs.mean())
    result["paired_ci97p5"] = np.quantile(
        diffs[ix].mean(axis=1), [0.0125, 0.9875]
    ).tolist()
    result["paired_both_one_cent_worse"] = (
        result["candidate_net_at_one_cent_worse"]
        - result["control_net_at_one_cent_worse"]
        if all(result[a + "_net_at_one_cent_worse"] is not None for a in ARMS)
        else None
    )
    result["worse_candidate_minus_unstressed_control"] = (
        result["candidate_net_at_one_cent_worse"] - result["control_mean_net"]
        if result["candidate_net_at_one_cent_worse"] is not None
        else None
    )
    return result


def summarize(rows):
    valid = [r for r in rows if r["paired_net_cents"] is not None]
    sources = [r for r in rows if r["official_initial_claims"] is not None]
    best = max(valid, key=lambda r: r["candidate"]["net_cents"], default=None)
    binary = [r for r in rows if r["candidate_exchange_correct"] is not None]
    return {
        "n_events": len(rows),
        "official_first_print_events": len(sources),
        "source_labels": dict(Counter(r["source_quality"] for r in rows)),
        "candidate_mean_abs_error": mean(r["candidate_absolute_error"] for r in sources)
        if sources
        else None,
        "control_mean_abs_error": mean(r["control_absolute_error"] for r in sources)
        if sources
        else None,
        "exchange_grade_events": sum(
            r["actual_yes_payout_cents"] is not None for r in rows
        ),
        "binary_events": len(binary),
        "candidate_exchange_correct": sum(
            r["candidate_exchange_correct"] for r in binary
        ),
        "control_exchange_correct": sum(r["control_exchange_correct"] for r in binary),
        "fractional_grades": [
            r["event"]
            for r in rows
            if r["actual_yes_payout_cents"] not in (0, 100, None)
        ],
        "official_exchange_expiration_differences": [
            r["event"] for r in rows if r["official_exchange_values_differ"]
        ],
        "official_exchange_grade_differences": [
            r["event"] for r in rows if r["official_cash_grade_differs"]
        ],
        "quoted": stats(valid),
        "verified_fee_subset": stats([r for r in valid if r["fee_verified"] is True]),
        "activity_subset": stats([r for r in valid if r["both_minutes_active"]]),
        "disagreement_subset": stats([r for r in valid if r["disagreement"]]),
        "dropped_best_event": best["event"] if best else None,
        "excluding_best": stats([r for r in valid if r is not best]),
        "tape_complete": sum(r["tape_complete"] is True for r in rows),
        "tape_prints": sum(r["prints"] or 0 for r in rows),
        "ambiguous_prints": sum(r["ambiguous_prints"] or 0 for r in rows),
        "candidate_tape_supported": sum(
            r["candidate_print_supported"] is True for r in rows
        ),
        "control_tape_supported": sum(
            r["control_print_supported"] is True for r in rows
        ),
    }


def render(s):
    def money(n):
        return f"{n:+.2f}¢"

    def interval(v):
        return f"{money(v[0])} to {money(v[1])}"

    q = s["quoted"]
    comparison = [
        "| Quoted releases | Count | Four-week net | Latest-week net | Paired improvement |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, key in (
        ("Both closing quotes", "quoted"),
        ("Event metadata predates entry", "verified_fee_subset"),
        ("Activity in both minutes", "activity_subset"),
        ("Forecasts disagree", "disagreement_subset"),
        ("Best release removed", "excluding_best"),
    ):
        g = s[key]
        if g["n"]:
            comparison.append(
                f"| {label} | {g['n']} | {money(g['candidate_mean_net'])} | {money(g['control_mean_net'])} | {money(g['mean_paired_net'])} |"
            )
    lines = [
        "# Weekly initial claims forecast and quoted-entry diagnostic",
        "**Drop the four-week-average rule at this entry time.** Carrying forward the previous weekly figure gave lower forecast error and more correct contract sides. Neither policy produced a tape-supported entry. The control's positive quoted result provides insufficient evidence to promote it.",
        f"**Net per eligible release and paired improvement over all {s['n_events']} releases remain unknown.** The quoted estimate covers {q['n']} releases. It prices one hypothetical contract at the 10:01 a.m. Eastern ask, using the recorded series fee schedule and actual Kalshi cash settlement. For {s['verified_fee_subset']['n']} of those releases, event metadata last updated by entry showed no override. The other estimates assume the series fee applied. The public fee-changes endpoint provides pending changes only. The remaining unpriced releases have unknown P&L.",
        "\n".join(comparison),
        f"On the {q['n']} priced releases, the candidate’s descriptive week-bootstrap 97.5% interval for mean net was {interval(q['candidate_mean_net_ci97p5'])}. The interval for its paired improvement was {interval(q['paired_ci97p5'])}. The fee-inclusive aggregate returns on simulated spend were {q['candidate_return_pct']:+.2f}% and {q['control_return_pct']:+.2f}% for the four-week and latest-week forecasts. The best candidate release was {s['dropped_best_event']}.",
        f"Moving both purchases one cent against each policy and recalculating fees gave {money(q['candidate_net_at_one_cent_worse'])} and {money(q['control_net_at_one_cent_worse'])} per priced release, with {money(q['paired_both_one_cent_worse'])} paired. Moving only the candidate purchase gave {money(q['worse_candidate_minus_unstressed_control'])} relative to the original control.",
        f"The selected contracts had {s['exchange_grade_events']} recorded final payouts, including {len(s['fractional_grades'])} fractional payouts. On the {s['binary_events']} binary settlements the four-week candidate chose the correct side {s['candidate_exchange_correct']} times and the latest-week control {s['control_exchange_correct']} times. On {s['official_first_print_events']} available initial claims observations, mean absolute errors were {s['candidate_mean_abs_error']:,.0f} claims and {s['control_mean_abs_error']:,.0f} claims, respectively. The accompanying source records distinguish release-day vintage data from dated issuer evidence. October 2, 2025 is retained as a market event with a suspended publication.",
        f"The tape query completed for {s['tape_complete']} priced events and found {s['tape_prints']} public prints strictly after arrival and within 15 seconds. Candidate entries with qualifying support numbered {s['candidate_tape_supported']}, control entries {s['control_tape_supported']}. Prints with ambiguous metadata numbered {s['ambiguous_prints']}. Historical candles carry no displayed size.",
        "The fee calculation uses whole-cent direct-member cost rounding before the May 28, 2026 precision change and hundredth-cent rounding afterward. [Kalshi API changelog](https://docs.kalshi.com/changelog) · [Fee rounding](https://docs.kalshi.com/getting_started/fee_rounding)",
        "The archive leaves the number of executable one-contract entries per month unestimated. The missing observation is a timestamped one-contract direct offer on the chosen side at both 10:00 and 10:01 a.m. Eastern the day before a listed claims release, followed by its settlement. A weekly release offers at most one new event, and the time to a supported fill is unknown.",
        "[Coverage study](report.md) · [Registered diagnostic](quote-estimate-protocol.md) · [Per-release cash and forecast ledger](quote-estimate-ledger.json) · [Settlement, fee and tape evidence](entry-evidence.json) · [First-release sources](outcomes.json) · [Statistics](quote-estimate-summary.json)",
        "Replay offline from the main checkout with `.venv/bin/python -m research.next_edges.claims_quote_estimate`.",
    ]
    return "\n\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT)
    out = p.parse_args().out
    rows = score(out)
    s = summarize(rows)
    save(out / "quote-estimate-ledger.json", rows)
    save(out / "quote-estimate-summary.json", s)
    atomic(out / "quote-estimate.md", render(s).encode())
    print(s)


if __name__ == "__main__":
    main()
