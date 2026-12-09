"""Offline ledger of threshold crossings, displayed opportunities and exchange settlements."""

import argparse
import csv
import time
from collections import Counter
from statistics import median

from research.edge_discovery.rules import fee
from research.edge_search_120.c_public import Public, dump, load, timestamp
from research.edge_search_120.depth_calibration import read_top
from research.edge_search_120.f_live import CACHE, GAMES, OUT

DEADLINE = timestamp("2026-12-08T02:47:29Z")


def acquire():
    x = load(OUT / "observations.json.gz")
    markets = {}
    refs = {}
    if x["selected"]:
        api = Public(CACHE / "requests")
        for r in x["selected"].values():
            m = api.get("/markets/" + r["ticker"], refresh=True)["market"]
            markets[m["ticker"]] = {
                k: m.get(k) for k in ("status", "settlement_ts", "settlement_value_dollars")
            }
        refs = api.refs
    dump(
        OUT / "settlements.json",
        {"available_asof": min(time.time(), DEADLINE), "rows": markets, "requests": refs},
    )


def score():
    v = load(OUT / "observations.json.gz")
    board = load(OUT / "board.json.gz")
    final = load(OUT / "settlements.json")
    player_ranges = {g: {r["player"] for r in rows} for g, rows in board["rows"].items()}
    seen = {g: set() for g in player_ranges}
    lags = []
    source_errors = 0
    for bundle in v["readings"].values():
        for g, s in bundle.items():
            if "points" not in s:
                source_errors += 1
                continue
            seen[g].update(p for p, q in s["points"].items() if q is not None)
            times = [
                timestamp(p["wallclock"]) for p in s.get("recent_scoring_plays", []) if p.get("wallclock")
            ]
            if times:
                lags.append(s["received"] - max(times))
    rows = []
    for item in v["opportunities"]:
        f = {k: w for k, w in item.items() if k not in ("book", "arrival_book", "arrival_score")}
        rows.append(f)
        if "book" in item:
            q = read_top(item["book"])
            f.update(
                decision_book_received=item["book"]["received"],
                yes_bid=q["yes_bid"],
                yes_ask=q["yes_ask"],
                yes_ask_size=q["yes_ask_size"],
            )
        if "arrival_book" not in item:
            continue
        q = read_top(item["arrival_book"])
        f.update(
            execution_ask=q["yes_ask"],
            execution_size=q["yes_ask_size"],
            arrival_received=item["arrival_book"]["received"],
        )
        m = final["rows"].get(item["ticker"], {})
        if not item.get("arrival_displayed"):
            f["simulated_net"] = 0.0
            continue
        if (
            not m.get("settlement_ts")
            or timestamp(m["settlement_ts"]) > final["available_asof"]
            or m.get("settlement_value_dollars") is None
        ):
            continue
        price = q["yes_ask"]
        cost = price + fee(board["fees"], item["event"], item["arrival_book"]["received"], price, False)
        f.update(
            cost=cost,
            payout=100 * float(m["settlement_value_dollars"]),
            simulated_net=100 * float(m["settlement_value_dollars"]) - cost,
        )
    with (OUT / "opportunities.csv").open("w", newline="") as fp:
        w = csv.DictWriter(
            fp, fieldnames=sorted({k for r in rows for k in r} | {"event", "ticker", "status"})
        )
        w.writeheader()
        w.writerows(rows)
    summary = {
        "games": len(GAMES),
        "snapshots": len(v["readings"]),
        "source_errors": source_errors,
        "listed_strikes": sum(map(len, board["rows"].values())),
        "athletes_listed": sum(map(len, player_ranges.values())),
        "athletes_observed_in_box": sum(len(seen[g] & p) for g, p in player_ranges.items()),
        "eligible_crossings": len(rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "selected_games": len(v["selected"]),
        "displayable_at_arrival": sum(bool(r.get("arrival_displayed")) for r in rows),
        "displayed_and_settled": sum(
            r.get("arrival_displayed") is True and "simulated_net" in r for r in rows
        ),
        "two_sided_asks": sum(r.get("yes_ask") is not None and r.get("yes_bid") is not None for r in rows),
        "last_scoring_play_age_median_s": median(lags) if lags else None,
    }
    dump(OUT / "metrics.json", summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--acquire", action="store_true")
    a = p.parse_args()
    if a.acquire:
        acquire()
    score()
