"""Replay the three frozen tennis facts and their November-fitted price rules."""
from collections import defaultdict
from decimal import Decimal

import numpy as np

from research.additional_fact_backtest import main
from research.tennis_fact_coverage import OUT as SOURCE
from research.three_signal_backtest import ARMS, RESULTS, SPLIT, cash_stats, date_ranges, dump, filled, read

OUT = RESULTS / "2026-12-09-tennis-fact-backtest"
SOURCE_HASH = "33265171839e9d54094461a99678dd41f989d4656517c083ba4cf969d5e2bfbd"


def favorite_comparison(rows):
    paired = []
    for row in rows:
        if any("cost" not in row[a] for a in ARMS):
            continue
        mid_sums = [sum(Decimal(row[a]["quote"][k]) for k in ("yes_bid_dollars", "yes_ask_dollars")) for a in ARMS]
        if mid_sums[0] == mid_sums[1]:
            continue
        favorite = ARMS[int(mid_sums[1] > mid_sums[0])]
        paired.append((row, favorite))
    closed = [(r, f) for r, f in paired if all(r[a]["status"] != "pending" for a in ARMS)]
    result = dict(paired_quotes=len(paired), settled_opportunities=len(closed))
    for arm in (*ARMS, "favorite"):
        dated = [(r["date"], r[f if arm == "favorite" else arm]) for r, f in closed]
        result[arm] = cash_stats([leg for _, leg in dated if filled(leg, True)], len(closed))
        result[arm]["periods"] = {}
        for name, early in (("november", True), ("december", False)):
            legs = [leg for date, leg in dated if (date < SPLIT) == early]
            result[arm]["periods"][name] = cash_stats([leg for leg in legs if filled(leg, True)], len(legs))
    for arm in ARMS:
        daily = defaultdict(lambda: np.zeros(4))
        for r, f in closed:
            a, b = [r[k]["net"] if filled(r[k], True) else 0 for k in (arm, f)]
            daily[r["date"]] += [1, a, b, a-b]
        result[arm]["same_as_favorite"] = sum(f == arm for _, f in closed)
        result[arm]["minus_favorite_net_usd"] = (sum(v[3] for v in daily.values()))/10000
        result[arm]["minus_favorite_95pct_cents_per_opportunity"] = (
            date_ranges(daily)["selected_minus_opposite"]["95pct"] if daily else None)
    return result


if __name__ == "__main__":
    main(SOURCE, SOURCE_HASH, OUT)
    by_fact = defaultdict(list)
    for row in read(OUT/"events.json")["rows"]:
        by_fact[row["kind"]].append(row)
    dump(OUT/"favorite-comparison.json", {k: favorite_comparison(v) for k, v in by_fact.items()})
