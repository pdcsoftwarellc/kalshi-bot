"""Check archive decision quotes against two independently received public books."""

import argparse
from collections import Counter
from datetime import UTC, datetime
from math import isfinite
from statistics import median

from research.edge_discovery.rules import quote
from research.edge_search_120.c2_backfill import select
from research.edge_search_120.c_depth_calibration import OUT, observations
from research.edge_search_120.c_public import dump, load, timestamp


def acquire():
    fixture = load(OUT / "source_windows.json.gz")
    evidence = {str(x["close"]): {} for x in fixture}
    sources = {}
    for asset in ("btc", "eth"):
        books, sources[asset] = observations(asset)
        for row in fixture:
            group = evidence[str(row["close"])]
            book = books.get(row[asset]["ticker"]) if row.get(asset) else None
            for at in [row["decision"] - 60, row["decision"]]:
                key = asset + "|" + str(at)
                if book is None:
                    group[key] = None
                    continue
                eligible = book[book.ts_recv <= datetime.fromtimestamp(at, UTC)]
                if eligible.empty:
                    group[key] = None
                    continue
                x = eligible.iloc[-1]
                group[key] = {
                    k: float(x[k]) if isfinite(x[k]) else None
                    for k in ("yes_bid", "yes_ask", "yes_ask_size", "yes_bid_size")
                }
                group[key].update(
                    ts_recv=x.ts_recv.isoformat(), ts_venue=x.ts_venue.isoformat()
                )
    dump(OUT / "signal_book_windows.json.gz", evidence)
    dump(OUT / "signal_book_sources.json", sources)


def score():
    outside = load(OUT / "signal_book_windows.json.gz")
    events, samples = [], []
    for row in load(OUT / "source_windows.json.gz"):
        at = row["decision"]
        quotes = {}
        for asset in ("btc", "eth"):
            if not row.get(asset):
                continue
            t = row[asset]["ticker"]
            bars = quotes.setdefault(t, {})
            for checkpoint in [at - 60, at]:
                r = {
                    "ticker": t,
                    "asset": asset,
                    "close": row["close"],
                    "time": checkpoint,
                }
                samples.append(r)
                bar = row.get("candles", {}).get(t, {}).get(str(checkpoint))
                official = quote(bar, checkpoint)
                if official:
                    r.update(archive_bid=official[0], archive_ask=official[1])
                book = outside[str(row["close"])].get(asset + "|" + str(checkpoint))
                if not book:
                    r["status"] = "no_recorded_book"
                    continue
                age = checkpoint - timestamp(book["ts_recv"])
                assert age >= 0
                r.update(quote_receipt_age=age)
                if age > 2:
                    r["status"] = "stale_recorded_book"
                    continue
                bid, ask = book["yes_bid"], book["yes_ask"]
                if bid is None or ask is None or not 0 < bid < ask < 1:
                    r["status"] = "no_interior_recorded_book"
                    continue
                sizes = [book["yes_bid_size"], book["yes_ask_size"]]
                if any(s is None or s < 1 for s in sizes):
                    r["status"] = "less_than_one_displayed"
                    continue
                bid, ask = round(bid * 100, 6), round(ask * 100, 6)
                r.update(direct_bid=bid, direct_ask=ask)
                bars[str(checkpoint)] = {
                    "end": checkpoint,
                    "active": True,
                    "bid": bid,
                    "ask": ask,
                }
                if not official:
                    r["status"] = "archive_quote_unavailable"
                    continue
                r.update(
                    status="compared",
                    exact_both=(bid, ask) == tuple(official),
                    midpoint_error_cents=round((bid + ask - sum(official)) / 2, 6),
                )
        e = {"close": row["close"]}
        events.append(e)
        for label, bars in (("archive", row.get("candles", {})), ("direct", quotes)):
            if not (row.get("eth") and row.get("btc")):
                e[label] = {"status": "missing_market"}
                continue
            chosen, reason = select(row, bars)
            e[label] = {
                "status": reason,
                "control": chosen and chosen["side"],
                "candidate": chosen and chosen["side"]
                if chosen and chosen["trigger"]
                else None,
            }
    comparable = [r for r in samples if r["status"] == "compared"]
    full = [
        e
        for e in events
        if all(
            e[arm]["status"] not in {"missing_decision_quote", "missing_market"}
            for arm in ["archive", "direct"]
        )
    ]
    result = {
        "scheduled": len(events),
        "checkpoints_per_asset": 2 * len(events),
        "statuses": Counter(x["status"] for x in samples),
        "midpoint_abs_error_cents": {},
        "both_legs_all_decision_quotes": len(full),
        "control_confusion": Counter(
            f"{e['archive']['control']}|{e['direct']['control']}" for e in full
        ),
        "candidate_confusion": Counter(
            f"{e['archive']['candidate']}|{e['direct']['candidate']}" for e in full
        ),
    }
    for asset in ("btc", "eth"):
        subset = [r for r in comparable if r["asset"] == asset]
        ee = [abs(r["midpoint_error_cents"]) for r in subset]
        result["midpoint_abs_error_cents"][asset] = {
            "compared": len(subset),
            "both_sides_equal": sum(r["exact_both"] for r in subset),
            "median": median(ee) if ee else None,
            "max": max(ee, default=None),
            "max_receipt_age": max(
                (r["quote_receipt_age"] for r in subset), default=None
            ),
        }
    dump(OUT / "signal_book_comparisons.json.gz", {"events": events, "quotes": samples})
    dump(OUT / "signal_book_comparison.json", result)
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["acquire", "score", "both"])
    arg = parser.parse_args()
    if arg.action in ("acquire", "both"):
        acquire()
    if arg.action in ("score", "both"):
        score()
