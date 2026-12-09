"""Offline, descriptive decision-to-arrival markout from the fixed C2 directions."""

import csv
import hashlib
from collections import Counter
from decimal import Decimal
from statistics import mean, median

from research.edge_discovery.rules import fee, quote
from research.edge_search_120.c1_backfill import CUT, iso
from research.edge_search_120.c2_backfill import select
from research.edge_search_120.c_public import ROOT, dump, load, timestamp

BASE = ROOT / "research/results/edge-search-120"
OUT = BASE / "c_markout"
D = Decimal


def d(v):
    return D(str(v))


def side_book(yes, side):
    b, a = map(d, yes)
    return (b, a) if side == "yes" else (100 - a, 100 - b)


def markout(initial, final, side, event, at, costs):
    b0, a0 = side_book(initial, side)
    b1, a1 = side_book(final, side)
    m0 = (b0 + a0) / 2
    m1 = (b1 + a1) / 2
    p = d(fee(costs, event, at, float(a0), False))
    # Closing the original side at its bid is equivalent to buying the opposite
    # side at the complement. Both generate the same one-contract sell cash.
    q = d(fee(costs, event, at + 60, float(100 - b1), False))
    entry = a0 + p
    liquidation = b1 - q
    move = m1 - m0
    net = liquidation - entry
    assert net == move - (a0 - m0) - (m1 - b1) - p - q
    result = {
        "decision_bid": b0,
        "decision_ask": a0,
        "decision_mid": m0,
        "entry_fee": p,
        "fee_inclusive_decision_ask": entry,
        "arrival_bid": b1,
        "arrival_ask": a1,
        "arrival_mid": m1,
        "exit_fee": q,
        "liquidation_bid_less_fee": liquidation,
        "bid_change": b1 - b0,
        "ask_change": a1 - a0,
        "midpoint_change": move,
        "entry_half_spread": a0 - m0,
        "exit_half_spread": m1 - b1,
        "mark_to_arrival_mid_net": m1 - entry,
        "taker_round_trip_net": net,
        "total_cost_vs_mid_move": move - net,
    }
    return {**{k: float(v) for k, v in result.items()}, "within_frozen_cap": a1 <= a0}


def aggregate(rows):
    scored = [r for r in rows if r["status"] == "priceable"]
    keys = [
        "midpoint_change",
        "bid_change",
        "ask_change",
        "entry_fee",
        "exit_fee",
        "entry_half_spread",
        "exit_half_spread",
        "fee_inclusive_decision_ask",
        "mark_to_arrival_mid_net",
        "taker_round_trip_net",
        "total_cost_vs_mid_move",
    ]
    return {
        "opportunities": len(rows),
        "complete": len(scored),
        "statuses": dict(Counter(r["status"] for r in rows)),
        "within_original_cap": sum(r["within_frozen_cap"] for r in scored),
        "positive_midpoint": sum(r["midpoint_change"] > 0 for r in scored),
        "positive_round_trip": sum(r["taker_round_trip_net"] > 0 for r in scored),
        "positive_midpoint_and_round_trip": sum(
            r["midpoint_change"] > 0 and r["taker_round_trip_net"] > 0 for r in scored
        ),
        "mean": {k: round(mean(r[k] for r in scored), 6) for k in keys}
        if scored
        else {},
        "median": {k: round(median(r[k] for r in scored), 6) for k in keys}
        if scored
        else {},
    }


