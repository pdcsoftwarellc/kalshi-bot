"""Offline one-contract college underdog post-only replacement screen."""

import csv
import gzip
import json
import math
from collections import Counter
from decimal import Decimal
from statistics import NormalDist

import numpy as np

from research.edge_discovery.inventory import dump, read, sha
from research.edge_discovery.rules import crossed, fee
from research.next_edges.college_inputs import OUT


def arrival_range(candle, side):
    if not candle:
        return None
    q = candle["yes_ask" if side == "yes" else "yes_bid"]

    def price(k):
        v = q.get(k + "_dollars", q.get(k))
        return float(100 * Decimal(str(v))) if v is not None else None

    lo, hi = price("low"), price("high")
    if lo is None or hi is None or not 0 < lo <= hi < 100:
        return None
    return (lo, hi) if side == "yes" else (round(100 - hi, 6), round(100 - lo, 6))


def score(row, evidence, fees):
    r = dict(row)
    r["split"] = (
        "development"
        if r["date"] <= "2026-11-30"
        else "exploratory replication"
        if r["date"] <= "2026-12-06"
        else "partial holdout"
    )
    if r["disposition"] != "accepted settled":
        r["passive_status"] = "fixed account skip"
        return r
    r["taker_cost"] = r["actual_price"] + r["actual_fee"]
    r["taker_net"] = r["payout"] - r["taker_cost"]
    if not evidence:
        r["passive_status"] = "missing placement clock or predecision schedule"
        # No known fee change during the affected dates. A missing clock could otherwise span a change.
        r["potential_fee"] = fee(fees, r["event"], r["loop"], r["bid"], True)
        r["potential_net"] = r["payout"] - r["bid"] - r["potential_fee"]
        return r
    r["arrival"] = r["signal"] + 2
    r["expiry"] = min(r["signal"] + 60, r["tip"])
    tape = evidence["trades"]
    t = crossed(tape, r["side"], r["bid"], r["arrival"], r["expiry"])
    in_window = [x for x in tape if r["arrival"] < x["ts"] < r["expiry"]]
    opposite = [x for x in in_window if not x["block"] and x["side"] == {"yes": "no", "no": "yes"}[r["side"]]]
    r["window_trades"] = len(in_window)
    r["nonblock_opposite_size"] = sum(float(x["size"]) for x in opposite)
    r["touch_size"] = float(sum(Decimal(x["size"]) for x in opposite if x[r["side"]] == r["bid"]))
    r["at_or_below_size"] = float(sum(Decimal(x["size"]) for x in opposite if x[r["side"]] <= r["bid"]))
    r["through_id"] = t["id"] if t else None
    r["through_ts"] = t["ts"] if t else None
    r["potential_fee"] = fee(fees, r["event"], t["ts"] if t else r["signal"], r["bid"], True)
    assert r["potential_fee"] is not None
    r["potential_net"] = r["payout"] - r["bid"] - r["potential_fee"]
    if r["expiry"] <= r["arrival"]:
        status = "expired before arrival"
    elif t is None:
        status = "no qualifying through-print"
    else:
        candle = evidence["bar"]
        if candle:
            assert candle["end_period_ts"] - 60 < r["arrival"] < candle["end_period_ts"]
            r["arrival_candle_end"] = candle["end_period_ts"]
        band = arrival_range(candle, r["side"])
        if band:
            r["arrival_ask_low"], r["arrival_ask_high"] = band
        if band and band[0] > r["bid"]:
            status = "candle supports post, through-print"
        elif band and band[1] <= r["bid"]:
            status = "candle supports rejection"
        else:
            status = "indeterminate post, through-print"
    r["passive_status"] = status
    return r


SUPPORTED = "candle supports post, through-print"
UNKNOWN = "indeterminate post, through-print"
MISSING = "missing placement clock or predecision schedule"


def exposure(r, mode):
    status = r["passive_status"]
    if status == "fixed account skip":
        return False, False
    if status == MISSING:
        return False, True
    if mode == "queue sensitivity including touches":
        return False, r["at_or_below_size"] >= 1
    if mode == "all through acceptance unknown":
        return False, bool(r["through_id"])
    return status == SUPPORTED, status == UNKNOWN


def endpoint(r, mode, upper):
    known, unknown = exposure(r, mode)
    if known:
        return r["potential_net"]
    if unknown:
        return (max if upper else min)(0, r["potential_net"])
    return 0


def scenario(rows, assume_posted):
    def fills(r):
        return r["passive_status"] == SUPPORTED or assume_posted and r["passive_status"] == UNKNOWN

    filled = [r for r in rows if fills(r)]
    actual = sum(r.get("taker_net", 0) for r in rows)
    base_fill = [r for r in rows if "taker_net" in r]
    cost = sum(r["bid"] + r["potential_fee"] for r in filled)
    net = sum(r["potential_net"] for r in filled)
    price_saved = sum(r["actual_price"] - r["bid"] for r in filled)
    fee_saved = sum(r["actual_fee"] - r["potential_fee"] for r in filled)
    missed = [r for r in base_fill if not fills(r)]
    missed_net = sum(r["taker_net"] for r in missed)
    assert abs(price_saved + fee_saved - missed_net - (net - actual)) < 1e-6
    n = len(rows)
    best = min(rows, key=lambda r: (-(r["potential_net"] if fills(r) else 0), r["event"]))
    best_net = best["potential_net"] if fills(best) else 0
    best_cost = best["bid"] + best["potential_fee"] if fills(best) else 0
    return {
        "fills": len(filled),
        "eligible": n,
        "gross_cost": cost,
        "net": net,
        "net_per_game": net / n,
        "taker_net": actual,
        "delta": (net - actual) / n,
        "price_saved": price_saved,
        "fee_saved": fee_saved,
        "missed_games": len(missed),
        "missed_winners": sum(r["taker_net"] > 0 for r in missed),
        "missed_losers": sum(r["taker_net"] < 0 for r in missed),
        "missed_taker_net": missed_net,
        "return_pct": 100 * net / cost if cost else None,
        "stressed_return_pct": 100 * (net - len(filled)) / (cost + len(filled)) if cost else None,
        "stressed_delta": ((net - len(filled)) - (actual - len(base_fill))) / n,
        "removed_game": best["event"],
        "without_best_return_pct": 100 * (net - best_net) / (cost - best_cost) if cost > best_cost else None,
        "without_best_delta": (net - best_net - actual + best.get("taker_net", 0)) / (n - 1)
        if n > 1
        else None,
        "fills_by_month": Counter(r["date"][:7] for r in filled),
    }


