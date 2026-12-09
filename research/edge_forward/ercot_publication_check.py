"""Verify each response received during the December 8 14:20 Central publication window."""

import argparse
import gzip
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from research.edge_forward.ercot_hour14_checkpoint import DAY, EDITION, OUT
from research.edge_forward.ercot_sources import parse_display


def check(checkpoint, diagnostics):
    with sqlite3.connect(
        f"file:{checkpoint / 'observations.sqlite'}?mode=ro", uri=True
    ) as con:
        requests = con.execute(
            "select id,sent,received,status,server_date,last_modified,body_hash from requests join http_headers on id=request_id where stage='hourly-display' and sent>=? and received<=? order by sent",
            (EDITION, EDITION + 300),
        ).fetchall()
        ev = json.loads(
            con.execute(
                "select data from events where ticker='KXTXERCOTPEAKD-26DEC09'"
            ).fetchone()[0]
        )
    groups = Counter()
    rows = []
    for key, sent, received, code, origin, modified, sha in requests:
        raw = gzip.decompress(
            (checkpoint / "responses" / sha[:2] / (sha + ".json.gz")).read_bytes()
        )
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError("Raw response hash mismatches archive")
        issued, hours = parse_display(raw, DAY) if code == 200 else (None, {})
        stamp = issued.isoformat() if issued else None
        groups[stamp] += 1
        rows.append(
            {
                "request": key,
                "sent_utc": datetime.fromtimestamp(sent, UTC).isoformat(),
                "received_utc": datetime.fromtimestamp(received, UTC).isoformat(),
                "http": code,
                "server_date": origin,
                "last_modified": modified,
                "source_label": stamp,
                "completed_hours": len(hours),
                "sha256": sha,
            }
        )
    auxiliary = []
    for name in ("ercot-source-revalidation", "ercot-dated-page", "edition-query"):
        raw = json.loads(
            gzip.decompress((diagnostics / (name + ".json.gz")).read_bytes())
        )
        body = raw["body"].encode()
        if hashlib.sha256(body).hexdigest() != raw["sha256"]:
            raise ValueError("Auxiliary receipt mismatch")
        issued, hours = parse_display(body, DAY)
        if issued.isoformat() != raw["edition"] or len(hours) != raw["hour_count"]:
            raise ValueError("Diagnostic source parse differs")
        auxiliary.append(
            {
                "name": name,
                "issued": raw["edition"],
                "received_utc": raw["receive_utc"],
                "hours": len(hours),
                "sha256": raw["sha256"],
            }
        )
    later = []
    matched = None
    late = diagnostics / "late-publication.json.gz"
    if late.exists():
        for r in json.loads(gzip.decompress(late.read_bytes()))["attempts"]:
            if "error" in r:
                later.append({"sent": r["sent"], "error": r["error"]})
                continue
            body = r["body"].encode()
            issued, hours = parse_display(body, DAY)
            if (
                hashlib.sha256(body).hexdigest() != r["sha256"]
                or issued.isoformat() != r["issued"]
                or len(hours) != r["hours"]
            ):
                raise ValueError("Late edition evidence mismatch")
            later.append(
                {
                    "received_utc": datetime.fromtimestamp(
                        r["received"], UTC
                    ).isoformat(),
                    "source_label": r["issued"],
                    "offset_seconds": round(r["received"] - EDITION, 3),
                    "hours": len(hours),
                    "sha256": r["sha256"],
                }
            )
            if issued.timestamp() == EDITION and len(hours) == 14 and matched is None:
                matched = later[-1]
    listing = ev.get("listing") or {}
    return {
        "registered_window_utc": datetime.fromtimestamp(EDITION, UTC).isoformat(),
        "capture_state": ev["editions"]["14"]["state"],
        "listing_received_utc": datetime.fromtimestamp(
            listing["received"], UTC
        ).isoformat()
        if listing
        else None,
        "listed_markets": len(listing.get("markets", [])),
        "within_window_receipts": rows,
        "within_window_editions": dict(groups),
        "auxiliary": auxiliary,
        "late_check_complete": late.exists(),
        "after_window": later,
        "first_late_match": matched,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkpoint", type=Path, default=OUT)
    p.add_argument(
        "--diagnostics", type=Path, default=OUT.parent / "dec8-source-diagnostics"
    )
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    r = check(args.checkpoint, args.diagnostics)
    content = json.dumps(r, sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.write_text(content)
    print(
        "Scheduled labels",
        r["within_window_editions"],
        "first late valid edition",
        r["first_late_match"],
    )
