"""Read-only cross-checks from the December 7 snapshot and the completed mention pairs."""

import csv
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "data/raw/edge-169e1c8d/data/paper/state.json"
TERMS = ROOT / "research/results/edge-discovery-2026-12-07/mention-terms.csv"


def college_resting(orders):
    """Calibrate fees and compare the worker's old paper fills on different same-series rules."""
    completed = [
        o
        for o in orders
        if o["ticker"].startswith("KXNCAAMBGAME-")
        and o["kind"] == "rest"
        and "order_id" in o.get("live", {})
        and "pnl" in o["live"]
    ]
    fees = Counter()
    dispositions = Counter()
    for o in completed:
        live = o["live"]
        real_fill = live["filled"] > 0
        dispositions[f"paper {o['status']}, exchange {'filled' if real_fill else 'unfilled'}"] += 1
        if real_fill:
            fee = 100 * Decimal(str(live["fees"])) / Decimal(str(live["filled"]))
            fees[f"{o['price']}c bid, {fee:.2f}c per contract"] += 1
    return {"accepted_completed_orders": len(completed), "dispositions": dispositions, "fees": fees}


def mention_expiry(terms):
    """Same already-studied 27 complete events as the December 7 recommendation."""
    by_date = defaultdict(lambda: np.zeros(4))
    events = set()
    count = 0
    for row in terms:
        if (
            row["split"] not in ("development", "exploratory replication")
            or not row["control_net"]
            or not row["mirror_net"]
        ):
            continue
        count += 1
        events.add((row["date"], row["event"]))
        cutoff = min(float(row["expiry"]), float(row["placed"]) + 3600)
        early = bool(row["no_print_ts"]) and float(row["no_print_ts"]) < cutoff
        net = float(row["control_net"])
        by_date[row["date"]] += [net if early else 0.0, net, int(early), int(row["control_fills"])]
    dates = sorted(by_date)
    sample = np.array([[sum(day == d for day, _ in events), *by_date[d]] for d in dates])
    n, short, full, n_short, n_full = sample.sum(axis=0)
    draws = np.random.default_rng(1207).integers(len(dates), size=(5000, len(dates)))
    denom, short_draws, full_draws, _, _ = sample[draws].sum(axis=1).T
    return {
        "terms": count,
        "events": int(n),
        "dates": len(dates),
        "one_hour_fills": int(n_short),
        "original_fills": int(n_full),
        "one_hour_net_cents": short,
        "original_net_cents": full,
        "paired_cents_per_event": (short - full) / n,
        "descriptive_95pct_date_interval": np.percentile(
            (short_draws - full_draws) / denom, [2.5, 97.5]
        ).tolist(),
    }


if __name__ == "__main__":
    with STATE.open() as state, TERMS.open(newline="") as terms:
        print(
            json.dumps(
                {
                    "same_series_completed_resting": college_resting(json.load(state)["orders"]),
                    "prior_one_hour_mention_check": mention_expiry(csv.DictReader(terms)),
                },
                indent=2,
            )
        )
