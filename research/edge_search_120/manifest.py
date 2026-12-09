"""Build a searchable event index, preserving the differing eligibility and execution rules."""

import csv
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime

from research.edge_search_120.c_public import ROOT, dump, load
from research.edge_search_120.ranking import rank_rows

OUT = ROOT / "research/results/edge-search-120"
FIELDS = (
    "rule",
    "series",
    "date",
    "event",
    "market",
    "split",
    "source_verified",
    "eligible",
    "decision_utc",
    "arrival_utc",
    "action",
    "candidate_status",
    "control_status",
    "candidate_filled",
    "control_filled",
    "candidate_net_cents",
    "control_net_cents",
    "paired_change_cents",
    "details",
)


def table(name):
    with (OUT / name).open(newline="") as f:
        yield from csv.DictReader(f)


def flag(value):
    if value is None or value == "":
        return None
    if value not in ("True", "False", True, False, "1", "0"):
        raise ValueError(value)
    return value in ("True", True, "1")


def utc(value):
    if value in (None, ""):
        return None
    return datetime.fromtimestamp(float(value), UTC).isoformat()


def minus(a, b):
    if a in ("", None) or b in ("", None):
        return None
    return round(float(a) - float(b), 8)


def rows():
    for code, directory, series in [
        ("A1", "a_epl", "KXEPLTOTAL+KXEPLSCORE"),
        ("A2", "a_laliga", "KXLALIGA1HTOTAL+KXLALIGA1HSCORE"),
    ]:
        filename = directory + "/event_ledger.csv"
        for r in table(filename):
            eligible = flag(r["eligible"])
            action = (
                ("switch" if flag(r["switched"]) else "default route")
                if eligible
                else ""
            )
            yield (
                code,
                series,
                r["day"],
                r["game"],
                r["selected_ticker"],
                r["split"],
                True,
                eligible,
                utc(r["decision"]),
                utc(r["candidate_arrival"]),
                action,
                r["candidate_status"] or r["reason"],
                r["default_status"],
                flag(r["candidate_fill"]),
                flag(r["default_fill"]),
                r["candidate_net"],
                r["default_net"],
                r["paired"],
                filename,
            )
    filename = "b_weather/event-ledger.csv"
    for r in table(filename):
        source = flag(r["timing_verified"])
        eligible = flag(r["eligible"])
        c, k = r["candidate_pnl"], r["control_pnl"]
        yield (
            r["kind"],
            r["series"],
            r["date"],
            r["event"],
            r["candidate_ticker"],
            r["split"],
            source,
            eligible,
            r["decision_utc"],
            r["arrival_utc"],
            "evaluate NO" if eligible else "",
            r["candidate_status"],
            r["control_status"],
            (r["candidate_status"] == "archive-supported estimate") if c else None,
            (r["control_status"] == "archive-supported estimate") if k else None,
            c,
            k,
            minus(c, k),
            filename,
        )
    for code, series in [("C1", "KXBTCD+KXBTC15M"), ("C2", "KXBTC15M+KXETH15M")]:
        filename = code.lower() + "/event_ledger.json.gz"
        for r in load(OUT / filename):
            eligible = "trigger" in r
            trigger = r.get("trigger")
            candidate = r.get("candidate_net_actual", 0 if trigger is False else None)
            paired = r.get("paired", 0 if trigger is True else None)
            yield (
                code,
                series,
                r["date"],
                r["close"],
                r.get("ticker"),
                r["split"],
                True,
                eligible,
                r["decision"],
                r["arrival"],
                r.get("side") if trigger else ("skip" if eligible else ""),
                "filter skip" if trigger is False else r["status"],
                r["status"],
                r.get("candidate_fill", False if trigger is False else None),
                r.get("control_fill"),
                candidate,
                r.get("control_net_actual"),
                paired,
                filename,
            )
    filename = "d_soccer/events.csv"
    for r in table(filename):
        trigger = flag(r["trigger"])
        day = r["date"]
        split = (
            "development"
            if day < "2026-11-01"
            else ("prior_study_dates" if day <= "2026-11-25" else "later_dates")
        )
        yield (
            r["rule"],
            r["event"].split("-")[0],
            day,
            r["event"],
            r["ticker"],
            r["split"] or split,
            flag(r["standalone_grade"]) or False,
            trigger is not None,
            utc(r["decision"]),
            utc(int(r["decision"]) + 60) if r["decision"] else None,
            "YES" if trigger else ("skip" if trigger is False else ""),
            "filter skip" if trigger is False else r["status"],
            r["status"],
            flag(r["candidate_fills"]),
            flag(r["control_fills"]),
            r["candidate"],
            r["control"],
            r["difference"] or (0 if trigger is True else None),
            filename,
        )


