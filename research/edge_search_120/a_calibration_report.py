"""Offline verification of timed direct soccer orderbooks against the archive corroboration proxy."""

import csv
import gzip
import hashlib
from collections import defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from statistics import median
from research.edge_search_120.a_calibrate import DIR, FIRST, LAST
from research.edge_search_120.a_catalog import CACHE
from research.edge_search_120.a_source import load, save


def level(book):
    levels = sorted(
        (
            (float(p), float(q))
            for p, q in book["response"]["orderbook_fp"]["no_dollars"]
            if float(q) > 0
        ),
        reverse=True,
    )
    return (round(100 * (1 - levels[0][0]), 6), levels[0][1]) if levels else (None, 0)


def analyze(final=False, raw=False):
    rows = load(DIR / "read_only_calibration.json")
    exact = {(r["epoch"], r["ticker"]): r for r in rows}
    events = {r["epoch"] for r in rows}
    out = []
    request_times = {}
    for epoch in sorted(events):
        p = load(DIR / f"{epoch}.json.gz")
        for ticker in sorted(p["decision"]):
            d = p["decision"][ticker]
            a = p["arrival"][ticker]
            r = exact[epoch, ticker]
            dp, dsize = level(d)
            ap, asize = level(a)
            # One contract entirely at the displayed best price. If an individual level is <1,
            # retain an unknown here instead of granting a fill from an average execution price.
            ok = bool(
                dsize >= 1
                and asize >= 1
                and dp is not None
                and ap is not None
                and ap <= dp + 1
                and d["received"] <= epoch
                and a["sent"] >= epoch + 2
            )
            if dsize >= 1 and asize >= 1 and ok != r["direct_supported"]:
                raise ValueError(
                    "disagreement with originally recorded one-contract check"
                )
            out.append(
                {
                    **r,
                    "decision_best_size": dsize,
                    "arrival_best_size": asize,
                    "decision_best_ask": dp,
                    "arrival_best_ask": ap,
                    "confirmed_best_level_comparison": ok,
                    "seconds_between_direct_receipts": round(
                        a["received"] - d["received"], 4
                    ),
                    "decision_http_roundtrip_s": round(d["received"] - d["sent"], 4),
                    "arrival_http_roundtrip_s": round(a["received"] - a["sent"], 4),
                    "server_date_lag_decision_s": round(
                        d["received"]
                        - parsedate_to_datetime(d["server_date"]).timestamp(),
                        4,
                    )
                    if d.get("server_date")
                    else None,
                    "server_date_lag_arrival_s": round(
                        a["received"]
                        - parsedate_to_datetime(a["server_date"]).timestamp(),
                        4,
                    )
                    if a.get("server_date")
                    else None,
                }
            )
            for name, x in (("decision", d), ("arrival", a)):
                request_times[epoch, name] = (
                    x["sent"],
                    x["received"],
                    x.get("http_age"),
                )
    with (DIR / "event_ledger.csv").open("w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(out[0]))
        wr.writeheader()
        wr.writerows(out)

    def rng(v):
        return [round(min(v), 4), round(median(v), 4), round(max(v), 4)] if v else []

    cats = defaultdict(list)
    for r in out:
        cats[r["ticker"]].append(r)
    summary = {
        "scheduled_rounds": int((LAST - FIRST) / 600 + 1),
        "rows": len(out),
        "observed_rounds": len(events),
        "markets": len(cats),
        "first_utc": datetime.fromtimestamp(min(events), timezone.utc).isoformat(),
        "last_utc": datetime.fromtimestamp(max(events), timezone.utc).isoformat(),
        "direct_full_contract": sum(r["confirmed_best_level_comparison"] for r in out),
        "archive_joint_proxy": sum(r["archive_joint_proxy"] for r in out),
        "archive_arrival_candle_present": sum(
            r["arrival_candle_observed"] for r in out
        ),
        "archive_any_tape_print": sum(r["n_trades"] > 0 for r in out),
        "archive_admissible_volume": sum(r["same_side_print_size"] for r in out),
        "ask_moved": sum(r["decision_best_ask"] != r["arrival_best_ask"] for r in out),
        "min_best_qty_each_receipt": min(
            min(r["decision_best_size"], r["arrival_best_size"]) for r in out
        ),
        "decision_receipt_minus_wall_s": rng([r["decision_lag_s"] for r in out]),
        "arrival_receipt_minus_wall_s": rng([r["arrival_lag_s"] for r in out]),
        "book_pair_separation_s": rng(
            [r["seconds_between_direct_receipts"] for r in out]
        ),
        "http_roundtrip_s": rng([rr - ss for ss, rr, _ in request_times.values()]),
        "by_market": {
            t: {
                "rows": len(v),
                "direct": sum(r["confirmed_best_level_comparison"] for r in v),
                "archive": sum(r["archive_joint_proxy"] for r in v),
                "min_best_available": min(
                    min(r["decision_best_size"], r["arrival_best_size"]) for r in v
                ),
                "decision_ask_range": [
                    min(r["decision_best_ask"] for r in v),
                    max(r["decision_best_ask"] for r in v),
                ],
            }
            for t, v in cats.items()
        },
    }
    if final and len(events) != summary["scheduled_rounds"]:
        raise ValueError("missing scheduled observation")
    save(DIR / "summary.json", summary)
    md = [
        "# Displayed soccer depth versus the archive fill proxy",
        "",
        f"The live read-only recorder observed four upcoming default-route markets across {len(events)} ten-minute intervals on December 8 UTC. A one-contract YES purchase was available at the best ask before the signal and remained within a 1¢ price limit at the arrival snapshot in {summary['direct_full_contract']}/{len(out)} comparisons. The archive candle-and-print proxy supported {summary['archive_joint_proxy']}/{len(out)}. These repeated measurements cover four markets on one overnight period. Historical execution and a population fill rate remain unknown.",
        "",
        "| Market | Comparisons | Displayed one-contract support | Archive support | Smallest displayed best quantity |",
        "|---|---:|---:|---:|---:|",
    ]
    for t, v in summary["by_market"].items():
        md.append(
            f"| {t} | {v['rows']} | {v['direct']} | {v['archive']} | {v['min_best_available']:.2f} |"
        )
    md.extend(
        [
            "",
            f"Direct receipts ran from {summary['first_utc']} through {summary['last_utc']}. Decision responses arrived {abs(summary['decision_receipt_minus_wall_s'][2]):.2f}–{abs(summary['decision_receipt_minus_wall_s'][0]):.2f} seconds before the reference minute. Arrival responses arrived {summary['arrival_receipt_minus_wall_s'][0]:.2f}–{summary['arrival_receipt_minus_wall_s'][2]:.2f} seconds after it. The median interval between book receipts was {summary['book_pair_separation_s'][1]:.2f}s. The data contain no standing time guarantee between the two responses.",
            "",
            f"The four books are match totals or first-half totals. The paired scoreless-score markets were absent from the captured book universe. No route switch, live order or new trading trial followed from this calibration. Across all {len(out)} corresponding post-arrival tape windows, {summary['archive_any_tape_print']} had any trade. {summary['archive_arrival_candle_present']} had a valid two-sided arrival candle. Zero tape volume excludes fills under the historical joint proxy even when a one-lot was displayed. The A1/A2 routing decisions still selected the same side and instrument in both arms.",
            "",
            "The archive probes resample each instrument from two seconds after the reference minute through the next minute. The displayed arrival is the actual response receipt, recorded on each row. The observed data are suitable for checking whether the proxy missed displayed liquidity. Exact fills, cancellations after receipt and historical execution remain unknown. [Market-level timestamps](event_ledger.csv) · [Numerical summary](summary.json)",
            "",
            "Rebuild from the portable historical summaries and saved book payloads with `python -m research.edge_search_120.a_calibration_report`. Re-acquiring the archival windows uses `python -m research.edge_search_120.a_calibrate summarize`.",
        ]
    )
    (DIR / "report.md").write_text("\n".join(md) + "\n")
    keys = load(DIR / "requests.json.gz")
    for k, v in keys.items() if raw else []:
        assert (
            hashlib.sha256(
                gzip.decompress((CACHE / (k + ".json.gz")).read_bytes())
            ).hexdigest()
            == v["sha256"]
        )
    files = [f for f in DIR.iterdir() if f.is_file() and f.name != "manifest.json.gz"]
    save(
        DIR / "manifest.json.gz",
        {
            "files_sha256": {
                f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sorted(files)
            },
            "archived_GET_requests": len(keys),
            "observations": len(out),
            "final": len(events) == summary["scheduled_rounds"],
        },
    )
    print(summary)


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--final", action="store_true")
    p.add_argument("--raw", action="store_true")
    args = p.parse_args()
    analyze(args.final, args.raw)
