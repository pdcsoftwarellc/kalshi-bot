"""Index only preregistered non-NYC city-days and matching sources in the owned snapshot."""

import json
from collections import defaultdict

from research.edge_discovery.inventory import SNAP
from research.edge_search_120.b_common import (
    OUT,
    PREFIX,
    SERIES,
    days,
    dump,
    event,
    load,
)


def run():
    universe = {event(s, d) for s in SERIES for d in days()}
    found = defaultdict(lambda: defaultdict(set))
    files = sorted((SNAP / "raw/cost-research-v1").glob("*.json"))
    for p in files:
        b = p.read_bytes()
        ids = {m.group().decode() for m in PREFIX.finditer(b)} & universe
        if not ids:
            continue
        obj = json.loads(b)
        if not isinstance(obj, dict):
            continue
        for field in (
            "markets",
            "events",
            "trades",
            "candlesticks",
            "market",
            "orderbook",
        ):
            if field not in obj:
                continue
            for r in obj[field] if isinstance(obj[field], list) else [obj[field]]:
                t = (
                    r.get("market_ticker")
                    or r.get("ticker")
                    or r.get("event_ticker")
                    or obj.get("ticker")
                    or ""
                )
                e = "-".join(t.split("-")[:2])
                if e in ids:
                    kind = "market_candles" if "candlesticks" in r else field
                    found[e][kind].add(p.name)
    state = load(SNAP / "paper/state.json")
    orders = [o for o in state["orders"] if o.get("event") in universe]
    direct = [o for o in orders if "order_id" in o.get("live", {})]
    sizes = {
        k: sum(k in fields for fields in found.values())
        for k in sorted({k for fields in found.values() for k in fields})
    }
    data = {
        "snapshot": "169e1c8db167fb7114aba203e3b16e5b1bebaedd8d513d512298265482c65ab0",
        "scanned_cache_files": len(files),
        "target_city_events": len(universe),
        "coverage_by_type": sizes,
        "events": {
            e: {k: sorted(v) for k, v in found[e].items()} for e in sorted(universe)
        },
        "owned_actual_order_ids": [o.get("id") for o in direct],
        "owned_paper_orders": len(orders),
        "source_directories": ["raw/cost-research-v1", "paper/state.json"],
        "game_heartbeat_scope": "game listing recorder; no climate station or weather book inputs",
    }
    dump(OUT / "owned-inventory.json.gz", data)
    print(len(files), len(universe), sizes, len(orders), len(direct))


if __name__ == "__main__":
    run()
