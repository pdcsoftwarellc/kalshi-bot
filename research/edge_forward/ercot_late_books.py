"""Inspect two direct books after the late, excluded Dec 8 ERCOT edition; replay from pinned receipts."""

import argparse
import gzip
import hashlib
import json
import sqlite3
import time
from datetime import date
from pathlib import Path

from research.edge_forward.ercot_sources import (
    DISPLAY,
    Public,
    Store,
    choose,
    fees,
    market_book,
    normalized_listing,
    parse_display,
)

DAY = date(2026, 12, 8)
OUT = (
    Path.home()
    / "code/kalshi-bot/research/results/edge-forward/ercot/dec8-source-diagnostics/late-books"
)


def capture(root):
    result_file = root / "pair.json"
    if result_file.exists():
        return
    st = Store(root)
    if (root / "selection.json").exists():
        raise ValueError("Late selection already fixed; cannot replace it")
    api = Public(st)
    fee_info = fees(api)
    listing = normalized_listing(api, DAY)
    raw, ref = api.get("excluded late source", DISPLAY)
    stamp, vals = parse_display(raw, DAY)
    if stamp.hour != 14 or stamp.minute != 20 or len(vals) != 14:
        raise ValueError("Outside requested 14:20 edition")
    m = choose(listing["markets"], vals, ref["received"])
    selection = {
        "source": ref,
        "source_clock": stamp.isoformat(),
        "hours": vals,
        "listing": listing,
        "market": m,
        "fee_info": fee_info,
        "eligible_for_pilot": False,
    }
    (root / "selection.json").write_text(
        json.dumps(selection, indent=2, sort_keys=True) + "\n"
    )
    pair = {}
    if m:
        first = market_book(api, m, fee_info, ref["received"] + 10)
        pair["first"] = first
        (root / "first-book.json").write_text(
            json.dumps(first, sort_keys=True, indent=2) + "\n"
        )
        target = first["received"] + 60
        while (remaining := target - time.time()) > 0:
            time.sleep(min(remaining, 10))
        pair["second"] = market_book(api, m, fee_info, target + 10)
    result_file.write_text(json.dumps(pair, indent=2, sort_keys=True) + "\n")


def replay(root):
    sel = json.loads((root / "selection.json").read_bytes())
    pair = json.loads((root / "pair.json").read_bytes())
    with sqlite3.connect(
        f"file:{root / 'observations.sqlite'}?mode=ro", uri=True
    ) as con:

        def body(i):
            h = con.execute(
                "select body_hash from requests where id=?", (i,)
            ).fetchone()[0]
            raw = gzip.decompress(
                (root / "responses" / h[:2] / (h + ".json.gz")).read_bytes()
            )
            if hashlib.sha256(raw).hexdigest() != h:
                raise ValueError("Raw receipt mismatch")
            return raw

        stamp, vals = parse_display(body(sel["source"]["id"]), DAY)
        if vals != sel["hours"] or stamp.isoformat() != sel["source_clock"]:
            raise ValueError("Source mismatch")
        board = []
        for i in sel["listing"]["requests"]:
            board.extend(json.loads(body(i))["markets"])
        market = choose(board, vals, sel["source"]["received"])
        if (market or {}).get("ticker") != (sel["market"] or {}).get("ticker"):
            raise ValueError("Decision mismatch")

        class Archived:
            def __init__(self, key):
                self.key = key

            def json(self, stage, path, params, deadline):
                at, end, url, origin, age = con.execute(
                    "select sent,received,path,server_date,age from requests where id=?",
                    (self.key,),
                ).fetchone()
                if not url.endswith(path) or end > deadline:
                    raise ValueError("Invalid historical book request")
                return json.loads(body(self.key)), {
                    "id": self.key,
                    "sent": at,
                    "received": end,
                    "server_date": origin,
                    "age": age,
                }

        for name, limit in [
            ("first", sel["source"]["received"] + 10),
            ("second", pair.get("first", {}).get("received", 0) + 70),
        ]:
            if name not in pair:
                continue
            q = pair[name]
            checked = market_book(
                Archived(q["request"]), sel["market"], sel["fee_info"], limit
            )
            if checked != q:
                raise ValueError("Direct book disagrees")
        if pair and pair["second"]["sent"] < pair["first"]["received"] + 60:
            raise ValueError("Early second book")
    return {
        "eligible_for_pilot": False,
        "edition": sel["source_clock"],
        "source_age_seconds": round(sel["source"]["received"] - stamp.timestamp(), 3),
        "ticker": (sel["market"] or {}).get("ticker"),
        "first": pair.get("first"),
        "second": pair.get("second"),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("capture", "replay"))
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args()
    if a.mode == "capture":
        capture(a.out)
    print(json.dumps(replay(a.out), sort_keys=True))