def verify_ranked_cohorts(records):
    for s in rank_rows():
        code = s["rule"]
        split = {"A": "holdout", "B": "later", "C": "holdout", "D": "later_dates"}[
            code[0]
        ]
        cohort = [
            r
            for r in records
            if r["rule"] == code
            and r["split"] == split
            and r["eligible"]
            and (r["source_verified"] or code == "D2")
        ]
        assert len(cohort) == s["events"], code
        for column, count, mean in (
            ("candidate_net_cents", "net_known_events", "known_candidate_mean"),
            ("paired_change_cents", "paired_known_events", "known_paired_mean"),
        ):
            values = [float(r[column]) for r in cohort if r[column] not in ("", None)]
            assert len(values) == s[count], (code, column)
            if values:
                assert math.isclose(sum(values) / len(values), s[mean], abs_tol=1e-6), (
                    code,
                    column,
                )
        assert sum(bool(r["candidate_filled"]) for r in cohort) == s["fills"], code


def main():
    records = [dict(zip(FIELDS, row, strict=True)) for row in rows()]
    identities = {(r["rule"], r["event"]) for r in records}
    if len(identities) != len(records):
        raise ValueError("Duplicate event in registered rule")
    verify_ranked_cohorts(records)
    records.sort(key=lambda r: (r["rule"], r["date"], r["event"]))
    with (OUT / "events.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)
    coverage = defaultdict(Counter)
    for r in records:
        key = (r["rule"], r["series"], r["date"], r["split"])
        counts = coverage[key]
        counts["scheduled"] += 1
        counts["eligible"] += bool(r["eligible"])
        counts["verified_source_and_eligible"] += bool(
            r["source_verified"] and r["eligible"]
        )
        counts["candidate_net_known"] += r["candidate_net_cents"] not in (None, "")
        counts["paired_change_known"] += r["paired_change_cents"] not in (None, "")
        counts["supported_candidate_fills"] += bool(r["candidate_filled"])
    source = load(OUT / "b_weather/manifest.json")
    content = {
        "snapshot": "169e1c8d",
        "historical_as_of": source["asof_utc"],
        "original_recorder": "2026-11-21 to 2026-12-07 (partial), 23,141 cost-cache files",
        "registered_utc_window": ["2026-12-08T00:47:29Z", "2026-12-08T02:47:29Z"],
        "runtime_cutoff": source["sources"]["cutoff"],
        "records": len(records),
        "records_by_rule": dict(sorted(Counter(r["rule"] for r in records).items())),
        "series_date_split": [
            dict(rule=c, series=s, date=d, split=k, **v)
            for (c, s, d, k), v in sorted(coverage.items())
        ],
        "definition": "Each event belongs to one split per rule. An event can appear under two distinct rules. Eligibility precedes execution. Check source_verified separately. An empty return is missing. For an identical candidate/control order a missing common return still implies zero paired change. Absolute and paired known counts can differ.",
        "event_index": "events.csv",
        "detailed_inventories": {
            "A": "a_inventory/coverage_manifest.json.gz",
            "B": "b_weather/coverage.csv",
            "C1": "c1/coverage.json",
            "C2": "c2/coverage.json",
            "D": "d_soccer/quote_coverage_plan.json",
            "original": "../edge-discovery-2026-12-07/coverage.json",
        },
        "previous_studies": {
            "A": "a_inventory/previously_seen.json.gz",
            "B": "b_weather/provenance.json",
            "C": "c_inventory/holdout_provenance.json",
            "D": "d_soccer/provenance.json",
        },
        "dated_supplements": {
            "new_original_placements": "original_extension/new_mention_terms.csv",
            "new_original_ladders": "original_extension/new_decisions.json",
            "gas_source_release": "e_gas/events.csv",
            "NBA_historical_crossings": "f_history/primary_ledger.csv",
            "NBA_live_crossings": "f_live_points/metrics.json",
            "order_clock": "execution_audit/submission_matches.csv",
            "crypto_direct_books": "depth_calibration/matched_minutes.csv",
            "soccer_direct_books": "a_calibration/",
            "crypto_schedule_decisions": "live_depth/",
            "outside_cohort_book_audit": "c_calibration/",
            "unfiltered_mentions_spread": "mention_spread_audit/events.csv",
            "actual_mentions": "mention_live_execution/orders.csv",
            "womens_gtc_calibration": "wcbb_execution/event_ledger.csv",
            "crypto_markouts": "c_markout/signals.csv",
            "size_sensitivity": "depth_sensitivity.json",
            "power_demand_receipt": "c_ercot/same_evening_comparison.json",
            "gas_live_preflight": "e_gas_forward/series-inventory.json",
            "earlier_weather_receipts": "b_early_development/availability.csv",
            "last_original_rule_check": "original_closeout/summary.json",
        },
    }
    dump(OUT / "coverage.json", content)
    print(
        "Indexed",
        len(records),
        "event/rule records in",
        len(coverage),
        "rule/series/date/split groups",
    )


if __name__ == "__main__":
    main()
