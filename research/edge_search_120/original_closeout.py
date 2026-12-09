"""Record any additional original-rule decisions, placements or grades since the first extension."""

import argparse
import csv
import hashlib
import json
import time
from datetime import UTC, datetime

from research.edge_search_120.c_public import ROOT, Public, dump, load, timestamp
from research.edge_search_120.original_extension import MAIN, NEW

OUT = ROOT / "research/results/edge-search-120/original_closeout"
PREVIOUS = ROOT / "research/results/edge-search-120/original_extension"
ORIGINAL = ROOT / "research/results/edge-discovery-2026-12-07"


def capture(closing=False):
    started = time.time()
    filename = MAIN / "paper/mentions.json"
    raw = filename.read_bytes()
    received = time.time()
    state = json.loads(raw)
    scoped = [
        o
        for o in state["orders"]
        if o["rule"] == "mention_no"
        and o.get("family") != "sports broadcasts"
        and o["ticker"].split("-")[0] in state["non_sports_series"]
    ]
    placements = [
        {k: o[k] for k in ("ticker", "event", "placed", "price", "spread", "id")}
        for o in scoped
        if NEW < o["placed"] <= started
    ]
    open_targets = {}
    with (ORIGINAL / "mention-terms.csv").open() as f:
        for row in csv.DictReader(f):
            if row["settled_ts"] == "":
                open_targets.setdefault(row["event"], set()).add(row["ticker"])
    for e, rows in load(PREVIOUS / "new_mention_placements.json")["events"].items():
        open_targets.setdefault(e, set()).update(r["ticker"] for r in rows)
    pending_names = {t for names in open_targets.values() for t in names}
    statuses = {
        o["ticker"]: o["status"] for o in scoped if o["ticker"] in pending_names
    }
    receipt_name = "closing-receipt.json.gz" if closing else "receipt.json.gz"
    cache_name = (
        "edge-search-120-original-closeout-final"
        if closing
        else "edge-search-120-original-closeout"
    )
    api = Public(ROOT / "data/raw" / cache_name)
    grades = {}
    for event, names in sorted(open_targets.items()):
        ms = {
            m["ticker"]: m
            for m in api.pages("/markets", "markets", event_ticker=event, limit=1000)
        }
        grades[event] = {
            t: {
                k: ms[t].get(k)
                for k in (
                    "status",
                    "settlement_ts",
                    "settlement_value_dollars",
                    "close_time",
                )
            }
            if t in ms
            else None
            for t in sorted(names)
        }
    decisions = {}
    last = None
    for day in ("2026-12-07", "2026-12-08"):
        with (MAIN / "raw/live-games" / (day + ".jsonl")).open("rb") as f:
            for line in f:
                if b'"KXNBAGAME-' not in line:
                    continue
                r = json.loads(line)
                if not r.get("start") or r["ts"] > started:
                    continue
                d = timestamp(r["start"]) - 1800
                if NEW < d <= started and r["ts"] <= d:
                    k = r["event"] + "|" + str(d)
                    decisions[k] = {
                        "event": r["event"],
                        "decision": d,
                        "received": r["ts"],
                        "scheduled_tip": r["start"],
                    }
    for line in (MAIN / "raw/live-games-heartbeat/2026-12-08.jsonl").open():
        r = json.loads(line)
        if r["ts"] <= started and "open_events" in r:
            last = r["ts"]
    dump(
        OUT / receipt_name,
        {
            "started": started,
            "paper_received": received,
            "completed": time.time(),
            "paper_sha256": hashlib.sha256(raw).hexdigest(),
            "placements": placements,
            "last_successful_recorder_heartbeat": last,
            "new_decision_clocks": decisions,
            "ungraded_at_original_or_extension": {
                e: sorted(v) for e, v in open_targets.items()
            },
            "observed_paper_status": statuses,
            "markets": grades,
            "cutoff": api.cut,
            "request_manifest": api.refs,
        },
    )


def summarize(closing=False):
    r = load(OUT / ("closing-receipt.json.gz" if closing else "receipt.json.gz"))
    markets = [m for group in r["markets"].values() for m in group.values()]
    grades = sum(
        bool(
            m
            and m["settlement_ts"]
            and timestamp(m["settlement_ts"]) <= r["started"]
            and m["settlement_value_dollars"] is not None
        )
        for m in markets
    )
    result = {
        "observed_at_utc": datetime.fromtimestamp(r["started"], UTC).isoformat(),
        "additional_timed_nba_decisions": len(r["new_decision_clocks"]),
        "regular_mention_placements_since_0112": len(r["placements"]),
        "original_and_extension_pending_events_checked": len(r["markets"]),
        "target_terms": len(markets),
        "public_grade_observed_by_cutoff": grades,
        "listing_missing": sum(m is None for m in markets),
        "recorder_heartbeat_age_seconds": r["started"]
        - r["last_successful_recorder_heartbeat"]
        if r["last_successful_recorder_heartbeat"]
        else None,
    }
    dump(OUT / ("closing-summary.json" if closing else "summary.json"), result)
    print(result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--capture", action="store_true")
    cli.add_argument(
        "--closing-recheck",
        action="store_true",
        help="capture a separate final receipt using a fresh public cache",
    )
    args = cli.parse_args()
    if args.capture or args.closing_recheck:
        capture(closing=args.closing_recheck)
    summarize()
    if (OUT / "closing-receipt.json.gz").is_file():
        summarize(closing=True)
