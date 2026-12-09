"""Price and size comparison using only the exchange listing immediately preceding a fixed direct book."""

import argparse
import gzip
import json
import sqlite3
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path

if __package__:
    from .book_candle_check import (
        DEFAULT,
        MAIN,
        archive,
        digest,
        encode,
        get_raw,
        replay,
    )
else:
    from book_candle_check import (
        DEFAULT,
        MAIN,
        archive,
        digest,
        encode,
        get_raw,
        replay,
    )


def prepare(out):
    specs = [
        ("NBA startup 6", "edge-forward-nba-v1", 5),
        ("Dec 8 ERCOT startup 10", "edge-forward-ercot-v1", 8),
    ]
    refs = []
    for direct, folder, key in specs:
        root = MAIN / "data/raw" / folder
        with sqlite3.connect(
            f"file:{root / 'observations.sqlite'}?mode=ro", uri=True
        ) as conn:
            row = conn.execute(
                "select path,status,body_hash,sent,received,server_date,age from requests where id=?",
                (key,),
            ).fetchone()
        path, code, sha, sent, received, origin, age = row
        if code != 200 or not path.endswith("/markets"):
            raise ValueError("Invalid source listing")
        body = get_raw(root / "responses", sha)
        archive(out / "inputs" / (sha + ".gz"), gzip.compress(body, mtime=0))
        refs.append(
            {
                "direct_receipt": direct,
                "folder": folder,
                "request": key,
                "path": path,
                "sha256": sha,
                "sent": sent,
                "received": received,
                "server_date": origin,
                "age": age,
            }
        )
    archive(
        out / "listings-manifest.json",
        encode(
            {
                "protocol_sha256": digest((out / "listings-protocol.md").read_bytes()),
                "listings": refs,
            }
        ),
    )


def compare(out):
    manifest = json.loads((out / "listings-manifest.json").read_bytes())
    if (
        digest((out / "listings-protocol.md").read_bytes())
        != manifest["protocol_sha256"]
    ):
        raise ValueError("Listing specification changed")
    direct = replay(out)
    result = []
    for ref in manifest["listings"]:
        page = json.loads(get_raw(out / "inputs", ref["sha256"]))
        if page.get("cursor"):
            raise ValueError("Unconsumed listing cursor")
        ms = {m["ticker"]: m for m in page["markets"]}
        if len(ms) != len(page["markets"]):
            raise ValueError("Repeated ticker")
        rows = []
        for row in direct:
            if row["receipt"] != ref["direct_receipt"]:
                continue
            lag = (
                datetime.fromisoformat(row["received_utc"]).timestamp()
                - ref["received"]
            )
            if lag <= 0:
                raise ValueError("Listing receipt was not earlier")
            m = ms[row["ticker"]]
            paired = {
                "ticker": row["ticker"],
                "receipt_lag_seconds": round(lag, 6),
                "metadata_updated_time": m.get("updated_time"),
            }
            for side in ("bid", "ask"):
                keys = [
                    ("price", "yes_" + side + "_dollars", side + "_cents", 100),
                    ("size", "yes_" + side + "_size_fp", side + "_size", 1),
                ]
                for field, source, book_key, scale in keys:
                    value = m.get(source)
                    value = Decimal(value) * scale if value is not None else None
                    name = side + "_" + field
                    paired[name + "_listed"] = str(value) if value is not None else None
                    direct_value = row[book_key]
                    paired[name + "_direct"] = (
                        str(direct_value) if direct_value is not None else None
                    )
                    paired[name + "_exact"] = (
                        (value == direct_value)
                        if (value is not None and direct_value is not None)
                        else None
                    )
            ask = paired["ask_price_listed"]
            size = paired["ask_size_listed"]
            paired["listing_one_lot"] = (
                (0 < Decimal(ask) < 100 and Decimal(size) >= 1)
                if ask is not None and size is not None
                else None
            )
            paired["direct_one_lot"] = row["direct_one_lot"]
            rows.append(paired)
        counts = Counter()
        for r in rows:
            for side in ("bid", "ask"):
                for field in ("price", "size"):
                    k = side + "_" + field
                    counts[k + "_reported"] += r[k + "_listed"] is not None
                    counts[k + "_comparable"] += r[k + "_exact"] is not None
                    counts[k + "_exact"] += r[k + "_exact"] is True
            counts["listed_one_lots"] += r["listing_one_lot"] is True
            counts["direct_one_lots"] += r["direct_one_lot"] is True
            counts["one_lot_disagreements"] += (
                r["listing_one_lot"] is not None
                and r["direct_one_lot"] is not None
                and r["listing_one_lot"] != r["direct_one_lot"]
            )
        result.append(
            {
                "direct_receipt": ref["direct_receipt"],
                "counts": dict(counts),
                "rows": rows,
            }
        )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("prepare", "replay"))
    p.add_argument("--out", type=Path, default=DEFAULT)
    args = p.parse_args()
    if args.mode == "prepare":
        prepare(args.out)
    compared = compare(args.out)
    archive(args.out / "listings-ledger.json", encode(compared))
    for g in compared:
        print(g["direct_receipt"], len(g["rows"]), g["counts"])
