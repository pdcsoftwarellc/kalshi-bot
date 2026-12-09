"""Audit stratified recent soccer quotes against Kalshi's separate single-market endpoint."""

import argparse
import hashlib
from collections import defaultdict

from research.edge_search_120.c_public import Public, dump, load, timestamp
from research.edge_search_120.d_data import DATA, OUT
from research.edge_search_120.d_quotes import link_fixtures, summarize


def acquire():
    inv = load(OUT / "inventory.json.gz")
    ms = inv["markets"]
    fixtures = load(OUT / "fixtures.json.gz")["divisions"]
    joined, _ = link_fixtures(fixtures, ms)
    api = Public(DATA / "requests")
    buckets = defaultdict(list)
    for e, f in joined.items():
        m = ms[e]
        settle = m.get("settlement_ts")
        if not settle or timestamp(settle) < timestamp(api.cut["market_settled_ts"]):
            continue
        month = f["date"][:7]
        for rule, delta in (("D1", -1800), ("D2", 300)):
            at = int(f["dt"]) + delta
            if not timestamp(m["open_time"]) <= at < at + 75 < timestamp(m["close_time"]):
                continue
            buckets[(e.split("-")[0], month, rule)].append((e, at))
    evidence = {}
    for (s, month, rule), events in sorted(buckets.items()):
        e, at = min(events, key=lambda pair: hashlib.sha256((str(pair) + "1208").encode()).digest())
        t = ms[e]["ticker"]
        raw = api.get(
            f"/series/{s}/markets/{t}/candlesticks", start_ts=at - 60, end_ts=at + 60, period_interval=1
        )
        evidence[t + "|" + str(at)] = {
            str(x["end_period_ts"]): summarize(x)
            for x in raw["candlesticks"]
            if x["end_period_ts"] in (at, at + 60)
        }
    dump(
        OUT / "independent_quote_check.json.gz",
        {"checks": evidence, "requests": api.refs, "cutoff": api.cut},
    )


def audit():
    evidence = load(OUT / "independent_quote_check.json.gz")["checks"]
    base = load(OUT / "quotes.json.gz")["rows"]
    differences = {
        k: {"single": bars, "batch": base.get(k, {})}
        for k, bars in evidence.items()
        if bars != base.get(k, {}).get("bars")
    }
    dump(
        OUT / "quote_verification.json", {"stratified_windows": len(evidence), "disagreements": differences}
    )
    print("separate-endpoint windows", len(evidence), "differences", len(differences))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--acquire", action="store_true")
    a = p.parse_args()
    if a.acquire:
        acquire()
    audit()
