"""Freeze new December 9 mention placements and score only the public window observed."""

import argparse
import csv
import json
from collections import Counter, defaultdict

from research.edge_discovery.rules import crossed, flow
from research.edge_search_120.c1_backfill import trades
from research.edge_search_120.c_public import ROOT, Public, dump, load, timestamp
from research.edge_search_120.original_extension import MAIN, NEW, OUT


def register():
    extension = load(OUT / "schedule_extract.json")
    wanted = {r["event"] for r in extension["new_regular_mention_orders"]}
    paper = json.loads((MAIN / "paper/mentions.json").read_bytes())
    allowed = set(paper["non_sports_series"])
    orders = [o for o in paper["orders"] if o.get("event") in wanted and o["placed"] <= NEW]
    mirrors = {o["ticker"]: o for o in orders if o["rule"] == "mention_mirror"}
    groups = defaultdict(list)
    for o in sorted(orders, key=lambda x: (x["placed"], x["id"], x["ticker"])):
        e = o["event"]
        t = o["ticker"]
        if (
            o["rule"] != "mention_no"
            or o["family"] == "sports broadcasts"
            or t.partition("-")[0] not in allowed
        ):
            continue
        mid = o.get("yes_mid", 101 - o["price"] - o["spread"] / 2)
        ls = groups[e]
        if not 20 <= mid <= 80 or len(ls) >= 5 or any(x["ticker"] == t for x in ls):
            continue
        m = mirrors.get(t, {})
        ls.append(
            {
                "event": e,
                "rank": len(ls) + 1,
                "id": o["id"],
                "ticker": t,
                "placed": o["placed"],
                "mid": mid,
                "no": o["price"],
                "yes": m.get("price"),
                "mirror_placed": m.get("placed"),
            }
        )
    dump(OUT / "new_mention_placements.json", {"asof": NEW, "events": groups})


def acquire():
    if not (OUT / "new_mention_placements.json").exists():
        register()
    g = load(OUT / "new_mention_placements.json")["events"]
    api = Public(ROOT / "data/raw/edge-search-120-mention-extension")
    archive = {}
    for e, ls in g.items():
        ms = {m["ticker"]: m for m in api.pages("/markets", "markets", event_ticker=e, limit=1000)}
        for o in ls:
            t = o["ticker"]
            m = ms.get(t)
            if not m:
                continue
            end = min(NEW, timestamp(m["close_time"]))
            tape = trades(api, t, o["placed"] - 3600 - 0.001, end)
            archive[t] = {
                "tape": tape,
                "close": m["close_time"],
                "pending_settlement": not m.get("settlement_ts") or timestamp(m["settlement_ts"]) > NEW,
            }
    dump(OUT / "new_mention_tape.json.gz", {"data": archive, "cutoff": api.cut, "requests": api.refs})


def replay():
    pack = load(OUT / "new_mention_tape.json.gz")["data"]
    rows = []
    for ls in load(OUT / "new_mention_placements.json")["events"].values():
        for o in ls:
            r = dict(o)
            rows.append(r)
            s = pack.get(o["ticker"])
            if s is None:
                r["status"] = "missing market"
                continue
            tape = s["tape"]
            total, yes, passed = flow(tape, o["placed"])
            end = min(timestamp(s["close"]), NEW)
            nohit = crossed(tape, "no", o["no"], o["placed"] + 2, end)
            yeshit = (
                crossed(tape, "yes", o["yes"], o["mirror_placed"] + 2, end)
                if o["mirror_placed"] is not None
                else None
            )
            r.update(
                flow_volume=total,
                yes_volume=yes,
                passed=passed,
                market_closes=s["close"],
                candidate_through=bool(nohit and passed),
                control_through=bool(nohit),
                mirror_through=bool(yeshit),
                status="open at extension cutoff" if timestamp(s["close"]) > NEW else "closed",
            )
            if nohit:
                r["control_trade_id"] = nohit["id"]
            if yeshit:
                r["mirror_trade_id"] = yeshit["id"]
    with (OUT / "new_mention_terms.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=sorted({k for r in rows for k in r}))
        w.writeheader()
        w.writerows(rows)
    counts = {
        "registered_terms": len(rows),
        "events": len({r["event"] for r in rows}),
        "pass": sum(r.get("passed") is True for r in rows),
        "candidate_through_before_cutoff": sum(r.get("candidate_through", False) for r in rows),
        "control_through_before_cutoff": sum(r.get("control_through", False) for r in rows),
        "mirror_through_before_cutoff": sum(r.get("mirror_through", False) for r in rows),
        "status": dict(Counter(r["status"] for r in rows)),
    }
    dump(OUT / "new_mention_counts.json", counts)
    merge_event_ledger(rows)
    print(counts)


def merge_event_ledger(new_terms):
    fields = ("event", "split", "terms", "candidate_net", "control_net", "mirror_net")
    original = ROOT / "research/results/edge-discovery-2026-12-07/events.csv"
    with original.open(newline="") as f:
        events = {
            r["event"]: {key: r[key] for key in fields}
            for r in csv.DictReader(f)
            if r["hypothesis"] == "Mentions flow"
        }
    groups = defaultdict(list)
    for row in new_terms:
        groups[row["event"]].append(row)
    for event, terms in groups.items():
        if event in events:
            raise ValueError(f"Overlapping extension event: {event}")
        events[event] = {
            "event": event,
            "split": "future event, extension",
            "terms": len(terms),
            "candidate_net": 0 if all(r.get("passed") is False for r in terms) else None,
            "control_net": None,
            "mirror_net": None,
        }
    with (OUT / "all_mention_events.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(events[e] for e in sorted(events))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--acquire", action="store_true")
    args = cli.parse_args()
    if args.acquire:
        acquire()
    replay()
