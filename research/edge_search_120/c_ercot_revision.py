"""Check the same-day 20:20 CT ERCOT edition against the fixed live observation."""

import argparse
import hashlib
import time
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from research.edge_search_120.c_ercot_inventory import DISPLAY
from research.edge_search_120.c_ercot_live import OUT, get, read_display
from research.edge_search_120.c_public import BASE, dump, load, timestamp

ISSUED = "2026-12-07T20:20:00-06:00"
CHECKS = [
    "2026-12-08T02:" + s + "+00:00"
    for s in ("20:05", "20:35", "22:05", "26:05", "32:05")
]
CAPTURE = OUT / "same_evening_receipts.json.gz"


def capture():
    if CAPTURE.exists():
        raise ValueError("Dated observation exists. Replay with score.")
    selected = load(OUT / "selection.json")["chosen"]
    saved = {"fixed_ticker": selected, "attempts": [], "planned_edition": ISSUED}
    with httpx.Client(base_url=BASE, follow_redirects=True, timeout=12) as client:
        for plan in CHECKS:
            goal = timestamp(plan)
            if time.time() > goal + 25:
                continue
            while time.time() < goal:
                time.sleep(min(5, max(0, goal - time.time())))
            sent = time.time()
            a = {"planned": plan, "sent": sent}
            saved["attempts"].append(a)
            try:
                response = client.get(DISPLAY, headers={"Cache-Control": "no-cache"})
                a.update(
                    received=time.time(),
                    http=response.status_code,
                    server_date=response.headers.get("date"),
                    last_modified=response.headers.get("last-modified"),
                    url=str(response.url),
                    sha256=hashlib.sha256(response.content).hexdigest(),
                    body=response.text,
                )
                response.raise_for_status()
                stamp, vals = read_display(response.content)
                a.update(source_clock=stamp.isoformat(), row_count=len(vals))
                if stamp.timestamp() == timestamp(ISSUED):
                    saved["matched_attempt"] = len(saved["attempts"]) - 1
            except (httpx.HTTPError, ValueError, AttributeError) as err:
                a["error"] = type(err).__name__
            dump(CAPTURE, saved)
            if "matched_attempt" in saved:
                break
        try:
            saved["book"] = get(
                client, "/markets/" + selected + "/orderbook", {"depth": 10}
            )
        except (httpx.HTTPError, ValueError) as err:
            saved["book"] = {"error": type(err).__name__, "received": time.time()}
    dump(CAPTURE, saved)


def score():
    cap = load(CAPTURE)
    old = load(OUT / "receipts.json.gz")["records"]["decision"]["source"]
    old_stamp, old_values = read_display(old["body"].encode())
    assert old_stamp.isoformat() == "2026-12-07T19:20:00-06:00"
    out = {
        "requested": ISSUED,
        "fixed_ticker": cap["fixed_ticker"],
        "attempts": len(cap["attempts"]),
        "source_stamps": [a.get("source_clock") for a in cap["attempts"]],
        "original_source_receipt": old["received"],
        "same_operating_day": True,
        "first_complete_next_morning": None,
    }
    if "matched_attempt" in cap:
        new = cap["attempts"][cap["matched_attempt"]]
        stamp, new_values = read_display(new["body"].encode())
        assert stamp.isoformat() == ISSUED
        old_rows = dict(old_values)
        revised = dict(new_values)
        assert len(old_rows) == len(old_values) and len(revised) == len(new_values)
        rows = []
        for h in sorted(old_rows.keys() | revised.keys()):
            before = old_rows.get(h)
            after = revised.get(h)
            delta = after - before if before is not None and after is not None else None
            rows.append(
                {
                    "hour_ending": h,
                    "old_mw": str(before) if before is not None else None,
                    "new_mw": str(after) if after is not None else None,
                    "revision_mw": str(delta) if delta is not None else None,
                }
            )
        diffs = [
            Decimal(r["revision_mw"]) for r in rows if r["revision_mw"] is not None
        ]
        old_peak = max(old_rows.values())
        new_peak = max(revised.values())
        out.update(
            new_source_receipt=datetime.fromtimestamp(new["received"], UTC).isoformat(),
            new_server_last_modified=new.get("last_modified"),
            common_hours=len(diffs),
            changed_common_hours=sum(d != 0 for d in diffs),
            largest_absolute_revision_mw=str(max(map(abs, diffs), default=0)),
            largest_downward_revision_mw=str(min([Decimal(0), *diffs])),
            added=[r for r in rows if r["old_mw"] is None],
            removed=[r["hour_ending"] for r in rows if r["new_mw"] is None],
            old_peak_mw=str(old_peak),
            new_peak_mw=str(new_peak),
            new_peak_hour_endings=[h for h, y in revised.items() if y == new_peak],
            peak_change_mw=str(new_peak - old_peak),
            fixed_threshold_cushion_mw=str(new_peak - 54000),
            hours=rows,
        )
    book = cap["book"]
    out["book_received"] = datetime.fromtimestamp(book["received"], UTC).isoformat()
    out["book_http"] = book.get("http")
    if book.get("http") == 200:
        raw = book["body"]["orderbook_fp"]

        def top(key):
            points = [
                (Decimal(p), Decimal(q))
                for p, q in raw.get(key) or []
                if Decimal(q) > 0
            ]
            if not points:
                return None, None
            px = max(p for p, q in points)
            return px, sum(q for p, q in points if p == px)

        y, yq = top("yes_dollars")
        n, nq = top("no_dollars")
        out.update(
            best_yes_bid_cents=str(y * 100) if y is not None else None,
            best_yes_bid_size=str(yq) if yq is not None else None,
            best_yes_ask_cents=str((1 - n) * 100) if n is not None else None,
            best_yes_ask_size=str(nq) if nq is not None else None,
        )
    dump(OUT / "same_evening_comparison.json", out)
    print({k: v for k, v in out.items() if k != "hours"})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["capture", "score", "both"])
    args = p.parse_args()
    if args.stage in ("capture", "both"):
        capture()
    if args.stage in ("score", "both"):
        score()
