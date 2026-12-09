"""Check pinned source identity, dated public response digests, and single-ticker vs batch minute bars."""

import argparse
import gzip
import hashlib
from collections import Counter

from research.edge_search_120.a_catalog import Reader
from research.edge_search_120.a_source import compact_bar, load, save, stamp
from research.next_edges.nba_threes_history import OUT, PROTOCOL, build
from research.next_edges.nba_threes_quotes import CACHE


def single_checks():
    plans, markets = build()
    eligible = sorted(
        (g for g in plans.values() if g["pairs"]), key=lambda g: g["game"]
    )
    api = Reader(CACHE)
    try:
        cut = api.get("/historical/cutoff", refresh=True)
        checks = {}
        for game in eligible[:6]:
            for arm in ("points", "threes"):
                ticker = min(p[arm] for p in game["pairs"])
                s = ticker.split("-")[0]
                prefix = (
                    "/historical"
                    if stamp(markets[ticker]["settlement_ts"])
                    < stamp(cut["market_settled_ts"])
                    else f"/series/{s}"
                )
                rows = api.get(
                    f"{prefix}/markets/{ticker}/candlesticks",
                    start_ts=game["decision"] - 60,
                    end_ts=game["arrival"],
                    period_interval=1,
                )["candlesticks"]
                checks[ticker] = {
                    "game": game["game"],
                    "bars": sorted(
                        compact_bar(b)
                        for b in rows
                        if b["end_period_ts"] in (game["decision"], game["arrival"])
                    ),
                }
        save(OUT / "single-checks.json.gz", checks)
        save(
            OUT / "single-checks-requests.json.gz", {"cutoff": cut, "requests": api.log}
        )
    finally:
        api.close()


def verify():
    plans, _ = build()
    assert plans == load(OUT / "plan.json.gz")
    batches = load(OUT / "bars.json.gz")
    for suffix, g in plans.items():
        required = {p[leg] for p in g["pairs"] for leg in ("points", "threes")}
        assert required == set(batches[suffix]), suffix
    audit = load(OUT / "quote-audit/summary.json")["primary"]
    summary = load(OUT / "summary.json")
    # This independent reconstruction excludes both Q3 source conflicts and
    # contracts first opened at the decision boundary.
    assert audit["rows"] == summary["structural_pairs"]
    assert audit["active_two_sided"]["picks_at_decision"] == summary["games_selected"]
    assert (
        audit["active_two_sided"]["same_selected_repeat"]
        == summary["economics"]["quote_only"]["n"]
    )
    checks = load(OUT / "single-checks.json.gz")
    assert all(chk["bars"] == batches[chk["game"]][t] for t, chk in checks.items())
    count = Counter()
    for f in OUT.glob("*-requests.json.gz"):
        r = load(f)
        for k, v in r["requests"].items():
            raw = gzip.decompress((CACHE / (k + ".json.gz")).read_bytes())
            assert hashlib.sha256(raw).hexdigest() == v["sha256"], v
        count[f.name] = len(r["requests"])
    print(
        "Protocol",
        PROTOCOL,
        "all points/threes ticker windows accounted for; single-ticker checks",
        len(checks),
        "request replays",
        dict(count),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["single", "verify"])
    if p.parse_args().action == "single":
        single_checks()
    else:
        verify()
