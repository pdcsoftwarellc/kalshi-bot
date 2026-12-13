"""Replay the three additional facts and test a November-fitted adjustment on December games."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime

import numpy as np
from scipy.optimize import brentq
from scipy.special import expit, logit

from research.additional_fact_coverage import CENTRAL, OUT as SOURCE
from research.three_signal_backtest import (
    ARMS, ROOT, RESULTS, SPLIT, cash_stats, collect, date_ranges, dt, dump, filled, read, report_metrics, sha,
)

OUT = RESULTS/"2026-12-09-additional-fact-backtest"
CACHE = ROOT/"data/raw/additional-fact-coverage-20261209"
SOURCE_HASH = "3b1bf616157e5b5a3954e9bf76d6a02940f0c612e099c23b70b6587fce82bb62"
BOUNDARY = datetime.fromisoformat(SPLIT).replace(tzinfo=CENTRAL).timestamp()


def midpoint(row):
    mids = []
    for arm in ARMS:
        q = row[arm]["quote"]
        mids.append((float(q["yes_bid_dollars"]) + float(q["yes_ask_dollars"])) / 2)
    return (mids[0] + 1 - mids[1]) / 2


def training_offset(rows):
    training = [r for r in rows if r["signal_ts"] < BOUNDARY and all(
        r[a]["status"] == "settled" and dt(r[a]["settled_at"]) < BOUNDARY for a in ARMS)]
    odds = logit([midpoint(r) for r in training])
    outcomes = np.array([r["selected"]["payout"]/10000 for r in training])
    def score(adjustment):
        return (outcomes - expit(odds + adjustment)).sum() - adjustment
    n = len(training)
    return n, float(brentq(score, -n-1, n+1))


def choose(row, adjustment):
    # Cost is set when a sized, in-hours quote is available, including on unsettled entries.
    if any("cost" not in row[a] for a in ARMS):
        return None
    p = float(expit(logit(midpoint(row)) + adjustment))
    edge = [v-row[a]["cost"]/10000 for v, a in zip((p, 1-p), ARMS)]
    if max(edge) <= 1e-12:
        return None
    return ARMS[int(edge[1] > edge[0])]


def evaluate(rows, offset):
    decisions = []
    for r in rows:
        if r["signal_ts"] < BOUNDARY:
            continue
        picked = {key: choose(r, delta) for key, delta in (("adjusted", offset), ("unadjusted", 0))}
        decisions.append(dict(event=r["event"], date=r["date"], **picked))
    by_event = {r["event"]: r for r in rows}
    results = {}
    for name in ("adjusted", "unadjusted"):
        picked = [by_event[d["event"]][d[name]] for d in decisions if d[name]]
        pending = sum(a["status"] == "pending" for a in picked)
        realized = len(decisions)-pending
        results[name] = dict(eligible=len(decisions), chosen=len(picked), pending=pending,
                             sides=dict(Counter(d[name] for d in decisions if d[name])),
                             quote=cash_stats([a for a in picked if filled(a, False)], realized),
                             tape=cash_stats([a for a in picked if filled(a, True)], realized))
    daily = defaultdict(lambda: np.zeros(4))
    for d in decisions:
        legs = [by_event[d["event"]][d[k]] if d[k] else None for k in ("adjusted", "unadjusted")]
        if any(a and a["status"] == "pending" for a in legs):
            continue
        a, b = [leg["net"] if leg and filled(leg, True) else 0 for leg in legs]
        daily[d["date"]] += [1, a, b, a-b]
    intervals = date_ranges(daily)
    results["paired_intervals_cents_per_game"] = dict(adjusted=intervals["selected"]["95pct"],
        unadjusted=intervals["opposite"]["95pct"], adjusted_minus_unadjusted=intervals["selected_minus_opposite"]["95pct"])
    results["decisions"] = decisions
    return results


def price_tests(source, source_hash, output):
    data = read(output/"events.json")
    assert data["source_sha256"] == sha(source) == source_hash
    by_sport = defaultdict(list)
    for row in data["rows"]:
        by_sport[row["kind"]].append(row)
    models = {}
    for kind, rows in by_sport.items():
        n, offset = training_offset(rows)
        models[kind] = dict(november_priced_training_pairs=n, log_odds_offset=offset, **evaluate(rows, offset))
        print(kind, "November training pairs", n, "offset", round(offset, 4))
        for method in ("adjusted", "unadjusted"):
            result = models[kind][method]
            print(method, result["sides"], result["tape"]["entries"], result["tape"]["net_usd"], result["tape"]["roi_pct"])
    dump(output/"december-price-test.json", models)


def main(source=SOURCE, source_hash=SOURCE_HASH, output=OUT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="Rebuild the public-trade and settlement joins")
    if parser.parse_args().collect:
        collect(source, source_hash, output, CACHE)
    report_metrics(source, source_hash, output)
    price_tests(source, source_hash, output)


if __name__ == "__main__":
    main()
