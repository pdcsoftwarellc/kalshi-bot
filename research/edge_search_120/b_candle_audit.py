"""Secondary quote-source and timing audit. Previous-minute quotes never enter the replay."""

from datetime import datetime

from research.edge_discovery.inventory import dt
from research.edge_discovery.rules import fee
from research.edge_search_120.b_common import OUT, SPLIT, dump, load
from research.edge_search_120.b_public import Reader, choose


def run():
    wx = load(OUT / "weather-inputs.json.gz")
    receipts = load(OUT / "receipt-inputs.json.gz")
    listing = load(OUT / "listings.json.gz")
    api = Reader()
    result = {}
    try:
        for e, w in sorted(wx.items()):
            s, ds = e.split("-")
            if datetime.strptime(ds, "%y%b%d").date() < SPLIT:
                continue
            ms = listing["markets"][e]
            _, t, _ = choose(e, w, ms)
            at = w.get("decision")
            if not t or (
                w["kind"] == "B1" and (e not in receipts or receipts[e]["indexed"] > at)
            ):
                continue
            path = (
                f"/historical/markets/{t}/candlesticks"
                if dt(ms[t]["settlement_ts"]) < dt(api.cut["market_settled_ts"])
                else f"/series/{s}/markets/{t}/candlesticks"
            )
            raw = api.get(path, start_ts=at - 3660, end_ts=at + 60, period_interval=1)[
                "candlesticks"
            ]
            p = []
            for b in sorted(raw, key=lambda x: x["end_period_ts"]):
                tm = b["end_period_ts"]
                if not at - 3600 <= tm <= at + 60:
                    continue

                def money(side, what, b=b):
                    v = b.get("yes_" + side, {})
                    x = v.get(what + "_dollars")
                    return None if x is None else round(float(x) * 100, 6)

                lo, hi = money("bid", "close"), money("ask", "close")
                act = float(b.get("volume_fp") or 0) > 0 or any(
                    None not in (money(side, "high"), money(side, "low"))
                    and money(side, "high") != money(side, "low")
                    for side in ("bid", "ask")
                )
                ask = None if lo is None or lo == 0 else round(100 - lo, 6)
                complete = lo is not None and hi is not None and 0 < lo < hi < 100
                f = fee(listing["fees"], e, tm, ask, False) if ask is not None else None
                p.append(
                    {
                        "end": tm,
                        "yes_bid": lo,
                        "yes_ask": hi,
                        "bid_high": money("bid", "high"),
                        "bid_low": money("bid", "low"),
                        "activity": act,
                        "complete": complete,
                        "no_ask": ask,
                        "cost": ask + f if ask is not None and f is not None else None,
                        "volume": float(b.get("volume_fp") or 0),
                    }
                )
            result[e] = {"ticker": t, "decision": at, "bars": p}
    finally:
        api.client.close()
    dump(OUT / "individual-candles.json.gz", result)
    dump(OUT / "individual-requests.json.gz", api.requests)
    print(
        "individual hourly windows",
        len(result),
        sum(len(r["bars"]) for r in result.values()),
    )


if __name__ == "__main__":
    run()
