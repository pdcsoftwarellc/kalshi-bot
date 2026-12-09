"""Minute-clock comparison of archived execution proxies against observed ETH books."""

import time
from decimal import Decimal

import httpx

from research.edge_search_120.c_public import BASE, dump, timestamp
from research.edge_search_120.live_depth import OUT as DEPTH_OUT
from research.edge_search_120.live_depth import pull, until

OUT = DEPTH_OUT.parent / "depth_calibration"
START = int(timestamp("2026-12-08T01:03:00Z"))
END = int(timestamp("2026-12-08T02:42:00Z"))


def read_top(raw):
    order = raw["body"]["orderbook_fp"]

    def top(name):
        levels = [(Decimal(p), Decimal(q)) for p, q in order[name] if Decimal(q) > 0]
        return max(levels, default=(None, None))

    yb, ys = top("yes_dollars")
    nb, ns = top("no_dollars")
    return {
        "yes_bid": float(yb * 100) if yb is not None else None,
        "yes_ask": float(100 - nb * 100) if nb is not None else None,
        "yes_ask_size": float(ns) if ns is not None else None,
        "no_bid": float(nb * 100) if nb is not None else None,
        "no_ask": float(100 - yb * 100) if yb is not None else None,
        "no_ask_size": float(ys) if ys is not None else None,
    }


def observe():
    OUT.mkdir(exist_ok=True, parents=True)
    active = {}
    state = {}
    with httpx.Client(base_url=BASE, timeout=8) as c:
        for minute in range(START, END + 1, 60):
            if time.time() > minute + 5:
                continue
            expiry = (minute // 900 + 1) * 900
            until(minute - 4)
            if expiry not in active:
                r = pull(
                    c,
                    "/markets",
                    series_ticker="KXETH15M",
                    min_close_ts=expiry - 1,
                    max_close_ts=expiry + 1,
                    limit=1000,
                )
                eligible = [x for x in r["body"]["markets"] if timestamp(x["close_time"]) == expiry]
                if len(eligible) != 1:
                    continue
                active[expiry] = eligible[0]["ticker"]
                dump(OUT / (str(expiry) + "-market.json.gz"), r)
            ticker = active[expiry]
            until(minute)
            try:
                q = pull(c, "/markets/" + ticker + "/orderbook", depth=5)
            except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as e:
                state[str(minute)] = {"ticker": ticker, "error": repr(e)}
                continue
            state[str(minute)] = {"ticker": ticker, "book": q}
            dump(OUT / "observations.json.gz", state)
            if minute % 900 == 0 or str(minute - 60) not in state:
                continue
            until(minute + 25)
            row = state[str(minute)]
            try:
                page = pull(
                    c, "/markets/trades", ticker=ticker, min_ts=minute - 1, max_ts=minute + 16, limit=1000
                )
                row["trades"] = [page]
                seen = set()
                while cursor := page["body"].get("cursor"):
                    if cursor in seen:
                        raise ValueError("cursor loop")
                    seen.add(cursor)
                    page = pull(
                        c,
                        "/markets/trades",
                        ticker=ticker,
                        min_ts=minute - 1,
                        max_ts=minute + 16,
                        limit=1000,
                        cursor=cursor,
                    )
                    row["trades"].append(page)
                barr = pull(
                    c,
                    "/series/KXETH15M/markets/" + ticker + "/candlesticks",
                    start_ts=minute - 120,
                    end_ts=minute,
                    period_interval=1,
                )
                row["bars"] = barr
            except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as e:
                row["tape_or_bar_error"] = repr(e)
            dump(OUT / "observations.json.gz", state)


if __name__ == "__main__":
    observe()
