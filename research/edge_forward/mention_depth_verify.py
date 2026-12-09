"""Exercise the actual capture worker against excluded, already-placed tickers in an isolated queue."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from research.edge_forward.mention_depth_capture import RAW, SOURCE, database, pick
from research.edge_forward.mentions_forward_public import read, stamp, write

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/edge-forward/mention-depth"


def probe(postable=False):
    owned = read(SOURCE)
    excluded = set(read(OUT / "freeze.json")["excluded_events"])
    latest = sorted(
        (
            r
            for r in owned["orders"]
            if r["rule"] == "mention_no"
            and r["event"] in excluded
            and r["ticker"].partition("-")[0] in owned["non_sports_series"]
            and 20 <= r.get("yes_mid", 0) <= 80
        ),
        key=lambda r: -r["placed"],
    )
    ticks = {r["ticker"]: r["event"] for r in latest[: 60 if postable else 12]}
    pre = RAW / "verification" / str(int(time.time() * 1e6))
    pre.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        source = tmp / "mentions.json"
        fixture = {
            "orders": [],
            "queue": {t: {"event": e, "look_at": 0} for t, e in ticks.items()},
            "non_sports_series": owned["non_sports_series"],
        }
        write(source, fixture)
        write(
            tmp / "freeze.json",
            {"boundary": stamp(time.time() - 2), "excluded_events": []},
        )
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "research.edge_forward.mention_depth_capture",
                "--source",
                str(source),
                "--raw",
                str(pre),
                "--out",
                str(tmp),
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            end = time.monotonic() + 15
            con = database(pre)
            book_rows = []
            while time.monotonic() < end:
                book_rows = con.execute(
                    "select * from observation order by request,ticker"
                ).fetchall()
                if book_rows:
                    break
                if process.poll() is not None:
                    raise RuntimeError(process.stderr.read().decode())
                time.sleep(0.025)
            assert len({b["request"] for b in book_rows}) == 1

            def valid(r):
                if r["quality"] != "usable":
                    return False
                if not postable:
                    return True
                y, n = [round(100 * (float(r[k]) / 100)) for k in ("y_bid", "n_bid")]
                return (
                    100 - y - n >= 3
                    and 100 - float(r["y_bid"]) - float(r["n_bid"]) >= 3
                    and 20 <= (y + 100 - n) / 2 <= 80
                )

            eligible = [b for b in book_rows if valid(b)]
            artifact = OUT / (
                "capture-verification-postable.json"
                if postable
                else "capture-verification.json"
            )
            if not eligible:
                result = {
                    "probe_type": "one bounded batch on previous excluded tickers",
                    "tickers_requested": len(ticks),
                    "forward_events_added": 0,
                    "eligible_books_found": 0,
                    "source_path": str(pre),
                }
                write(artifact, result)
                return result
            r = eligible[0]
            # Write the simulated placement after delivery, exactly as the real recorder timestamps entry.
            placed = time.time()
            t = r["ticker"]
            no = round(float(r["n_bid"]) / 100 * 100) + 1
            yes = round(float(r["y_bid"]) / 100 * 100) + 1
            for i, (side, price) in enumerate([("no", no), ("yes", yes)], 1):
                fixture["orders"].append(
                    {
                        "id": i,
                        "event": ticks[t],
                        "ticker": t,
                        "rule": "mention_no" if side == "no" else "mention_mirror",
                        "family": "earnings calls",
                        "placed": placed,
                        "price": price,
                        "spread": 102 - no - yes,
                        "yes_mid": (yes - 1 + 101 - no) / 2,
                    }
                )
            fixture["queue"] = {}
            write(source, fixture)
            matched = pick(con, t, placed, placed, yes, no)
            assert (
                "postable" in matched
                and 0 < matched["lag_seconds"] < 10
                and matched["first_queue_seen"] < matched["sent"] < placed
            )
            result = {
                "probe_type": "isolated queue and simulation clock, real anonymous book on excluded prior ticker",
                "capture_worker_pid": process.pid,
                "event": ticks[t],
                "ticker": t,
                "tickers_requested": len(ticks),
                "queued_at": stamp(matched["first_queue_seen"]),
                "sent_at": stamp(matched["sent"]),
                "book_received_at": stamp(matched["received"]),
                "synthetic_placement_at": stamp(placed),
                "lag_seconds": matched["lag_seconds"],
                "yes_bid_cents": matched["y_bid"],
                "no_bid_cents": matched["n_bid"],
                "yes_bid_lots": matched["y_size"],
                "no_bid_lots": matched["n_size"],
                "raw_response_sha256": matched["digest"],
                "request_id": matched["receipt"],
                "source_path": str(pre),
                "forward_events_added": 0,
                "eligible_books_found": len(eligible),
                "book_gets": 1,
                "synthetic_recorded_no_bid_cents": no,
                "synthetic_recorded_yes_bid_cents": yes,
                "synthetic_recorded_yes_mid_cents": (yes - 1 + 101 - no) / 2,
                "raw_spread_cents": matched["raw_spread"],
                "common_postable": matched["postable"],
                "depth_filter_pass": matched["depth_pass"],
            }
            write(artifact, result)
            return result
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--postable", action="store_true")
    print(json.dumps(probe(p.parse_args().postable), sort_keys=True))
