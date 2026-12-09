"""One prespecified quote per completed mentioned term's first strict-through signal."""

import argparse
import csv
import math
import statistics
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from research.edge_discovery.rules import fee
from research.edge_search_120.c1_backfill import candles, trades
from research.edge_search_120.c_public import ROOT, Public, dump, load

ORIG = ROOT / "research/results/edge-discovery-2026-12-07"
OUT = ROOT / "research/results/edge-search-120/mention_spread_audit"


def csv_rows(p):
    with Path(p).open() as f:
        return list(csv.DictReader(f))


def csv_write(p, rows):
    with Path(p).open("w", newline="") as f:
        out = csv.DictWriter(
            f, fieldnames=list(dict.fromkeys(k for r in rows for k in r))
        )
        out.writeheader()
        out.writerows(rows)


def targets():
    ev = {
        r["event"]
        for r in csv_rows(ORIG / "events.csv")
        if r["hypothesis"] == "Mentions flow" and r["control_net"] and r["mirror_net"]
    }
    result = {}
    for r in csv_rows(ORIG / "mention-terms.csv"):
        if r["event"] not in ev:
            continue
        times = [
            (float(r[s + "_print_ts"]), s) for s in ("yes", "no") if r[s + "_print_ts"]
        ]
        if not times:
            continue
        times.sort(key=lambda v: (v[0], v[1] != "yes"))
        first, side = times[0]
        at = 60 * math.ceil((first + 60) / 60)
        other_time = times[1][0] if len(times) > 1 else None
        result[r["ticker"]] = {
            "ticker": r["ticker"],
            "event": r["event"],
            "first_time": first,
            "first_print": r[side + "_print_id"],
            "side": side,
            "entry": int(r[side]),
            "dated_entry_fee": float(r[side + "_fee"]),
            "D": at,
            "other_fill": other_time,
            "other_already_filled": other_time is not None and other_time <= at,
            "other_during_tape": other_time is not None and at < other_time <= at + 15,
            "tied": bool(other_time == first),
            "close": float(r["expiry"]),
        }
    return result


def acquire():
    rs = targets()
    markets = load(ORIG / "public-inputs.json.gz")["mentions"]
    api = Public(ROOT / "data/raw/edge-search-mention-exit")
    groups = defaultdict(list)
    out = {}
    for t, r in rs.items():
        if r["D"] >= r["close"]:
            out[t] = {"quote": None, "tape": None, "status": "closed"}
        else:
            groups[r["D"]].append(t)
    try:
        for at, ticks in sorted(groups.items()):
            ms = [markets[rs[t]["event"]][t]["market"] for t in ticks]
            b = candles(api, ms, at, at)
            for t in ticks:
                close = rs[t]["close"]
                tape = trades(api, t, at, min(at + 15, close))
                out[t] = {
                    "quote": b.get(t, {}).get(str(at)),
                    "tape": [q for q in tape if q["ts"] < close],
                    "status": "open",
                    "full_tape_window": at + 15 < close,
                }
    finally:
        api.client.close()
    dump(
        OUT / "exit-inputs.json.gz",
        {"data": out, "requests": api.refs, "cutoff": api.cut},
    )
    print(
        "quote dates",
        len(groups),
        "terms",
        len(rs),
        "responses",
        len(api.refs),
        flush=True,
    )


