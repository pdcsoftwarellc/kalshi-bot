"""Offline paired execution-cost replay for standard and precise NBA total boards."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

from research.edge_forward.nba_rules import taker_fee
from research.next_edges.claims_coverage import (
    atomic,
    digest,
    minute,
    number,
    read,
    save,
)

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/nba-total-routing"
BOARDS = ("standard", "precise")


def cost(market, fees, at, ask):
    if ask is None or not 0 < ask < 100:
        return None
    rate = number(taker_fee(fees, market, at, ask))
    return ask + rate if rate is not None else None


def route(game, s, quotes, fees):
    row = {
        "game": game,
        "date": datetime.strptime(game[:7], "%y%b%d").date().isoformat(),
        "matched": s["status"] == "matched",
        "selection_status": s["status"],
        "decision_ts": s["decision_ts"],
        "arrival_ts": s["arrival_ts"],
        "quote_pair": False,
        "decision_pair": False,
        "arrival_pair": False,
        "all_active": False,
        "route": None,
        "savings": None,
        "stressed_savings": None,
    }
    costs = {}
    for board in BOARDS:
        market = s.get(board)
        if not market:
            row[board] = None
            continue
        ticker = market["ticker"]
        q = quotes.get(ticker)
        if not q:
            if row["matched"]:
                raise ValueError(f"Missing acquisition record for {ticker}")
            row[board] = {"ticker": ticker}
            continue
        if q["decision_ts"] != s["decision_ts"] or q["arrival_ts"] != s["arrival_ts"]:
            raise ValueError("Mismatched quote clocks")
        b = {
            "ticker": ticker,
            "threshold": market["floor_strike"],
            "fee_verified": fees.get("event_fee_evidence", {})
            .get(market["event_ticker"], {})
            .get("verified"),
        }
        for clock, k in (("decision", "decision_ts"), ("arrival", "arrival_ts")):
            bar = q.get(clock + "_bar")
            if bar is not None and int(bar["end_period_ts"]) != s[k]:
                raise ValueError("Candle is outside the frozen minute")
            v = minute(bar)
            b[clock] = v
            b[clock + "_response_status"] = q.get(clock + "_status")
            ask = number(v.get("ask_cents"))
            c = cost(market, fees, s[k], ask) if v["two_sided"] else None
            b[clock + "_cost_cents"] = float(c) if c is not None else None
            costs[board, clock] = c
            if clock == "arrival" and c is not None:
                costs[board, "stressed"] = cost(market, fees, s[k], ask + 1)
        row[board] = b
    if not row["matched"]:
        return row
    for name in ("decision", "arrival"):
        row[name + "_pair"] = all(row[b][name]["two_sided"] for b in BOARDS)
    row["quote_pair"] = row["decision_pair"] and row["arrival_pair"]
    row["fee_verified"] = all(row[b]["fee_verified"] is True for b in BOARDS)
    row["all_active"] = row["quote_pair"] and all(
        row[b][k]["active"] for b in BOARDS for k in ("decision", "arrival")
    )
    if row["decision_pair"] and all(costs[b, "decision"] is not None for b in BOARDS):
        row["route"] = (
            "precise"
            if costs["precise", "decision"] < costs["standard", "decision"]
            else "standard"
        )
    if (
        row["quote_pair"]
        and row["route"]
        and all(costs[b, "arrival"] is not None for b in BOARDS)
    ):
        selected = row["route"]
        baseline = costs["standard", "arrival"]
        val = baseline - costs[selected, "arrival"]
        row["savings"] = float(val)
        row["router_cost_cents"] = float(costs[selected, "arrival"])
        row["regular_cost_cents"] = float(baseline)
        row["decision_switch_advantage_cents"] = float(
            costs["standard", "decision"] - costs[selected, "decision"]
        )
        stress = costs[selected, "stressed"] if selected == "precise" else baseline
        row["stressed_savings"] = (
            float(baseline - stress) if stress is not None else None
        )
    return row


def sample(rows):
    dates = defaultdict(list)
    for r in rows:
        dates[r["date"]].append(r)
    o = {"games": len(rows), "dates": len(dates)}
    if not rows:
        return o
    savings = np.array([r["savings"] for r in rows])
    groups = list(dates.values())
    totals = np.asarray([sum(x["savings"] for x in day) for day in groups])
    counts = np.asarray([len(day) for day in groups])
    picks = np.random.default_rng(1208).integers(
        0, len(groups), size=(10000, len(groups))
    )
    boot = totals[picks].sum(axis=1) / counts[picks].sum(axis=1)
    switches = [r for r in rows if r["route"] == "precise"]
    best = max(rows, key=lambda r: r["savings"])
    o.update(
        savings_cents_per_game=float(savings.mean()),
        gross_savings_cents=float(savings.sum()),
        average_router_cost_cents=float(
            np.mean([r["router_cost_cents"] for r in rows])
        ),
        average_control_cost_cents=float(
            np.mean([r["regular_cost_cents"] for r in rows])
        ),
        date_interval_97p5=np.quantile(boot, [0.0125, 0.9875]).tolist()
        if len(groups) > 1
        else None,
        switched=len(switches),
        switch_savings_positive=sum(r["savings"] > 0 for r in switches),
        switch_savings_zero=sum(r["savings"] == 0 for r in switches),
        switch_reversed=sum(r["savings"] < 0 for r in switches),
        stressed_savings_cents_per_game=float(
            np.mean([r["stressed_savings"] for r in rows])
        )
        if all(r["stressed_savings"] is not None for r in rows)
        else None,
        removed_best_game=best["game"],
        ex_best_cents_per_game=float(
            np.mean([r["savings"] for r in rows if r is not best])
        )
        if len(rows) > 1
        else None,
    )
    return o


def run(out):
    reg = read(out / "registration.json")
    if digest((out / "protocol.md").read_bytes()) != reg["protocol_sha256"]:
        raise ValueError("Protocol mismatch")
    selection = read(out / "selection.json")
    if set(selection) != set(reg["games"]) or len(reg["games"]) != 170:
        raise ValueError("Universe mismatch")
    q = read(out / "quote-inputs.json.gz")
    fees = read(out / "fees.json")
    acq = read(out / "quote-acquisition.json")
    if acq["selection_sha256"] != digest((out / "selection.json").read_bytes()):
        raise ValueError("Quotes do not refer to the frozen ticker selection")
    expected = {
        s[b]["ticker"]
        for s in selection.values()
        if s["status"] == "matched"
        for b in BOARDS
    }
    if set(q) != expected:
        raise ValueError("Quote universe differs from the matched game tickers")
    games = sorted(selection, key=lambda g: (datetime.strptime(g[:7], "%y%b%d"), g))
    rows = [route(g, selection[g], q, fees) for g in games]
    co = [r for r in rows if r["savings"] is not None]
    gaps = [
        r["precise"]["decision"]["ask_cents"] - r["standard"]["decision"]["ask_cents"]
        for r in rows
        if r["decision_pair"]
    ]
    switches = [r for r in rows if r.get("route") == "precise"]
    result = {
        "all_games": len(rows),
        "dates": len({r["date"] for r in rows}),
        "selection_statuses": dict(Counter(r["selection_status"] for r in rows)),
        "matched_games": sum(r["matched"] for r in rows),
        "standard_ask_strictly_cheaper_decisions": sum(g > 0 for g in gaps),
        "median_precise_minus_standard_ask_cents": float(np.median(gaps))
        if gaps
        else None,
        "decision_pairs": sum(r["decision_pair"] for r in rows),
        "arrival_pairs": sum(r["arrival_pair"] for r in rows),
        "all_four_quotes": sum(r["quote_pair"] for r in rows),
        "all_four_active": sum(r["all_active"] for r in rows),
        "board_coverage": {
            board: {
                clock: sum(
                    bool((r.get(board) or {}).get(clock, {}).get("two_sided"))
                    for r in rows
                )
                for clock in ("decision", "arrival")
            }
            for board in BOARDS
        },
        "decision_switches_observed": len(switches),
        "decision_switches_without_complete_arrival": sum(
            r["savings"] is None for r in switches
        ),
        "comparable": sample(co),
        "activity_subset": sample([r for r in co if r["all_active"]]),
        "verified_fee_subset": sample([r for r in co if r["fee_verified"]]),
    }
    save(out / "event-ledger.json", rows)
    save(out / "summary.json", result)
    return result


def report(s):
    co = s["comparable"]
    n = co["games"]
    text = [
        "# NBA full-game total routing",
        f"The standard and precise boards had matching event IDs for {s['all_games']} games over {s['dates']} dates. At the registered noon Eastern checkpoint, {s['matched_games']} selected contracts had matching rules, strike and cash notional. {s['decision_pairs']} games had two valid decision quotes, {s['arrival_pairs']} had two arrival quotes, and {s['all_four_quotes']} had all four quotes. {s['all_four_active']} showed positive volume or a bid/ask move in each of the four minutes.",
        "The fixed purchase is YES at the lower median of the standard board's distinct open thresholds. At noon the router chooses the cheaper fee-inclusive ask and keeps that choice for the 12:01 arrival. Ties use the standard board. The control always uses the standard board for the identical purchase. One game can contribute one observation. Spot quotes from December 8 are outside this archive.",
    ]
    if n:

        def fmt(x):
            return "unknown" if x is None else f"{x:+.2f}¢"

        text.append(
            f"Mean savings per comparable game were **{fmt(co['savings_cents_per_game'])}** over {n} games. Total modeled savings were {fmt(co['gross_savings_cents'])}. The route switched {co['switched']} times on those games. The alternative was still cheaper after 60 seconds in {co['switch_savings_positive']}, tied in {co['switch_savings_zero']} and more expensive in {co['switch_reversed']}."
        )
        if s["decision_switches_observed"] == 0:
            text.insert(
                1,
                f"**Drop the registered noon routing rule.** The standard board posted a lower YES ask in {s['standard_ask_strictly_cheaper_decisions']} of {s['decision_pairs']} observable decisions. The median price difference was {s['median_precise_minus_standard_ask_cents']:g}¢. Under the series fees the router always chose standard. The earlier December 8 live example at a different strike and time was outside this test.",
            )
        if co["date_interval_97p5"]:
            lo, hi = co["date_interval_97p5"]
            text.append(
                f"The descriptive 97.5% date-clustered interval was {fmt(lo)} to {fmt(hi)}. Average savings after charging a further cent to switched purchases were {fmt(co['stressed_savings_cents_per_game'])}. Removing the largest saving gave {fmt(co['ex_best_cents_per_game'])} per remaining comparable game."
            )
    else:
        text.append(
            "No complete, fee-priceable comparison was available. Mean savings, uncertainty and execution sensitivities are unknown."
        )
    if n < s["all_games"]:
        text.append(
            f"Cost improvement per eligible game remains unknown across the full {s['all_games']}-game cohort. A missing candle cannot establish the available offer, size or a zero-cost improvement. Among priced comparisons, {s['verified_fee_subset']['games']} had dated event metadata supporting the fee on both boards. Other estimates assume the series fee applied. The public fee-changes endpoint returns pending changes only."
        )
    text.extend(
        [
            "This route comparison measures purchase cost. A historical one-minute candle cannot establish display size or priority. The missing execution evidence is a one-contract offer captured on both tickers at the decision and again after 60 seconds.",
            "[Registered rule](protocol.md) · [Selections](selection.json) · [Event ledger](event-ledger.json) · [Minute candles](quote-inputs.json.gz) · [Fee evidence](fees.json) · [Summary](summary.json)",
            "Replay offline from the main checkout with `.venv/bin/python -m research.next_edges.nba_total_routing`.",
        ]
    )
    return "\n\n".join(text) + "\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT)
    out = p.parse_args().out
    summary = run(out)
    atomic(out / "report.md", report(summary).encode())
    print(summary)
