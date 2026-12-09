"""Bounded GET-only direct-book diagnostic for the three clocks after registration."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx

from research.edge_search_120.c_public import BASE, dump, timestamp

OUT = Path(__file__).resolve().parents[1] / "results/edge-search-120/live_depth"
STARTS = [("C2", "2026-12-08T01:30:00Z"), ("C1", "2026-12-08T02:00:00Z"), ("C2", "2026-12-08T02:30:00Z")]


def until(at):
    while at > time.time():
        time.sleep(min(10, at - time.time()))


def pull(client, path, **params):
    for k in range(4):
        start = time.time()
        try:
            r = client.get(path, params=params)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(0.5 * (2**k))
                continue
            r.raise_for_status()
            return {
                "sent": start,
                "received": time.time(),
                "path": path,
                "params": params,
                "body": r.json(),
            }
        except httpx.TransportError:
            time.sleep(0.5 * (2**k))
    raise ValueError(f"unavailable {path}")


def markets(client, series, close):
    response = pull(
        client, "/markets", series_ticker=series, min_close_ts=close - 1, max_close_ts=close + 1, limit=1000
    )
    if response["body"].get("cursor"):
        raise ValueError("listing exceeds a page")
    return [m for m in response["body"]["markets"] if timestamp(m["close_time"]) == close], response


def books(client, names):
    def fetch(book):
        try:
            return pull(client, "/markets/" + book + "/orderbook", depth=5)
        except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as ex:
            return {"error": str(ex), "received": time.time()}

    # Public requests start together to bound cross-market quote skew.
    with ThreadPoolExecutor(len(names)) as pool:
        return dict(zip(names, pool.map(fetch, names), strict=True))


def single(rows):
    if len(rows) != 1:
        raise ValueError(f"expected one market, found {len(rows)}")
    return rows[0]


def run(kind, end):
    close = int(timestamp(end))
    key = kind + "-" + datetime.fromtimestamp(close, UTC).strftime("%H%M")
    scans = {}
    labels = {}
    until(close - 9 * 60)
    with httpx.Client(base_url=BASE, timeout=10) as client:
        for series in ("KXBTC15M", "KXETH15M") if kind == "C2" else ("KXBTC15M", "KXBTCD"):
            ms, scans[series] = markets(client, series, close)
            if series != "KXBTCD":
                labels[series] = single(ms)["ticker"]
            else:
                prior, scans["prior"] = markets(client, "KXBTC15M", close - 900)
                p = single(prior)
                if not p.get("settlement_ts") or timestamp(p["settlement_ts"]) > time.time():
                    raise ValueError("prior quarter-hour level unavailable before selection")
                level = float(p["expiration_value"])
                active = [
                    m
                    for m in ms
                    if m.get("floor_strike") is not None and timestamp(m["open_time"]) <= close - 300
                ]
                lower = [m for m in active if float(m["floor_strike"]) < level - 0.009999]
                upper = [m for m in active if float(m["floor_strike"]) > level + 0.009999]
                labels["lower"] = min(lower, key=lambda m: (-float(m["floor_strike"]), m["ticker"]))[
                    "ticker"
                ]
                labels["upper"] = min(upper, key=lambda m: (float(m["floor_strike"]), m["ticker"]))[
                    "ticker"
                ]
        dump(OUT / (key + "-listing.json.gz"), scans)
        track = {"kind": kind, "expiry": close, "labels": labels, "observations": {}}
        checkpoints = (
            [("previous", 7), ("decision", 6), ("arrival", 5)]
            if kind == "C2"
            else [("decision", 5), ("arrival", 4)]
        )
        for name, minutes in checkpoints:
            at = close - minutes * 60
            until(at)
            tickers = [labels["KXETH15M"]] if kind == "C2" and name == "arrival" else list(labels.values())
            track["observations"][name] = {"planned": at, "books": books(client, tickers)}
            dump(OUT / (key + "-capture.json.gz"), track)
        at = close - checkpoints[-1][1] * 60
        until(at + 20)
        target = [labels["KXETH15M"]] if kind == "C2" else [labels["lower"], labels["upper"]]
        track["tape"] = {}
        for t in target:
            acc = []
            cur = ""
            seen = set()
            while True:
                params = {"ticker": t, "min_ts": at - 1, "max_ts": at + 16, "limit": 1000}
                if cur:
                    params["cursor"] = cur
                res = pull(client, "/markets/trades", **params)
                acc.append(res)
                cur = res["body"].get("cursor")
                if not cur:
                    break
                if cur in seen:
                    raise RuntimeError("repeated cursor")
                seen.add(cur)
            track["tape"][t] = acc
        dump(OUT / (key + "-capture.json.gz"), track)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for k, e in STARTS:
        try:
            run(k, e)
        except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as error:
            dump(
                OUT / (k + e[11:13] + e[14:16] + "-error.json"),
                {"exception": repr(error), "ts": time.time()},
            )