def replay():
    rs = targets()
    saved = load(OUT / "exit-inputs.json.gz")["data"]
    fees = load(ORIG / "public-inputs.json.gz")["fees"]
    tally = Counter()
    rows = []
    for t, r in sorted(rs.items()):
        seen = saved[t]
        row = dict(r)
        rows.append(row)
        row["market_status"] = seen["status"]
        tally["targeted"] += 1
        tally["second_already_filled"] += r["other_already_filled"]
        if seen["status"] != "open":
            row["quote_status"] = "closed before D"
            continue
        bar = seen["quote"] or {}
        side = r["side"]
        opp = "no" if side == "yes" else "yes"
        at = r["D"]
        bid, ask = bar.get("bid"), bar.get("ask")
        complete = bid is not None and ask is not None and 0 < bid < ask < 100
        quality = (
            "missing minute"
            if not bar
            else "one-sided or crossed"
            if not complete
            else "inactive quote"
            if not bar["active"]
            else "fresh two-sided"
        )
        tape = seen["tape"]
        assert all(at < p["ts"] <= at + 15 and p["ts"] < r["close"] for p in tape)
        row.update(
            quote_status=quality,
            yes_bid=bid,
            yes_ask=ask,
            minute_active=bar.get("active"),
            window_trades=len(tape),
            full_tape_window=seen["full_tape_window"],
        )
        tally[quality] += 1
        if not complete:
            continue
        exit_bid = bid if side == "yes" else 100 - ask
        closing_cost = fee(fees, r["event"], at, 100 - exit_bid, False)
        if closing_cost is None:
            row["quote_status"] = "unknown dated exit fee"
            continue
        pnl = round(exit_bid - r["entry"] - r["dated_entry_fee"] - closing_cost, 6)
        prints = [
            p
            for p in tape
            if p["block"] is False and p["side"] == opp and p[side] >= exit_bid
        ]
        vol = sum((Decimal(p["size"]) for p in prints), Decimal(0))
        supported = vol >= 1
        row.update(
            hypothetical_exit_bid=exit_bid,
            dated_taker_fee=closing_cost,
            displayed_quote_roundtrip_cents=pnl,
            corroborating_volume=str(vol),
            source_trade_ids=" ".join(p["id"] for p in prints),
            fresh_and_corroborated=quality == "fresh two-sided" and supported,
        )
    csv_write(OUT / "exit-checkpoints.csv", rows)

    def aggregates(group):
        fresh = [r for r in group if r["quote_status"] == "fresh two-sided"]
        proof = [r for r in fresh if r["fresh_and_corroborated"]]
        vals = [r["displayed_quote_roundtrip_cents"] for r in fresh]
        return {
            "targets": len(group),
            "quote_states": dict(Counter(r["quote_status"] for r in group)),
            "fresh": len(fresh),
            "fresh_by_original_side": dict(Counter(r["side"] for r in fresh)),
            "full_trade_windows": sum(r.get("full_tape_window", False) for r in group),
            "all_window_trades": sum(r.get("window_trades", 0) for r in group),
            "other_original_leg_fills_inside_tape_window": sum(
                r["other_during_tape"] for r in group
            ),
            "tape_supported": len(proof),
            "fresh_positive": sum(v > 0 for v in vals),
            "fresh_flat": sum(v == 0 for v in vals),
            "fresh_negative": sum(v < 0 for v in vals),
            "dated_taker_fees_cents_on_fresh": round(
                sum(r["dated_taker_fee"] for r in fresh), 6
            ),
            "median_exit_mark_cents_on_fresh": statistics.median(vals)
            if vals
            else None,
            "min_exit_mark_cents_on_fresh": min(vals) if vals else None,
            "max_exit_mark_cents_on_fresh": max(vals) if vals else None,
            "sum_exit_mark_cents_on_fresh": round(sum(vals), 6),
            "mean_exit_mark_cents_on_fresh": round(sum(vals) / len(vals), 6)
            if vals
            else None,
            "tape_supported_marks": [
                {"ticker": r["ticker"], "mark": r["displayed_quote_roundtrip_cents"]}
                for r in proof
            ],
        }

    summary = {
        k: aggregates(v)
        for k, v in {
            "all": rows,
            "inventory_still_open_at_D": [
                r for r in rows if not r["other_already_filled"]
            ],
            "already_paired_at_D": [r for r in rows if r["other_already_filled"]],
        }.items()
    }
    dump(OUT / "exit-summary.json", summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--acquire", action="store_true")
    if p.parse_args().acquire:
        acquire()
    replay()
