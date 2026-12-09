"""Offline public-tape calibration against acknowledged, completed legacy orders."""

import csv
import hashlib
import json
from collections import Counter

from research.edge_discovery.inventory import SNAP
from research.edge_search_120.c_public import ROOT, dump, load

OUT = ROOT / "research/results/edge-search-120/execution_audit"
COLLEGE = ROOT / "research/results/next-edges-college"


def pin():
    OUT.mkdir(exist_ok=True, parents=True)
    public = load(COLLEGE / "public-inputs.json.gz")["data"]
    with (COLLEGE / "events.csv").open(newline="") as f:
        people = list(csv.DictReader(f))
    # Legacy paper logic on these uncapped rest orders used all prints at rounded prices (paper/rules.py).
    # Retain its identity so this table is not presented as a validation of the current strict side/time rule.
    state = json.loads((SNAP / "paper/state.json").read_bytes())
    resting = []
    for o in state["orders"]:
        live = o.get("live") or {}
        if o["kind"] != "rest" or not live.get("order_id") or "pnl" not in live:
            continue
        resting.append(
            {
                "event": o.get("event"),
                "ticker": o["ticker"],
                "rule": o["rule"],
                "side": o["side"],
                "bid": o["price"],
                "actual_qty": live["filled"],
                "legacy_through_size": o.get("size_through", 0),
                "legacy_at_size": o.get("size_at", 0),
            }
        )
    takers = []
    for row in people:
        if row["disposition"] == "accepted settled" and row["signal"] and row["event"] in public:
            fields = (
                "event",
                "date",
                "ticker",
                "side",
                "arrival",
                "ask",
                "actual_quantity",
                "actual_price",
                "actual_fee",
            )
            takers.append({k: row[k] for k in fields} | {"trades": public[row["event"]]["trades"]})
    raw = {
        "takers": takers,
        "rests": resting,
        "sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (COLLEGE / "events.csv", COLLEGE / "public-inputs.json.gz", SNAP / "paper/state.json")
        },
    }
    dump(OUT / "pinned_orders.json.gz", raw)


def main():
    facts = load(OUT / "pinned_orders.json.gz")
    real = []
    for r in facts["takers"]:
        qty = float(r["actual_quantity"])
        ask = float(r["ask"])
        side = r["side"]
        arrival = float(r["arrival"])
        trades = r["trades"]
        window = [x for x in trades if arrival < x["ts"] <= arrival + 15 and x["block"] is False]
        supported = sum(float(t["size"]) for t in window if t["side"] == side and t[side] <= ask + 1e-8)
        real.append(
            {
                "event": r["event"],
                "rule": "cbb_underdog",
                "date": r["date"],
                "ticker": r["ticker"],
                "side": side,
                "arrival": arrival,
                "ask": ask,
                "actual_fill_qty": qty,
                "actual_avg_price": r["actual_price"],
                "dated_fee": r["actual_fee"],
                "window_prints": len(window),
                "same_side_size_at_or_below": supported,
                "tape_positive": int(supported >= 1 - 1e-9),
            }
        )
    with (OUT / "taker_events.csv").open("w", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(real[0]))
        w.writeheader()
        w.writerows(real)
    resting = facts["rests"]
    with (OUT / "resting_events.csv").open("w", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(resting[0]))
        w.writeheader()
        w.writerows(resting)
    counts = Counter((r["actual_fill_qty"] >= 1, r["tape_positive"] == 1) for r in real)
    rest = Counter((r["actual_qty"] >= 1, r["legacy_through_size"] >= 1) for r in resting)

    def display(c):
        return {
            ("actual_" + ("yes" if y else "no") + "_proxy_" + ("yes" if p else "no")): c[y, p]
            for y in (True, False)
            for p in (True, False)
        }

    out = {
        "taker": display(counts),
        "accepted_takers": len(real),
        "legacy_resting": display(rest),
        "closed_resting": len(resting),
        "known_limits": [
            "All sampled college taker orders were filled. Specificity is unidentifiable.",
            "Archived window is 15s after logged signal +2s. This is later than the IOC order's actual matching clock.",
            "The tape-only check uses the actual submitted price cap. It isolates the print corroboration component, without the registered minute freshness or archive quote.",
            "Legacy resting flags use all trade initiators, a rounded cent price, and the legacy expiry. They are not the strict opposite-aggressor rule.",
        ],
        "sha256": facts["sha256"],
    }
    dump(OUT / "metrics.json", out)
    print(out["taker"], out["legacy_resting"])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--pin",
        action="store_true",
        help="extract the original observation fields from the immutable SSD snapshot",
    )
    if parser.parse_args().pin:
        pin()
    main()