def october(costs):
    older = BASE / "c_calibration"
    official = load(older / "source_windows.json.gz")
    direct = load(older / "signal_book_windows.json.gz")
    results = []
    for r in official:
        at = r["decision"]
        sel, _ = (
            select(r, r["candles"]) if r.get("btc") and r.get("eth") else (None, None)
        )
        if not sel:
            continue
        side = sel["side"]
        tick = sel["ticker"]
        event = r["eth"]["event_ticker"]
        bars = r["candles"][tick]
        q0, q1 = [quote(bars.get(str(t)), t) for t in (at, at + 60)]
        line = {
            "event": event,
            "decision": iso(at),
            "side": side,
            "signal": sel["trigger"],
        }
        results.append(line)
        entry = direct[str(r["close"])].get("eth|" + str(at))
        exit_book = r.get("direct")
        required_side = (
            ("yes_ask_size", "yes_bid_size")
            if side == "yes"
            else ("yes_bid_size", "yes_ask_size")
        )
        if not (q0 and q1 and entry and exit_book):
            line["status"] = "missing_record"
            continue
        pairs = [(at, entry, required_side[0]), (at + 60, exit_book, required_side[1])]
        if any(
            not 0 <= t - timestamp(item["ts_recv"]) <= 2
            or item[sz] is None
            or item[sz] < 1
            or item["yes_bid"] is None
            or item["yes_ask"] is None
            or not 0 < item["yes_bid"] < item["yes_ask"] < 1
            for t, item, sz in pairs
        ):
            line["status"] = "stale_or_insufficient_depth"
            continue
        sources = [
            [100 * d(x[k]) for k in ("yes_bid", "yes_ask")] for x in (entry, exit_book)
        ]
        line["archive"] = markout(q0, q1, side, event, at, costs)
        line["direct"] = markout(*sources, side, event, at, costs)
        line["status"] = "both_sources"
        line["direct_minus_archive_round_trip"] = round(
            line["direct"]["taker_round_trip_net"]
            - line["archive"]["taker_round_trip_net"],
            6,
        )
    return results


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    branch = BASE / "c2"
    market = load(branch / "markets.json.gz")
    stage = load(branch / "execution.json.gz")
    costs = load(branch / "fees.json")
    rows = []
    for key, v in sorted(stage.items()):
        sel = v["selection"]
        if not sel:
            continue
        close = int(key)
        at = close - 360
        t = sel["ticker"]
        meta = market[key]["eth"]
        assert t == meta["ticker"]
        row = {
            "close": iso(close),
            "decision": iso(at),
            "arrival": iso(at + 60),
            "ticker": t,
            "event": meta["event_ticker"],
            "split": "development" if close < CUT else "holdout",
            "side": sel["side"],
            "signal": sel["trigger"],
            "btc_change": sel["btc_change"],
            "eth_change": sel["eth_change"],
        }
        rows.append(row)
        bars = v["bars"].get(t, {})
        q0, q1 = [quote(bars.get(str(t)), t) for t in (at, at + 60)]
        if q0 is None or q1 is None:
            row["status"] = "missing_decision" if q0 is None else "missing_arrival"
            continue
        out = markout(q0, q1, row["side"], row["event"], at, costs)
        assert abs(out["decision_ask"] - sel["cap"]) < 1e-8
        row.update(status="priceable", **out)
    dump(OUT / "event_ledger.json.gz", rows)
    signals = [r for r in rows if r["signal"]]
    with (OUT / "signals.csv").open("w", newline="") as io:
        writer = csv.DictWriter(
            io, fieldnames=list(dict.fromkeys(k for r in signals for k in r))
        )
        writer.writeheader()
        writer.writerows(signals)
    groups = {}
    for lab in ("development", "holdout", "all"):
        split = [r for r in rows if lab == "all" or r["split"] == lab]
        groups[lab] = {
            name: aggregate(kept)
            for name, kept in [
                ("control", split),
                ("signal", [r for r in split if r["signal"]]),
                ("nontrigger", [r for r in split if not r["signal"]]),
                (
                    "signal_within_cap",
                    [
                        r
                        for r in split
                        if r["signal"] and r.get("within_frozen_cap") is True
                    ],
                ),
                (
                    "signal_over_cap",
                    [
                        r
                        for r in split
                        if r["signal"] and r.get("within_frozen_cap") is False
                    ],
                ),
            ]
        }
    oct_rows = october(costs)
    dump(OUT / "october_event_ledger.json.gz", oct_rows)
    complete = [r for r in oct_rows if r["status"] == "both_sources"]
    o = {
        "count": len(oct_rows),
        "both_sources": len(complete),
        "frozen_signals": sum(r["signal"] for r in oct_rows),
    }
    for arm in ("archive", "direct"):
        o[arm] = aggregate([dict(r[arm], status="priceable") for r in complete])
    errors = [r["direct_minus_archive_round_trip"] for r in complete]
    o["direct_minus_archive_net_min_median_max"] = (
        [min(errors), median(errors), max(errors)] if errors else None
    )
    refs = [branch / f for f in ("execution.json.gz", "markets.json.gz", "fees.json")]
    refs.extend(
        BASE / "c_calibration" / f
        for f in ("source_windows.json.gz", "signal_book_windows.json.gz")
    )
    report = {
        "groups": groups,
        "october": o,
        "input_sha256": {
            str(f.relative_to(BASE)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in refs
        },
        "interpretation": "Descriptive price-only post hoc analysis of frozen directions. An immediate two-sided taker markout uses the observed bid/ask and fees; archive displays lack size.",
    }
    dump(OUT / "summary.json", report)
    print(
        {
            lab: {
                key: (
                    v["complete"],
                    v["mean"].get("midpoint_change"),
                    v["mean"].get("taker_round_trip_net"),
                )
                for key, v in g.items()
            }
            for lab, g in groups.items()
        },
        o["both_sources"],
    )


if __name__ == "__main__":
    main()
