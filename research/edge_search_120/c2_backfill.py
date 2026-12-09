"""Inventory and backfill the frozen cross-asset quote-response comparison."""

import argparse
from collections import Counter
from pathlib import Path

from research.edge_discovery.rules import quote
from research.edge_search_120.c1_backfill import (
    START,
    candles,
    compact,
    fees,
    iso,
    markets,
    trades,
)
from research.edge_search_120.c_public import ASOF, ROOT, Public, dump, load, timestamp

OUT = ROOT / "research/results/edge-search-120/c2"


def inventory(api):
    OUT.mkdir(exist_ok=True, parents=True)
    dates = []
    universe = {}
    for start in range(START, int(ASOF), 86400):
        end = min(start + 86399, int(ASOF))
        matched = {}
        for s in ("KXBTC15M", "KXETH15M"):
            listed = markets(api, s, start - 901, end)
            matched[s] = {int(timestamp(m["close_time"])): m for m in listed}
        dates.append(
            {
                "date": iso(start)[:10],
                "btc_quarters": len(matched["KXBTC15M"]),
                "eth_quarters": len(matched["KXETH15M"]),
            }
        )
        for t in range(start + 1800, end + 1, 3600):
            row = {"close": t, "eligible": False}
            btc = matched["KXBTC15M"].get(t)
            eth = matched["KXETH15M"].get(t)
            if not (btc and eth):
                row["status"] = "missing_market_family"
            elif not all(
                timestamp(m["open_time"]) == t - 900
                and m.get("market_type") == "binary"
                and m.get("strike_type") == "greater_or_equal"
                and "at least" in m["rules_primary"]
                and "sixty seconds of CF Benchmarks" in m["rules_primary"]
                and "60 RTI prices" in m["rules_secondary"]
                and "rounded to the nearest 2 decimal" in m["rules_secondary"]
                for m in [btc, eth]
            ):
                row["status"] = "rules_or_open_changed"
            else:
                row.update(
                    status="metadata_ready",
                    eligible=True,
                    btc=compact(btc),
                    eth=compact(eth),
                )
            universe[str(t)] = row
    dump(OUT / "markets.json.gz", universe)
    dump(
        OUT / "coverage.json",
        {
            "dates": dates,
            "as_of": iso(ASOF),
            "cutoffs": api.cut,
            "selection": Counter(x["status"] for x in universe.values()),
            "requests": api.refs,
        },
    )


def select(row, bars):
    at = row["close"] - 360
    quotes = [
        [quote(bars.get(row[s]["ticker"], {}).get(str(t)), t) for t in [at - 60, at]]
        for s in ["btc", "eth"]
    ]
    if not all(q for pair in quotes for q in pair):
        return None, "missing_decision_quote"
    if max(q[1] - q[0] for pair in quotes for q in pair) > 6:
        return None, "spread_outside"
    mids = [[sum(q) / 2 for q in pair] for pair in quotes]
    if not all(25 <= pair[0] <= 75 for pair in mids):
        return None, "initial_price_outside"
    db, de = [round(y - x, 6) for x, y in mids]
    if not db:
        return None, "no_btc_change"
    side = "yes" if db > 0 else "no"
    response = de if db > 0 else -de
    cap = quotes[1][1][1] if side == "yes" else 100 - quotes[1][1][0]
    return {
        "ticker": row["eth"]["ticker"],
        "role": "eth",
        "side": side,
        "cap": cap,
        "btc_change": db,
        "eth_change": de,
        "trigger": abs(db) >= 8 and response <= 2,
    }, "selected"


def acquire(api):
    univ = load(OUT / "markets.json.gz")
    data = {}
    costs = fees(api, ["KXBTC15M", "KXETH15M"])
    for key, row in sorted(univ.items()):
        if not row["eligible"]:
            continue
        at = int(key) - 360
        arrival = at + 60
        bars = candles(api, [row["btc"], row["eth"]], at - 60, arrival)
        selection, reason = select(row, bars)
        staged = {"bars": bars, "selection": selection, "status": reason}
        if selection:
            q = quote(bars.get(selection["ticker"], {}).get(str(arrival)), arrival)
            if (
                q
                and (q[1] if selection["side"] == "yes" else 100 - q[0])
                <= selection["cap"]
            ):
                staged["trades"] = trades(
                    api, selection["ticker"], arrival, arrival + 15
                )
        data[key] = staged
        if len(data) % 100 == 0:
            print("C2 execution windows", len(data), flush=True)
    dump(OUT / "execution.json.gz", data)
    dump(OUT / "fees.json", costs)
    dump(OUT / "execution_requests.json.gz", api.refs)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["inventory", "acquire", "both"])
    p.add_argument(
        "--out-dir",
        type=Path,
        default=OUT,
        help="Choose a separate directory for another dated extract",
    )
    arg = p.parse_args()
    OUT = arg.out_dir
    if (OUT / "input_sha256.json").exists():
        p.exit(
            message=f"Immutable inputs already exist in {OUT}. Use the offline replay or --out-dir for a fresh extract.\n"
        )
    api = Public()
    if arg.stage in ("inventory", "both"):
        inventory(api)
    if arg.stage in ("acquire", "both"):
        acquire(api)
