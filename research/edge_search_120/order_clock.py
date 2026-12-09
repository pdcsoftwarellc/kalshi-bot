"""Narrow public-tape clock check on identifiable accepted college taker attempts."""

import csv

from research.edge_search_120.c1_backfill import trades
from research.edge_search_120.c_public import ROOT, Public, dump, load
from research.edge_search_120.execution_audit import OUT


def acquire():
    api = Public(ROOT / "data/raw/edge-search-120-ioc")
    records = {}
    with (OUT / "taker_events.csv").open() as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        # signal = next second after the pre-submission stdout entry. Arrival = signal + 2s.
        signal = float(r["arrival"]) - 2
        records[r["event"]] = trades(api, r["ticker"], signal - 2, signal + 4)
    dump(OUT / "submission_tape.json.gz", {"data": records, "requests": api.refs, "cutoff": api.cut})


def audit():
    windows = load(OUT / "submission_tape.json.gz")["data"]
    with (OUT / "taker_events.csv").open() as f:
        rows = list(csv.DictReader(f))
    print("example fields", list(next((t for w in windows.values() for t in w), {})))
    results = []
    for r in rows:
        signal = float(r["arrival"]) - 2
        actual = float(r["actual_avg_price"])
        qty = float(r["actual_fill_qty"])
        side = r["side"]
        cap = float(r["ask"])
        tape = windows[r["event"]]
        volume = 0.0
        at = 0.0
        exact = 0
        first = None
        for t in tape:
            when = t["ts"]
            if t["block"] is not False or t["side"] != side or not signal - 1 <= when <= signal + 3:
                continue
            px = t[side]
            if px <= cap + 1e-7:
                volume += float(t["size"])
                if first is None:
                    first = when
            if abs(px - actual) < 0.005:
                at += float(t["size"])
                if abs(float(t["size"]) - qty) < 1e-7:
                    exact += 1
        results.append(
            {
                "event": r["event"],
                "ticker": r["ticker"],
                "date": r["date"],
                "observed": True,
                "actual_qty": qty,
                "cap": cap,
                "avg_fill_price": actual,
                "same_side_size_to_cap": volume,
                "same_price_volume": at,
                "number_exact_price_and_qty_prints": exact,
                "earliest_at_cap_offset_from_log_second": None if first is None else first - (signal - 1),
                "later_tape_proxy": r["tape_positive"],
            }
        )
    with (OUT / "submission_matches.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)
    dump(
        OUT / "submission_summary.json",
        {
            "events": len(results),
            "positive_cap_volume": sum(r["same_side_size_to_cap"] >= 1 for r in results),
            "price_volume_covers_actual_qty": sum(
                r["same_price_volume"] >= r["actual_qty"] - 1e-7 for r in results
            ),
            "one_exact_price_qty": sum(r["number_exact_price_and_qty_prints"] == 1 for r in results),
            "multiple_exact_price_qty": sum(r["number_exact_price_and_qty_prints"] > 1 for r in results),
        },
    )


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser()
    cli.add_argument("--acquire", action="store_true")
    args = cli.parse_args()
    if args.acquire:
        acquire()
    audit()
