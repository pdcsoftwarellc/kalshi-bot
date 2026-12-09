"""Find owned coverage and order overlaps without reading sealed trial ledgers."""

import json
from collections import Counter, defaultdict

from research.edge_discovery.inventory import SNAP
from research.edge_search_120.c_public import dump
from research.edge_search_120.d_data import OUT, SERIES


def inventory_owned():
    targets = tuple(s + "-" for s in SERIES.values())
    counts, listings, tape, schedules = Counter(), defaultdict(set), defaultdict(set), {}
    cache = SNAP / "raw/cost-research-v1"
    for f in cache.glob("*.json"):
        counts["cost_files"] += 1
        raw = f.read_bytes()
        if not any(s.encode() in raw for s in targets):
            continue
        obj = json.loads(raw)
        for item in obj.get("markets", []):
            e = item.get("event_ticker", "")
            if e.startswith(targets):
                listings[e].add(item["ticker"])
        for r in obj.get("trades", []):
            t = r["ticker"]
            if t.startswith(targets):
                tape[t].add(r["trade_id"])
    for f in sorted((SNAP / "raw/live-games").glob("*.jsonl")):
        with f.open("rb") as stream:
            for line in stream:
                if not any(s.encode() in line for s in targets):
                    continue
                r = json.loads(line)
                e = r["event"]
                if not e.startswith(targets) or not r.get("start"):
                    continue
                when = r["ts"]
                start = r["start"]
                key = e + "|" + start
                if key not in schedules or schedules[key] > when:
                    schedules[key] = when
    allorders = json.loads((SNAP / "paper/state.json").read_bytes())["orders"]
    orders = []
    for r in allorders:
        t = r.get("ticker", "")
        if not t.startswith(targets):
            continue
        live = r.get("live", {})
        orders.append(
            {k: r.get(k) for k in ("ticker", "event", "placed", "side", "price", "rule")}
            | {"actual_order_id_present": bool(live.get("order_id")), "actual_filled": live.get("filled")}
        )
    dump(
        OUT / "owned.json.gz",
        {
            "counts": counts,
            "prior_listing_tickers": {e: sorted(v) for e, v in listings.items()},
            "identified_prior_trade_counts": {t: len(v) for t, v in tape.items()},
            "schedules": schedules,
            "orders": orders,
        },
    )
    print(counts, len(listings), len(tape), len(schedules), len(orders))


if __name__ == "__main__":
    inventory_owned()
