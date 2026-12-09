"""Execution bounds on the catalog strikes, without imputing a seat signal."""

import json
from decimal import Decimal
from statistics import median

from research.api_cost import fetch, timestamp
from research.daily_fuel_tsa import CAP, rounded_fee, window_trades

from .common import ROOT, write


def replay():
    tape_cutoff = timestamp(fetch(None, "/historical/cutoff", {})["trades_created_ts"])
    parents = json.loads(
        (ROOT / "data/processed/daily-fuel-tsa/ledger.json").read_text()
    )
    rows = []
    for r in parents:
        if r["rule"] != "TSA adjusted":
            continue
        tape = window_trades(None, r["ticker"], r["at"], r["end"], tape_cutoff)
        assert len(tape) == r["trades"]
        row = {
            "day": r["day"],
            "ticker": r["ticker"],
            "parent_side": r["side"],
            "parent_net": r["pnl"],
            "break_even_capacity_ratio": r["strike"] / r["forecast"],
            "seat_snapshot": None,
        }
        for side, aggressor in (("yes", "no"), ("no", "yes")):
            fill = next(
                (
                    t
                    for t in tape
                    if (t.get("taker_outcome_side") or t.get("taker_side")) == aggressor
                    and Decimal(t[side + "_price_dollars"]) * 100 < CAP
                ),
                None,
            )
            won = (side == r["side"]) == r["won"]
            row[side] = {
                "fill": fill["trade_id"] if fill else None,
                "cash": (100 * won - CAP - rounded_fee(CAP)) if fill else 0,
            }
        assert row[row["parent_side"]]["cash"] == r["pnl"]
        rows.append(row)
    write("tsa-execution.json", rows)
    for subset in [rows, [r for r in rows if r["day"] >= "2026-11-01"]]:
        print(
            len(subset),
            sum(r["yes"]["fill"] is None and r["no"]["fill"] is None for r in subset),
            sum(r["parent_net"] for r in subset),
            sum(max(r["yes"]["cash"], r["no"]["cash"]) for r in subset),
            median(abs(r["break_even_capacity_ratio"] - 1) * 100 for r in subset),
        )


if __name__ == "__main__":
    replay()
