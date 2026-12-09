"""Outcome-independent market inventory for the California gasoline receipt study."""

from collections import defaultdict

from research.edge_search_120.c_public import ASOF, ROOT, Public, dump, timestamp
from research.edge_search_120.d_data import fixture_day

OUT = ROOT / "research/results/edge-search-120/e_gas"
DATA = ROOT / "data/raw/edge-search-120-e"
SERIES = "KXAAAGASCDCA"


def main():
    api = Public(DATA / "requests")
    cut = timestamp(api.cut["market_settled_ts"])
    ms = defaultdict(list)
    for path in ("/historical/markets", "/markets"):
        for m in api.pages(path, "markets", series_ticker=SERIES, limit=1000):
            if timestamp(m["open_time"]) > ASOF:
                continue
            e = m["event_ticker"]
            d = fixture_day(e)
            if not d or d.isoformat() > "2026-12-07":
                continue
            archived = bool(m.get("settlement_ts") and timestamp(m["settlement_ts"]) < cut)
            if archived != (path == "/historical/markets"):
                continue
            fields = (
                "ticker",
                "open_time",
                "close_time",
                "settlement_ts",
                "settlement_value_dollars",
                "rules_primary",
                "rules_secondary",
                "yes_sub_title",
            )
            v = {k: m.get(k) for k in fields}
            if not v["settlement_ts"] or timestamp(v["settlement_ts"]) > ASOF:
                v["settlement_ts"] = v["settlement_value_dollars"] = None
            ms[e].append(v)
    s = api.get("/series/" + SERIES)["series"]
    fees = {SERIES: {k: s[k] for k in ("fee_type", "fee_multiplier")}}
    fees[SERIES]["changes"] = api.get("/series/fee_changes", series_ticker=SERIES, show_historical="true")[
        "series_fee_change_arr"
    ]
    fees["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"] in ms
    ]
    dump(OUT / "markets.json.gz", {"markets": ms, "cutoff": api.cut, "fees": fees, "requests": api.refs})
    print("events", len(ms), min(ms, key=fixture_day, default=None), max(ms, key=fixture_day, default=None))
    if ms:
        print([(v["ticker"].rsplit("-", 1)[-1], v["rules_primary"]) for v in ms[min(ms)]])


if __name__ == "__main__":
    main()
