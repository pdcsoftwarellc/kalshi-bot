"""Audit short cumulative-through counters in the full eligible paper mention ledger."""

import argparse
from collections import Counter
from decimal import Decimal

from research.edge_discovery.inventory import SNAP
from research.edge_search_120.b_common import sha
from research.edge_search_120.c1_backfill import trades
from research.edge_search_120.c_public import ASOF, ROOT, Public, dump, load, timestamp
from research.edge_search_120.mention_spread_exit import ORIG, OUT, csv_rows, csv_write


def acquire():
    path = SNAP / "paper/mentions.json"
    owned = load(path)
    scoped = {r["ticker"] for r in csv_rows(ORIG / "mention-terms.csv")}
    rows = [
        o
        for o in owned["orders"]
        if o["rule"] in ("mention_no", "mention_mirror")
        and o["placed"] <= ASOF
        and o["family"] != "sports broadcasts"
        and o["ticker"].partition("-")[0] in owned["non_sports_series"]
    ]
    flagged = [
        r
        for r in rows
        if r["status"] in ("filled", "settled") and Decimal(str(r["size_through"])) < 1
    ]
    assert all(o["filled_at"] for o in flagged)
    req = load(ORIG / "requests.json")
    pub = load(ORIG / "public-inputs.json.gz")["mentions"]
    remote = {}
    need = {o["ticker"] for o in flagged if o["ticker"] not in scoped}
    for key, source in req.items():
        if source["path"] != "/markets":
            continue
        file = ROOT / "data/raw/edge-public-2026-12-07" / (key + ".json")
        if not file.exists():
            continue
        assert sha(file) == source["sha256"]
        for m in load(file).get("markets", []):
            if m["ticker"] in need:
                remote[m["ticker"]] = {"m": m, "request_hash": key}
    assert need <= remote.keys(), (
        "Require verified listings before fetching outcome windows"
    )
    api = Public(ROOT / "data/raw/edge-search-mention-quantity")
    result = []
    try:
        for r in flagged:
            t = r["ticker"]
            e = r["event"]
            sam = t in scoped
            m = pub[e][t]["market"] if sam else remote[t]["m"]
            stop = min(ASOF, timestamp(m["close_time"]))
            tape = pub[e][t]["trades"] if sam else trades(api, t, r["placed"], stop)
            tape = [p for p in tape if r["placed"] < p["ts"] <= stop]
            source = "original pinned tape" if sam else "targeted trade requests"
            result.append(
                {
                    "order": {
                        k: r.get(k)
                        for k in (
                            "id",
                            "ticker",
                            "event",
                            "rule",
                            "side",
                            "price",
                            "placed",
                            "polled",
                            "filled_at",
                            "size_through",
                            "status",
                            "payout",
                            "net",
                        )
                    },
                    "original_first_five": sam,
                    "market": {
                        k: m.get(k)
                        for k in (
                            "ticker",
                            "close_time",
                            "settlement_ts",
                            "settlement_value_dollars",
                        )
                    },
                    "source": source,
                    "original_listing_request": None
                    if sam
                    else remote[t]["request_hash"],
                    "tape": tape,
                }
            )
    finally:
        api.client.close()
    tally = Counter((o["rule"], o["status"], o["ticker"] in scoped) for o in rows)
    dump(
        OUT / "quantity-flag-inputs.json.gz",
        {
            "snapshot": "169e1c8d",
            "owned_sha256": sha(path),
            "orders": len(rows),
            "tickers": len({o["ticker"] for o in rows}),
            "events": len({o["event"] for o in rows}),
            "by_rule_status_scope": [
                {"rule": k[0], "status": k[1], "first_five": k[2], "orders": v}
                for k, v in sorted(tally.items())
            ],
            "flagged": result,
            "requests": api.refs,
            "cutoff": api.cut,
        },
    )


def replay():
    data = load(OUT / "quantity-flag-inputs.json.gz")
    out = []
    for item in data["flagged"]:
        r = item["order"]
        m = item["market"]
        side = r["side"]
        opp = "no" if side == "yes" else "yes"
        close = timestamp(m["close_time"])
        bid = Decimal(str(r["price"]))
        cut = min(close, ASOF)
        tape = sorted(item["tape"], key=lambda t: (t["ts"], t["id"]))
        assert len(tape) == len({t["id"] for t in tape})
        # The legacy worker rounds the observed price to an integer cent, accepts
        # all initiators, and flags a fill upon the first nonzero print through.
        paper = [
            t
            for t in tape
            if r["placed"] < t["ts"] < cut and round(float(t[side])) < bid
        ]
        strict = [
            t
            for t in tape
            if r["placed"] + 2 < t["ts"] < cut
            and t["block"] is False
            and t["side"] == opp
            and Decimal(str(t[side])) < bid
        ]
        touch = [
            t
            for t in tape
            if r["placed"] + 2 < t["ts"] < cut
            and t["block"] is False
            and t["side"] == opp
            and Decimal(str(t[side])) == bid
        ]

        def volume(vals):
            return sum((Decimal(t["size"]) for t in vals), Decimal(0))

        last_poll = volume([p for p in paper if p["ts"] <= r["polled"]])
        logged = Decimal(str(r["size_through"]))
        given = round(r["filled_at"], 6)
        fills = [p for p in paper if round(p["ts"], 6) == given]
        x = {
            "event": r["event"],
            "ticker": r["ticker"],
            "rule": r["rule"],
            "original_first_five": item["original_first_five"],
            "paper_status": r["status"],
            "paper_pnl_cents": r["net"],
            "entry_bid": r["price"],
            "recorded_through_lots": str(logged),
            "reconstructed_through_by_poll": str(last_poll),
            "all_initiator_through_lots": str(volume(paper)),
            "opposite_aggressor_through_lots": str(volume(strict)),
            "opposite_aggressor_lots_at_bid": str(volume(touch)),
            "strict_through_count": len(strict),
            "fractional_original_fill_prints": " ".join(p["id"] for p in fills),
            "fractional_original_fill_quantity": str(volume(fills)),
            "published_close": m["close_time"],
            "coverage": "complete to close" if close <= ASOF else "partial at snapshot",
            "strict_full_one_contract_by_deadline": volume(strict) >= 1,
            "paper_counter_matched_at_poll": last_poll == logged,
            "closed_paper_credit_without_strict_lot": r["status"] == "settled"
            and close <= ASOF
            and volume(strict) < 1,
            "inspection_source": item["source"],
            "tape_records": len(tape),
        }
        out.append(x)
    csv_write(OUT / "quantity-flags.csv", out)
    summary = {
        "orders": data["orders"],
        "tickers": data["tickers"],
        "events": data["events"],
        "flags": len(out),
        "confirmed_closed_sub_lot_credits": sum(
            r["closed_paper_credit_without_strict_lot"] for r in out
        ),
        "sub_lot_credited_pnl_cents": sum(
            r["paper_pnl_cents"]
            for r in out
            if r["closed_paper_credit_without_strict_lot"]
        ),
        "pending_at_snapshot": sum(r["coverage"] == "partial at snapshot" for r in out),
        "short_counters_with_recovered_full_lot": sum(
            r["strict_full_one_contract_by_deadline"] for r in out
        ),
        "known_attribution_first_five_flags": sum(
            r["original_first_five"] for r in out
        ),
    }
    dump(OUT / "quantity-summary.json", summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--acquire", action="store_true")
    if p.parse_args().acquire:
        acquire()
    replay()
