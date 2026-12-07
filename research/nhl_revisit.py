"""Repeat the frozen NHL rule on disjoint regular-season dates. Public GETs only."""
import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sys

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import save
from research.game_edges import (DIGEST, LEDGER, PERIODS, PROTOCOL, cached_url, cash, collect,
                                 depth_checks, lift, paced_client, summary)

STUDY = "2026-12-02-nhl-revisit"
PLAN = ROOT / f"research/{STUDY}-protocol.md"
PLAN_HASH = "d72feda8f6dfa78ed30334daf9f941fae7ee2adf11591e0d7ea0bfabd0c79b92"
EVIDENCE = ROOT / f"research/results/{STUDY}.json"
OUT = ROOT / f"data/processed/{STUDY}"
BASE = "https://external-api.kalshi.com/trade-api/v2"
BLOCKS = {
    "autumn_2025": (date(2025, 10, 7), date(2025, 12, 31)),
    "spring_2026": (date(2026, 4, 1), date(2026, 4, 17)),
    "autumn_2026": (date(2026, 9, 29), date(2026, 10, 19)),
    "december_1": (date(2026, 12, 1), date(2026, 12, 1)),
}


def listing_pages(client, path, key, **params):
    # Freeze both tiers on the same retrieval as the cutoff, independent of older series listings.
    seen = set()
    while True:
        url = str(httpx.URL(BASE + path, params=params))
        cache = f"{STUDY}/listing-{sha256(url.encode()).hexdigest()}.json"
        page = cached_url(client, cache, url)
        yield from page[key]
        cursor = page.get("cursor")
        if not cursor:
            return
        if cursor in seen:
            raise ValueError("Repeated listing cursor")
        seen.add(cursor)
        params["cursor"] = cursor


def build():
    with paced_client() as client:
        cutoffs = cached_url(client, f"{STUDY}/cutoffs.json", BASE + "/historical/cutoff")
        blocks = {}
        for key, bounds in BLOCKS.items():
            rows, audit = collect(client, key, "nhl", cutoffs, bounds=bounds, listing_pages=listing_pages)
            depth_checks(rows)
            blocks[key] = dict(coverage=dict(audit), games=rows)
    save(EVIDENCE, dict(original_protocol=DIGEST, revisit_protocol=PLAN_HASH, cutoff=cutoffs, blocks=blocks))


def all_quotes(rows, arm):
    cost = proceeds = 0
    count = 0
    for r in rows:
        if arm not in r:
            continue
        order = r[arm]
        count += 1
        cost += cash(order["cap"], True, grid=1)
        proceeds += r["yes_cash"] if order["side"] == "yes" else 100 - r["yes_cash"]
    return dict(quotes=count, cost=cost, proceeds=proceeds, lift=lift(cost, proceeds),
                net_signal=(proceeds-cost)/len(rows) if rows else None)


def days(blocks):
    return sum((end-begin).days+1 for begin, end in blocks)


def results():
    data = json.loads(EVIDENCE.read_text())
    assert data["revisit_protocol"] == PLAN_HASH and data["original_protocol"] == DIGEST
    original = []
    for line in LEDGER.read_text().splitlines():
        r = json.loads(line)
        if r["sport"] == "nhl" and "game" in r:
            original.append(r["game"])

    all_blocks = data["blocks"]
    added = [r for block in all_blocks.values() for r in block["games"]]
    for key, (begin, end) in BLOCKS.items():
        assert all(str(begin) <= r["day"] <= str(end) for r in all_blocks[key]["games"])
    previous_days, added_days = days(PERIODS.values()), days(BLOCKS.values())
    groups = {k: (all_blocks[k]["games"], days([b])) for k, b in BLOCKS.items()}
    groups.update(original=(original, previous_days), replication=(added, added_days),
                  combined=(original+added, previous_days+added_days))
    reports = {}
    for key, (rows, n_days) in groups.items():
        output = summary(rows, key, calendar_days=n_days)
        output.update(calendar_days=n_days, all_quotes=all_quotes(rows, "candidate"),
                      favorite_all_quotes=all_quotes(rows, "favorite"))
        reports[key] = output
    rep = reports["replication"]
    rep["drop_criterion_met"] = bool(rep["candidate"]["fills"] >= 12 and rep["stressed"]["lift"] <= 0
                                     and rep["delta_signal"] <= 0)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "report"])
    args = parser.parse_args()
    if sha256(PLAN.read_bytes()).hexdigest() != PLAN_HASH or sha256(PROTOCOL.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Frozen protocol changed")
    if args.action == "build":
        build()
    reports = results()
    save(OUT / "summary.json", reports)
    for key, r in reports.items():
        print(key, r["signals"], r["candidate"], "paired cents/signal", r["delta_signal"])


if __name__ == "__main__":
    main()
