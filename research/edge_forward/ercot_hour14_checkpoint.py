"""Pin and verify the excluded December 8, 14:20 Central ERCOT source and its direct books."""

import argparse
import hashlib
import json
import shutil
import sqlite3
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path

from research.edge_forward.ercot_recorder import verify
from research.edge_forward.ercot_sources import DEFAULT, event_for

DAY = date(2026, 12, 8)
EDITION = datetime(2026, 12, 8, 20, 20, tzinfo=UTC).timestamp()
OUT = Path.home() / "code/kalshi-bot/research/results/edge-forward/ercot/dec8-hour14"


def grade(directory):
    db = directory / "observations.sqlite"
    with sqlite3.connect(f"file:{db.resolve()}?mode=ro", uri=True) as con:
        row = json.loads(
            con.execute(
                "select data from events where ticker=?", (event_for(DAY),)
            ).fetchone()[0]
        )
        edition = row["editions"].get("14")
        if not row["diagnostic"] or not edition:
            raise ValueError("Excluded 14:20 edition still pending")
        selection = row.get("selection") or {}
        if selection and selection.get("hour") != 14:
            raise ValueError("Selection belongs to a different edition")
        decision = selection.get("decision") or {}
        arrival = selection.get("arrival") or {}
        if selection and not arrival:
            raise ValueError("Waiting for the fixed arrival read")
        previous = {k: v for k, v in row["editions"].items() if int(k) < 14}
        ids = []
        for req in [
            *(edition.get("listing_requests") or []),
            edition.get("receipt"),
            decision.get("request"),
            arrival.get("request"),
            arrival.get("market_status_receipt"),
        ]:
            if req is not None and req not in ids:
                ids.append(req)
        receipts = []
        for key in ids:
            stmt = "select stage,path,sent,received,status,server_date,age,body_hash from requests where id=?"
            stage, path, sent, received, code, origin, age, sha = con.execute(
                stmt, (key,)
            ).fetchone()
            receipts.append(
                {
                    "id": key,
                    "kind": stage,
                    "path": path,
                    "sent_utc": datetime.fromtimestamp(sent, UTC).isoformat(),
                    "received_utc": datetime.fromtimestamp(received, UTC).isoformat(),
                    "status": code,
                    "server_date": origin,
                    "age": age,
                    "content_sha256": sha,
                }
            )
        return {
            "operating_day": DAY.isoformat(),
            "scheduled_utc": datetime.fromtimestamp(EDITION, UTC).isoformat(),
            "eligible_for_pilot": False,
            "prior_missing_editions": sum(
                v.get("state", "").startswith("missing") for v in previous.values()
            ),
            "identifiable_first_crossing": selection.get("first_crossing_identified"),
            "edition": edition,
            "source_delay_seconds": round(edition["received"] - EDITION, 3)
            if edition.get("received")
            else None,
            "market": selection.get("market"),
            "decision": decision,
            "arrival": arrival,
            "arrival_after_decision_seconds": round(
                arrival["received"] - decision["received"], 3
            )
            if arrival.get("received") and decision.get("received")
            else None,
            "receipts": receipts,
        }


def freeze(source, dest):
    if dest.exists():
        return
    # One fixed snapshot of this small dedicated research database. Only anonymous public receipts are referenced.
    grade(source)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as td:
        stage = Path(td) / "snapshot"
        stage.mkdir()
        with (
            sqlite3.connect(
                f"file:{(source / 'observations.sqlite').resolve()}?mode=ro", uri=True
            ) as src,
            sqlite3.connect(stage / "observations.sqlite") as pinned,
        ):
            src.backup(pinned)
            pinned.execute("pragma journal_mode=DELETE")
            hashes = [
                r[0] for r in pinned.execute("select distinct body_hash from requests")
            ]
        for sha in hashes:
            f = Path("responses") / sha[:2] / (sha + ".json.gz")
            (stage / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / f, stage / f)
        verify(stage)
        (stage / "event.json").write_text(
            json.dumps(grade(stage), indent=2, sort_keys=True) + "\n"
        )
        sums = []
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                sums.append(
                    f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(stage)}"
                )
        (stage / "SHA256SUMS").write_text("\n".join(sums) + "\n")
        stage.rename(dest)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("capture", "replay"))
    p.add_argument("--source", type=Path, default=DEFAULT)
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args()
    if a.command == "capture":
        freeze(a.source, a.out)
    verify(a.out)
    result = grade(a.out)
    if result != json.loads((a.out / "event.json").read_bytes()):
        raise ValueError("Checkpoint replay disagrees")
    print(json.dumps(result, sort_keys=True))