def stats(rows, scenario_allowed=True, power=False):
    if not rows:
        return {"n": 0}
    n = len(rows)
    days = sorted({r["date"] for r in rows})
    groups = [[r for r in rows if r["date"] == d] for d in days]
    counts = np.array([len(g) for g in groups])
    draws = np.random.default_rng(1208).integers(len(days), size=(5000, len(days)))
    base = np.array([sum(r.get("taker_net", 0) for r in g) for g in groups])
    res = {
        "n": n,
        "dates": len(days),
        "taker_net": base.sum(),
        "taker_per_game": base.sum() / n,
        "status": Counter(r["passive_status"] for r in rows),
    }
    for mode in [
        "envelope conditional",
        "all through acceptance unknown",
        "queue sensitivity including touches",
    ]:
        bounds = {}
        for upper in (False, True):
            nets = np.array([sum(endpoint(r, mode, upper) for r in g) for g in groups])
            delta = nets - base

            def ci(v):
                return np.percentile(v[draws].sum(axis=1) / counts[draws].sum(axis=1), [1.25, 98.75]).tolist()

            estimate = {
                "net_per_game": nets.sum() / n,
                "delta": delta.sum() / n,
                "net_ci": ci(nets),
                "delta_ci": ci(delta),
            }
            bounds["upper" if upper else "lower"] = estimate
        res[mode] = bounds
    if scenario_allowed:
        for posted in (False, True):
            key = "unknown accepted" if posted else "supported only"
            s = scenario(rows, posted)
            if power:
                delta = np.array(
                    [
                        sum(
                            (
                                r["potential_net"]
                                if r["passive_status"] == SUPPORTED
                                or (posted and r["passive_status"] == UNKNOWN)
                                else 0
                            )
                            - r.get("taker_net", 0)
                            for r in g
                        )
                        for g in groups
                    ]
                )
                rem = delta - counts * s["delta"]
                sd = math.sqrt(len(days) / (len(days) - 1) * (rem @ rem) / n) if len(days) > 1 else None
                z = NormalDist().inv_cdf(0.9875) + NormalDist().inv_cdf(0.8)
                s["development_effective_sd"] = sd
                s["power_games_for_1_cent"] = math.ceil((z * sd) ** 2) if sd else None
            res[key] = s
    return res


def main():
    inv = read(OUT / "inventory.json")
    data = json.loads(gzip.decompress((OUT / "public-inputs.json.gz").read_bytes()))
    assert sha(OUT / "inventory.json") == data["inventory_sha256"]
    ledger = []
    for o in inv["rows"]:
        r = score(o, data["data"][o["event"]], data["fees"])
        for mode, key in [
            ("envelope conditional", "envelope"),
            ("all through acceptance unknown", "all_through"),
        ]:
            for upper, label in [(False, "lower"), (True, "upper")]:
                r[f"{key}_{label}_delta"] = endpoint(r, mode, upper) - r.get("taker_net", 0)
        ledger.append(r)
    ledger.sort(key=lambda r: (r["date"], r["loop"], r["id"]))
    fields = list(dict.fromkeys(k for r in ledger for k in r))
    with (OUT / "events.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(ledger)
    accepted = [r for r in ledger if r["disposition"] == "accepted settled"]
    timed = [r for r in accepted if r["passive_status"] != MISSING]
    fixed = [r for r in ledger if r["passive_status"] != MISSING]
    queue_games = [r for r in timed if r["at_or_below_size"] >= 1]
    touch_only = [r for r in queue_games if not r["through_id"]]
    actual_net = sum(r["taker_net"] for r in timed)
    queue_net = sum(r["potential_net"] for r in queue_games)
    metrics = {
        "mechanical_queue_sensitivity": {
            "touch_only_games": len(touch_only),
            "touch_only_net": sum(r["potential_net"] for r in touch_only),
            "all_at_or_below_games": len(queue_games),
            "all_at_or_below_net": queue_net,
            "all_at_or_below_delta_per_game": (queue_net - actual_net) / len(timed) if timed else None,
        },
        "benchmark": inv["benchmark"],
        "resting_fee_check": inv["resting_fee_check"],
        "archive_trade_rows": sum(len(v["trades"]) for v in data["data"].values() if v),
        "snapshot_actual_account": stats(ledger, False),
        "snapshot_accessible": stats(accepted, False),
        "timed_fixed_account": stats(fixed),
        "timed_accessible": stats(timed),
        "cutoff": data["cutoff"],
        "fees": data["fees"],
    }
    for split in ("development", "exploratory replication", "partial holdout"):
        metrics[split] = stats([r for r in timed if r["split"] == split], power=split == "development")
    dump(OUT / "metrics.json", metrics)
    print(json.dumps(metrics["timed_accessible"], indent=2))


if __name__ == "__main__":
    main()
