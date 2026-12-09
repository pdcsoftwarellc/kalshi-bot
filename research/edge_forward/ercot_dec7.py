"""Reproduce Dec 7 historical source-final pairing and original recorded book checkpoints."""

import argparse
import base64
import hashlib
import sqlite3
import gzip
import json
from datetime import date
from pathlib import Path

if __package__:
    from .ercot_sources import (
        DEFAULT,
        D,
        Public,
        Store,
        event_for,
        first_csv,
        matched_hours,
        parse_display,
        settlement,
        utc,
    )
else:
    from ercot_sources import (
        DEFAULT,
        D,
        Public,
        Store,
        event_for,
        first_csv,
        matched_hours,
        parse_display,
        settlement,
        utc,
    )


def read(p):
    return json.loads(
        gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
    )


def main():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("command", choices=["capture", "replay"])
    p.add_argument(
        "--prior", type=Path, default=Path("research/results/edge-search-120/c_ercot")
    )
    p.add_argument(
        "--out", type=Path, default=Path("research/results/edge-forward/ercot")
    )
    p.add_argument("--data-dir", type=Path, default=DEFAULT)
    opts = p.parse_args()
    out = opts.out
    out.mkdir(exist_ok=True, parents=True)
    day = date(2026, 12, 7)
    ticker = event_for(day) + "-T54000"
    paths = [out / "dec7-first-official.json", out / "dec7-settlement.json"]
    if opts.command == "capture":
        api = Public(Store(opts.data_dir))
        for dest, fn in zip(
            paths, [lambda: first_csv(api, day), lambda: settlement(api, ticker)]
        ):
            if not dest.exists():
                item = fn()
                if not item:
                    raise ValueError("pending")
                dest.write_text(json.dumps(item, sort_keys=True, indent=2) + "\n")
    final, exchange = map(read, paths)

    def source(rec):
        stamp, vals = parse_display(rec["body"].encode(), day)
        return {
            "source_clock": stamp.isoformat(),
            "received_utc": utc(rec["received"]),
            "preliminary_peak_mw": str(max(map(D, vals.values()))),
            **matched_hours(vals, final),
        }

    pack = out / "dec7-inputs.json.gz"
    if not pack.exists():
        prior = opts.prior
        earlier = read(prior / "receipts.json.gz")["records"]
        late = read(prior / "same_evening_receipts.json.gz")
        con = sqlite3.connect(
            f"file:{(opts.data_dir / 'observations.sqlite').resolve()}?mode=ro",
            uri=True,
        )
        ids = [
            final["catalog"]["id"],
            *[x["receipt"]["id"] for x in final["checked"]],
            exchange["cutoff_request"],
            exchange["receipt"]["id"],
        ]
        raw = []
        for i in ids:
            at, end, url, params, code, h, server, age, modified = con.execute(
                "SELECT sent,received,path,params,status,body_hash,server_date,age,last_modified FROM requests JOIN http_headers ON request_id=id WHERE id=?",
                (i,),
            ).fetchone()
            data = gzip.decompress(
                (opts.data_dir / "responses" / h[:2] / (h + ".json.gz")).read_bytes()
            )
            raw.append(
                {
                    "url": url,
                    "params": json.loads(params),
                    "bytes": base64.b64encode(data).decode(),
                    "ref": {
                        "id": i,
                        "sent": at,
                        "received": end,
                        "status": code,
                        "body_hash": h,
                        "server_date": server,
                        "age": age,
                        "last_modified": modified,
                    },
                }
            )
        x = {
            "public": raw,
            "prior_sources": [
                earlier["decision"]["source"],
                late["attempts"][late["matched_attempt"]],
            ],
            "prior_books": [
                earlier["decision"]["chosen_book"],
                earlier["arrival"]["chosen_book"],
                late["book"],
            ],
            "prior_selection": read(prior / "selection.json"),
        }
        pack.write_bytes(gzip.compress(json.dumps(x, sort_keys=True).encode(), mtime=0))
    x = read(pack)

    class Local:
        def __init__(self):
            self.rows = iter(x["public"])

        def get(self, stage, url, params=()):
            r = next(self.rows)
            b = base64.b64decode(r["bytes"])
            assert (
                r["url"] == url
                and dict(r["params"]) == dict(params)
                and hashlib.sha256(b).hexdigest() == r["ref"]["body_hash"]
            )
            return b, r["ref"]

        def json(self, stage, path, params=()):
            b, ref = self.get(
                stage, "https://external-api.kalshi.com/trade-api/v2" + path, params
            )
            return json.loads(b), ref

    archive = Local()
    assert (
        first_csv(archive, day) == final
        and settlement(archive, ticker) == exchange
        and x["prior_selection"]["chosen"] == ticker
    )
    early, later = map(source, x["prior_sources"])
    books = []
    for rec in x["prior_books"]:
        b = rec["body"]["orderbook_fp"]
        asks = [(D(1) - D(p), D(q)) for p, q in b["no_dollars"] or [] if D(q) > 0]
        bids = [(D(p), D(q)) for p, q in b["yes_dollars"] or [] if D(q) > 0]
        books.append(
            {
                "received_utc": utc(rec["received"]),
                "best_yes_bid_cents": str(100 * max(bids)[0]) if bids else None,
                "best_yes_ask_cents": str(100 * min(asks)[0]) if asks else None,
                "displayed_yes_ask_size": str(min(asks)[1]) if asks else "0",
            }
        )
    assert all(r["best_yes_ask_cents"] is None for r in books)
    pair = {
        "operating_day": str(day),
        "ticker": ticker,
        "older_preliminary": early,
        "later_preliminary": later,
        "book_checks": books,
        "first_official_published": final["published"],
        "first_official_document": final["document"],
        "official_peak_mw": final["peak_mw"],
        "official_peak_hours": final["peak_hours"],
        "exchange": exchange,
        "official_minus_early_peak_mw": str(
            D(final["peak_mw"]) - D(early["preliminary_peak_mw"])
        ),
        "official_minus_later_peak_mw": str(
            D(final["peak_mw"]) - D(later["preliminary_peak_mw"])
        ),
        "candidate_fills": 0,
        "candidate_fee_cents": 0,
        "candidate_pnl_cents": 0,
        "cash_control_pnl_cents": 0,
        "paired_improvement_cents": 0,
        "part_of_new_30_day_cohort": False,
    }
    (out / "dec7-pair.json").write_text(
        json.dumps(pair, sort_keys=True, indent=2) + "\n"
    )
    print(
        {
            k: v
            for k, v in pair.items()
            if k not in ("older_preliminary", "later_preliminary", "exchange")
        }
    )
    print(
        [
            (
                v["paired_hours"],
                v["changed_hours"],
                v["largest_downward_revision_mw"],
                v["largest_upr_revision_mw"],
            )
            for v in (early, later)
        ]
    )


if __name__ == "__main__":
    main()
