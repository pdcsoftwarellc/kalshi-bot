"""Reconstruct an exchange ID creation clock without publishing order IDs, then replay the fixed proxy."""

from __future__ import annotations
import argparse, csv, hashlib
from statistics import median
from uuid import UUID
from research.edge_search_120.a_source import load, save
from research.edge_search_120.wcbb_execution_inventory import OUT, REVIEW
from research.edge_search_120.wcbb_execution_score import indicators, matrix
from research.edge_search_120.wcbb_execution_market import EXPECTED


def extract():
    selected = load(OUT / "orders.json.gz")
    review = {
        r["id"]: r
        for r in load(REVIEW / "state.json")["orders"]
        if r["rule"] == "wcbb_low_rel15"
    }
    clocks = {}
    for r in selected:
        if not r["acknowledged"]:
            continue
        raw = review[r["id"]]["live"]["order_id"]
        if hashlib.sha256(raw.encode()).hexdigest() != r["order_id_sha256"]:
            raise ValueError("wrong identity")
        parsed = UUID(raw)
        if parsed.version != 7:
            continue
        unix_ms = parsed.int >> 80
        clocks[r["event"]] = {
            "anonymous_order_ref": r["order_id_sha256"][:16],
            "order_state_id": r["id"],
            "uuid_version": 7,
            "creation_epoch_ms": unix_ms,
            "creation_epoch_s": unix_ms / 1000,
        }
    save(OUT / "id_creation_clocks.json.gz", clocks)


def score():
    rows = load(OUT / "orders.json.gz")
    data = load(OUT / "public_inputs.json.gz")
    if data["selection_sha256"] != EXPECTED:
        raise ValueError("wrong data")
    clocks = load(OUT / "id_creation_clocks.json.gz")
    out = []
    for r in rows:
        if not r["acknowledged"]:
            continue
        c = clocks.get(r["event"])
        if not c:
            continue
        utc = c["creation_epoch_s"]
        tick = r["ticker"]
        d = data["data"][tick]
        if int(utc) != utc:
            raise ValueError(
                "this dataset was observed to use whole-second generation timestamps"
            )
        # Same conservative timing treatment as the primary ACK-second test, only as a sensitivity.
        start = utc + 1 + 2
        if start < d["earliest_mapped_arrival"] or start >= d["upper_bound_end"]:
            raise ValueError("window unavailable")
        p = indicators(d["tape"], r["side"], r["limit"], start, d["upper_bound_end"])
        ack = r["ack_row_time"]
        local = r["local_order_time"]
        out.append(
            {
                "event": r["event"],
                "date": r["date"],
                **c,
                "embedded_timestamp_minus_loop_s": round(utc - r["loop"], 6),
                "local_submit_second": local,
                "local_ack_second": ack,
                "ack_second_minus_generation_s": None if ack is None else ack - utc,
                "lies_in_submission_to_ack_range": None
                if ack is None or local is None
                else local <= utc < ack + 1,
                "modeled_arrival": start,
                "expiry": d["upper_bound_end"],
                "filled_qty": r["filled_qty"],
                "strict_prediction": p["strict_prediction"],
                "touch_or_strict_prediction": p["touch_or_strict_prediction"],
                "first_strict": p["first_strict"],
                "first_touch": p["first_touch"],
            }
        )
    with (OUT / "id_creation_ledger.csv").open("w", newline="") as fd:
        w = csv.DictWriter(fd, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    dt = [z["embedded_timestamp_minus_loop_s"] for z in out]
    missing = [z for z in out if z["local_ack_second"] is None]
    timed = [z for z in out if z["local_ack_second"] is not None]
    val = {
        "anonymous_v7_creation_timestamps": len(out),
        "all_encoded_milliseconds_represent_integer_seconds": all(
            c["creation_epoch_ms"] % 1000 == 0 for c in out
        ),
        "with_local_acknowledgements": len(timed),
        "generation_in_submission_ack_bracket": sum(
            r["lies_in_submission_to_ack_range"] for r in timed
        ),
        "same_second_as_ack": sum(
            r["ack_second_minus_generation_s"] == 0 for r in timed
        ),
        "one_second_earlier_than_ack": sum(
            r["ack_second_minus_generation_s"] == 1 for r in timed
        ),
        "derived_creation_minus_loop_seconds_min_median_max": [
            min(dt),
            median(dt),
            max(dt),
        ],
        "missing_local_ack_creation_minus_loop_s": [
            min(z["embedded_timestamp_minus_loop_s"] for z in missing),
            max(z["embedded_timestamp_minus_loop_s"] for z in missing),
        ],
        "all24_strict_at_generation_clock": matrix(out, "strict_prediction"),
        "remaining_five_strict_at_generation_clock": matrix(
            missing, "strict_prediction"
        ),
        "all24_through_or_touch_at_generation_clock": matrix(
            out, "touch_or_strict_prediction"
        ),
        "protocol": "supplemental timestamp provenance; generation second plus three seconds, including end-of-second and two seconds of modeled latency",
        "format_source": "https://www.rfc-editor.org/rfc/rfc9562.html#section-5.7",
    }
    save(OUT / "id_creation_summary.json", val)
    print(val)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--extract", action="store_true")
    a = p.parse_args()
    if a.extract:
        extract()
    score()
