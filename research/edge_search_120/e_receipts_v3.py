"""Chronological first-observed AAA releases with a test for stale newly dated pages.

This development-only derivative uses the published v1/v2 source extracts, never
exchange prices or settlements. Every decision can be recomputed from the
source prefix that ends at its receipt, without later corroboration.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

from research.edge_search_120.e_receipts import (
    ASOF,
    END,
    ET,
    OUT,
    START,
    digest,
    read,
    utc,
    write,
)


def decimal_map(source):
    return {k: Decimal(v) for k, v in source.items()}


def signed(d):
    return 1 if d > 0 else -1 if d < 0 else 0


def leg(row, day, field="current"):
    return {
        "value": row[field]["CA"],
        "value_date": day.isoformat(),
        "asof": row["aaa_asof"],
        "field": field,
        "source": row["source"],
        "receipt": row["receipt"],
        "kind": row["kind"],
    }


def stream(raw):
    first = {}
    vectors = {}
    evidence = []
    plans = {}
    warnings = []
    # Lexicographic reference order handles captures sharing a second.
    for r in sorted(raw, key=lambda x: (utc(x["receipt"]), x["source"])):
        now = utc(r["receipt"])
        d = date.fromisoformat(r["aaa_asof"])
        if now > ASOF or d > now.astimezone(ET).date():
            continue
        p = d - timedelta(days=1)
        value = Decimal(r["current"]["CA"])
        previous = first.get(p)
        candidate = first.get(d)
        full = decimal_map(r["current"]) if len(r["current"]) >= 48 else {}
        before = vectors.get(p)
        common = set(full) & set(before or {})
        changed = (
            sum(full[st] != before[st] for st in common) if len(common) >= 48 else None
        )
        before_value = Decimal(previous["value"]) if previous else None
        yesterday = r.get("yesterday", {}).get("CA")
        if d < START:
            reason = "prior_window_anchor"
        elif previous is None:
            reason = "no_prior_calendar_date_receipt"
        elif full:
            reason = (
                "new_full_state_vector"
                if changed is not None and changed > 0
                else "identical_prior_state_vector"
                if changed == 0
                else "no_prior_full_vector"
            )
        elif yesterday is None:
            reason = "no_current_date_evidence"
        elif Decimal(yesterday) != before_value:
            reason = "detail_yesterday_disagrees_with_known_prior"
        elif value == before_value:
            reason = "unchanged_detail_needs_vector_confirmation"
        else:
            reason = "dated_CA_current_changed_and_yesterday_matches"
        accepted = reason in (
            "prior_window_anchor",
            "new_full_state_vector",
            "dated_CA_current_changed_and_yesterday_matches",
        )
        event = {
            "day": d.isoformat(),
            "receipt": r["receipt"],
            "source": r["source"],
            "kind": r["kind"],
            "value": r["current"]["CA"],
            "printed_yesterday": yesterday,
            "changed_states": changed,
            "common_states": len(common),
            "reason": reason,
            "accepted_source": accepted,
        }
        evidence.append(event)
        if candidate is not None and Decimal(candidate["value"]) != value:
            known_prior = Decimal(first[p]["value"]) if p in first else None
            diff = {
                "type": "later_current_disagrees",
                "accepted_by_refresh_test": accepted,
                "first_value": candidate["value"],
                "observed_value": r["current"]["CA"],
                "changes_sign": None
                if known_prior is None
                else signed(Decimal(candidate["value"]) - known_prior)
                != signed(value - known_prior),
            }
            warnings.append({**event, **diff})
        if yesterday is not None and previous and Decimal(yesterday) != before_value:
            warnings.append(
                {
                    **event,
                    "type": "stated_yesterday_disagrees_with_prior_receipt",
                    "known_previous": previous["value"],
                }
            )
        if not accepted:
            continue
        if candidate is None:
            first[d] = leg(r, d)
            if previous is not None and d >= START:
                ca = first[d]
                delta = (value - before_value) * 100
                plans[d] = {
                    "receipt_utc": r["receipt"],
                    "current": ca,
                    "previous": dict(previous),
                    "change_cents": format(delta, "f"),
                    "change_sign": signed(delta),
                    "refresh_test": reason,
                    "states_changed": changed,
                    "states_compared": len(common),
                    "same_et_day": now.astimezone(ET).date() == d,
                    "prior_known_before_current": utc(previous["receipt"]) <= now,
                }
        if full and d not in vectors and value == Decimal(first[d]["value"]):
            vectors[d] = full
    return plans, evidence, warnings


def build():
    files = (
        "archive_inputs.json.gz",
        "homepage_inputs.json.gz",
        "commoncrawl_inputs.json.gz",
    )
    raw = [r for f in files for r in read(OUT / f)["rows"] if "receipt" in r]
    plans, evidence, warnings = stream(raw)
    by_date = {}
    for offset in range((END - START).days + 1):
        d = START + timedelta(days=offset)
        row = plans.get(d)
        es = [r for r in evidence if r["day"] == d.isoformat()]
        later = [w for w in warnings if w["day"] == d.isoformat()]
        # Prefix invariance is an executable guard against the lookup of later corrections.
        if row:
            cap = utc(row["receipt_utc"])
            prefix = [x for x in raw if utc(x["receipt"]) <= cap]
            earlier, _, _ = stream(prefix)
            if earlier.get(d) != row:
                raise AssertionError(f"noncausal decision {d}")
        first_label = es[0] if es else None
        earliest_reported_delta = (
            None
            if not row or not first_label
            else (Decimal(first_label["value"]) - Decimal(row["previous"]["value"]))
            * 100
        )
        by_date[d.isoformat()] = {
            "earliest_raw_date_label": first_label,
            "first_labeled_value_differs_from_selected": None
            if not row or not first_label
            else Decimal(first_label["value"]) != Decimal(row["current"]["value"]),
            "earliest_raw_change_cents_against_known_previous": None
            if earliest_reported_delta is None
            else format(earliest_reported_delta, "f"),
            "earliest_raw_vs_selected_change_sign_disagrees": None
            if earliest_reported_delta is None
            else signed(earliest_reported_delta) != row["change_sign"],
            "chronological_official": row,
            "explicitly_stale_earlier_observations": [
                v
                for v in es
                if row
                and utc(v["receipt"]) < utc(row["receipt_utc"])
                and not v["accepted_source"]
            ],
            "postdecision_or_conflicting_evidence": later,
        }
    results = {
        "by_date": by_date,
        "rows": [{"date": d, **v} for d, v in by_date.items()],
        "inputs": {f: digest((OUT / f).read_bytes()) for f in files},
        "base_v2_sha256": digest((OUT / "receipts_v2.json.gz").read_bytes()),
        "evidence": evidence,
        "warnings": warnings,
        "decision_rule": "Sort official observations by capture then source URL. A calendar date requires a previously captured preceding calendar day. Accept the first explicitly labeled current CA value when a full vector of >=48 comparable states has changed from the preceding accepted day's vector, or when a dated CA detail shows a changed current price and a Yesterday value equal to the known previous day's first accepted current. An unchanged CA detail without an independently changed state vector is ambiguous. Pre-window captured dates seed the detector. Later conflicts are logged; they cannot revoke a receipt. Changed vectors do not prove the actual first AAA publication. Internet Archive and Common Crawl receipt time bounds only. No GitHub-assigned date enters this tier.",
    }
    write(OUT / "receipts_v3.json.gz", results)
    print(
        "eligible",
        sum(x["chronological_official"] is not None for x in by_date.values()),
        "flagged",
        Counter(w["type"] for w in warnings),
        "sha",
        digest((OUT / "receipts_v3.json.gz").read_bytes()),
        flush=True,
    )


if __name__ == "__main__":
    build()
