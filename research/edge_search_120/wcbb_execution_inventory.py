"""Pin the review cohort, order-receipt evidence and original request availability without tapes."""

from __future__ import annotations
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from research.edge_discovery.inventory import SNAP, event_date, benchmark
from research.edge_search_120.a_catalog import RESULT, ROOT
from research.edge_search_120.a_source import load, save

OUT = RESULT / "wcbb_execution"
REVIEW = SNAP / "processed/2026-12-06-promotion-review-112835"
LOG = Path("/Users/hyperionpett/code/kalshi-bot/logs/trader.log")
RULE = "wcbb_low_rel15"
CACHE = ROOT / "data/raw/edge-search-120-wcbb-execution"


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def log_time(clock, reference):
    h, m, s = map(int, clock.split(":"))
    epoch = (
        datetime.fromtimestamp(reference, timezone.utc)
        .replace(hour=h, minute=m, second=s, microsecond=0)
        .timestamp()
    )
    return min((epoch - 86400, epoch, epoch + 86400), key=lambda t: abs(t - reference))


def extract():
    outs = load(REVIEW / "state.json")["orders"]
    js = defaultdict(list)
    for line in (REVIEW / "journal.jsonl").open():
        r = json.loads(line)
        js[r.get("id")].append(r)
    rows = {}
    for x in outs:
        if x["rule"] != RULE:
            continue
        l = x.get("live") or {}
        accepted = "order_id" in l
        jr = js[x["id"]]
        j_ack = [v for v in jr if v["kind"] == "live_order"]
        assert len(j_ack) == int(accepted)
        if accepted:
            assert j_ack[0]["event"] == x["event"] and j_ack[0]["price"] == x["price"]
        qty = l.get("filled", 0.0)
        why = (
            (
                "balance_rejected"
                if "insufficient_balance" in str(l.get("error", ""))
                else "other_submission_error"
            )
            if not accepted
            else None
        )
        row = dict(
            id=x["id"],
            event=x["event"],
            ticker=x["ticker"],
            date=event_date(x["event"]),
            kind=x["kind"],
            side=x["side"],
            limit=x["price"],
            loop=x["placed"],
            ask_when_placed=x["ask_when_placed"],
            acknowledged=accepted,
            disposition=l.get("exchange_status", why),
            requested_qty=l.get("count"),
            filled_qty=qty,
            acked_fill_qty=j_ack[0]["filled"] if j_ack else None,
            fee_dollars=l.get("fees"),
            cost_dollars=l.get("cost"),
            filled_price_cents=round(100 * l["cost"] / qty, 8) if qty else None,
            filled_fee_cents=round(100 * l["fees"] / qty, 8) if qty else None,
            queue_first=l.get("queue_first"),
            queue_last=l.get("queue"),
            actual_pnl_dollars=l.get("pnl"),
            payout_cents=100 * x["payout"],
            settled_ts=x["settled_at"],
            early_cancel_flag=bool(
                l.get("cancelled")
                or l.get("canceled")
                or any(j["kind"] == "live_cancel" for j in jr)
            ),
            order_id_sha256=hashlib.sha256(l["order_id"].encode()).hexdigest()
            if accepted
            else None,
            journal_kinds=[j["kind"] for j in jr],
            ack_row_time=None,
            local_order_time=None,
            early_cancel_row_time=None,
        )
        rows[x["id"]] = row
    assert len(rows) == 38 and sum(v["acknowledged"] for v in rows.values()) == 24
    receipts = []
    pattern = re.compile(
        r"^(\d\d:\d\d:\d\d) (order|live_order|live_cancel|live_fill|live_error|settle) id=(\d+) "
    )
    for log in (LOG, LOG.with_name("trader-429.log")):
        if not log.exists():
            continue
        for line in log.open(errors="replace"):
            m = pattern.match(line)
            if not m or int(m[3]) not in rows:
                continue
            r = rows[int(m[3])]
            kind = m[2]
            if f"event={r['event']} " not in line:
                continue
            if kind == "order" and f"rule={RULE} " not in line:
                continue
            if kind in ("order", "live_order") and (
                f"side={r['side']} " not in line or f"price={r['limit']} " not in line
            ):
                continue
            if kind == "live_order" and f"count={r['requested_qty']} " not in line:
                continue
            nearest = (
                r["loop"]
                if kind in ("order", "live_order", "live_error")
                else r["settled_ts"]
                if kind == "settle"
                else (r["loop"] + r["settled_ts"]) / 2
            )
            t = log_time(m[1], nearest)
            if not r["loop"] - 2 <= t <= r["settled_ts"] + 3600:
                continue
            if kind in ("order", "live_order", "live_error") and t - r["loop"] > 600:
                continue
            if kind in ("order", "live_order", "live_cancel"):
                k = {
                    "order": "local_order_time",
                    "live_order": "ack_row_time",
                    "live_cancel": "early_cancel_row_time",
                }[kind]
                if r[k] is not None and r[k] != t:
                    raise ValueError("ambiguous order log")
                r[k] = t
            if kind == "live_fill":
                r.setdefault("local_actual_fill_poll_times", []).append(t)
            # Error bodies can include order details. Persist class and matched identifiers only.
            receipts.append(
                dict(
                    log=log.name,
                    id=r["id"],
                    event=r["event"],
                    kind=kind,
                    reported_second_utc=int(t),
                    sha256=hashlib.sha256(line.rstrip().encode()).hexdigest(),
                    line=None if kind == "live_error" else line.strip(),
                )
            )
    ordered = sorted(rows.values(), key=lambda r: (r["date"], r["id"]))
    save(OUT / "orders.json.gz", ordered)
    save(OUT / "receipts.json.gz", receipts)
    _, bench = benchmark()
    owned = SNAP / "raw/cost-research-v1"

    def key(path, params):
        return hashlib.sha256(
            json.dumps([path, params], sort_keys=True).encode()
        ).hexdigest()

    available = {}
    for r in ordered:
        if not r["acknowledged"]:
            continue
        keys = {
            api: key(api, {})
            for api in ("/markets/" + r["ticker"], "/historical/markets/" + r["ticker"])
        }
        available[r["ticker"]] = [
            api for api, k in keys.items() if (owned / (k + ".json")).is_file()
        ]
    save(
        OUT / "inventory.json",
        {
            "orders_sha256": sha(OUT / "orders.json.gz"),
            "receipt_rows_sha256": sha(OUT / "receipts.json.gz"),
            "original_snapshot": "169e1c8d",
            "source_hashes": {
                f.name: sha(f)
                for f in (REVIEW / "state.json", REVIEW / "journal.jsonl")
            },
            "eligible_by_date": dict(Counter(r["date"] for r in ordered)),
            "dispositions": dict(Counter(r["disposition"] for r in ordered)),
            "accepted_ack_clocks": sum(
                r["ack_row_time"] is not None for r in ordered if r["acknowledged"]
            ),
            "acknowledged_cancel_flags": sum(
                r["early_cancel_flag"] for r in ordered if r["acknowledged"]
            ),
            "owned_public_market_exact_request_matches": available,
            "owned_cost_cache_files": len(list(owned.glob("*.json"))),
            "benchmark": {
                "signals": bench["signals"],
                "fills": bench["fills"],
                "lift_pct": bench["lift"],
                "date_clustered_ci95_pct": bench["ci95"],
            },
        },
    )
    print(
        load(OUT / "inventory.json")["dispositions"],
        "accepted ack times",
        sum(r["ack_row_time"] is not None for r in ordered if r["acknowledged"]),
        "orders sha",
        sha(OUT / "orders.json.gz"),
    )


if __name__ == "__main__":
    extract()
