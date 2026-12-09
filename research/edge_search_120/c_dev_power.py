"""Calculate the paired power plan from acquired development windows alone."""

import argparse
import hashlib
import json

from research.edge_discovery.rules import quote
from research.edge_search_120 import c1_backfill as c1
from research.edge_search_120 import c2_backfill as c2
from research.edge_search_120.c_public import CACHE, ROOT, Public, dump, load
from research.edge_search_120.c_replay import event_row, summary


class Cached:
    pages = Public.pages

    def __init__(self, cut):
        self.cut = cut

    def get(self, path, **params):
        key = hashlib.sha256(
            json.dumps([path, params], sort_keys=True).encode()
        ).hexdigest()
        return load(CACHE / (key + ".json.gz"))


def run(name):
    out = ROOT / "research/results/edge-search-120" / name
    api = Cached(load(out / "coverage.json")["cutoffs"])
    costs = c1.fees(api, ["KXBTC15M", "KXBTCD" if name == "c1" else "KXETH15M"])
    rows = []
    for m in load(out / "markets.json.gz").values():
        t = m["close"]
        if t >= c1.CUT:
            continue
        staged = {}
        if m["eligible"]:
            at = t - (300 if name == "c1" else 360)
            arrival = at + 60
            names = ["quarter", "lower", "higher"] if name == "c1" else ["btc", "eth"]
            bars = c1.candles(
                api, [m[k] for k in names], at if name == "c1" else at - 60, arrival
            )
            selected, status = (
                c1.select(m, bars, costs) if name == "c1" else c2.select(m, bars)
            )
            staged = {"bars": bars, "selection": selected, "status": status}
            if selected:
                aq = quote(bars.get(selected["ticker"], {}).get(str(arrival)), arrival)
                if (
                    aq
                    and (aq[1] if selected["side"] == "yes" else 100 - aq[0])
                    <= selected["cap"]
                ):
                    staged["trades"] = c1.trades(
                        api, selected["ticker"], arrival, arrival + 15
                    )
        rows.append(event_row(name, m, staged, costs))
    s = summary(rows, "dev")
    record = {
        "dev_calendar_days": s["calendar_days"],
        "scheduled": s["scheduled"],
        "eligible": s["eligible"],
        "paired_scorable": s["scorable"],
        "distinct_dates": s["observed_dates"],
        "supported_fills": s.get("candidate_fills"),
        "power": s.get("power"),
        "source": "Development only. Earliest holdout close 2026-11-22 UTC.",
    }
    dump(out / "dev_power_plan.json", record)
    print(name, record)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("test", choices=["c1", "c2"])
    args = p.parse_args()
    run(args.test)
