"""GET-only acquisition. Pin raw requests locally and write a portable offline input bundle."""

import argparse
import gzip
import hashlib
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx

from research.edge_discovery.inventory import (
    ASOF,
    OUT,
    SNAP,
    dt,
    dump,
    read,
    sha,
)
from research.edge_discovery.rules import selection

BASE = "https://external-api.kalshi.com/trade-api/v2"


class Public:
    def __init__(self, cache_dir, min_interval=0.09):
        self.client = httpx.Client(base_url=BASE, timeout=35)
        self.requests = {}
        self.lock = threading.Lock()
        self.next = 0.0
        self.min_interval = min_interval
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cut = self.get("/historical/cutoff", refresh=True)

    def get(self, path, refresh=False, **params):
        key = hashlib.sha256(json.dumps([path, params], sort_keys=True).encode()).hexdigest()
        cache = self.cache_dir / (key + ".json")
        owned = SNAP / "raw/cost-research-v1" / (key + ".json")
        # Reuse immutable settled market listings and candles with identical request parameters.
        source = cache
        if (
            not refresh
            and owned.exists()
            and ("candlestick" in path or path in ("/markets", "/historical/markets"))
        ):
            source = owned
        if refresh or not source.exists():
            for i in range(6):
                with self.lock:
                    time.sleep(max(0, self.next - time.monotonic()))
                    self.next = time.monotonic() + self.min_interval
                try:
                    r = self.client.get(path, params=params)
                    if r.status_code == 429 or r.status_code >= 500:
                        time.sleep(2**i)
                        continue
                    r.raise_for_status()
                    obj = r.json()
                    break
                except httpx.TransportError:
                    if i == 5:
                        raise
                    time.sleep(2**i)
            else:
                raise RuntimeError(f"{path}: exhausted retries")
            temp = source.with_suffix(".tmp")
            temp.write_bytes(r.content)
            temp.replace(source)
        else:
            obj = read(source)
        self.requests[key] = {
            "path": path,
            "params": params,
            "sha256": sha(source),
            "file_time_utc": datetime.fromtimestamp(source.stat().st_mtime, UTC).isoformat(),
            "source": "owned" if source == owned else "public",
        }
        return obj

    def pages(self, path, field, **params):
        seen = set()
        while True:
            r = self.get(path, **params)
            yield from r[field]
            c = r.get("cursor")
            if not c:
                return
            if c in seen:
                raise ValueError("repeated cursor")
            seen.add(c)
            params["cursor"] = c

    def markets(self, event, earliest):
        # A market tradable at a post-cutoff decision cannot already have settled pre-cutoff.
        # For older decisions settlement is unknown: discover on both partitions.
        cutoff = dt(self.cut["market_settled_ts"])
        paths = ("/historical/markets", "/markets") if earliest < cutoff else ("/markets",)
        result = {}
        for path in paths:
            for m in self.pages(path, "markets", event_ticker=event, limit=1000):
                assert m["event_ticker"] == event
                archived = bool(m.get("settlement_ts") and dt(m["settlement_ts"]) < cutoff)
                if archived == (path == "/historical/markets"):
                    result[m["ticker"]] = m
        return result

    def bars(self, markets, start, end):
        archived = []
        recent = []
        result = {}
        for t, m in sorted(markets.items()):
            group = (
                archived
                if m.get("settlement_ts") and dt(m["settlement_ts"]) < dt(self.cut["market_settled_ts"])
                else recent
            )
            group.append(t)
        params = {"start_ts": int(start) - 60, "end_ts": int(end), "period_interval": 1}

        def put(t, bars):
            for b in bars:
                if b["end_period_ts"] != end:
                    continue

                def val(side, key, bar=b):
                    x = bar.get(side, {})
                    v = x.get(key + "_dollars", x.get(key))
                    return None if v is None else round(float(v) * 100, 6)

                moved = any(
                    val(s, "high") != val(s, "low") and None not in [val(s, "high"), val(s, "low")]
                    for s in ("yes_bid", "yes_ask")
                )
                result[t] = {
                    "end": b["end_period_ts"],
                    "bid": val("yes_bid", "close"),
                    "ask": val("yes_ask", "close"),
                    "active": moved or float(b.get("volume_fp", b.get("volume", 0)) or 0) > 0,
                }

        for t in archived:
            put(t, self.get(f"/historical/markets/{t}/candlesticks", **params)["candlesticks"])
        for i in range(0, len(recent), 75):
            batch = recent[i : i + 75]
            response = self.get("/markets/candlesticks", market_tickers=",".join(batch), **params)
            for group in response["markets"]:
                t = group["market_ticker"]
                assert t in batch
                put(t, group["candlesticks"])
        return result

    def trades(self, t, lo, hi):
        cutoff = dt(self.cut["trades_created_ts"])
        result = {}
        for path, a, b in [
            ("/historical/trades", lo, min(hi, cutoff)),
            ("/markets/trades", max(cutoff, lo), hi),
        ]:
            if b <= a:
                continue
            for v in self.pages(
                path, "trades", ticker=t, min_ts=math.floor(a) - 1, max_ts=math.ceil(b) + 1, limit=1000
            ):
                ts = dt(v["created_time"])
                if not a <= ts <= b or ts > ASOF:
                    continue
                assert v["ticker"] == t
                row = {
                    "id": v["trade_id"],
                    "ts": ts,
                    "side": v.get("taker_outcome_side") or v.get("taker_side"),
                    "size": v["count_fp"],
                    "yes": round(float(v["yes_price_dollars"]) * 100, 6),
                    "no": round(float(v["no_price_dollars"]) * 100, 6),
                    "block": v["is_block_trade"],
                }
                if row["id"] in result and row != result[row["id"]]:
                    raise ValueError("conflicting duplicate trade")
                result[row["id"]] = row
        return sorted(result.values(), key=lambda r: (r["ts"], r["id"]))


def compact(m):
    fields = (
        "ticker",
        "event_ticker",
        "open_time",
        "close_time",
        "market_type",
        "custom_strike",
        "floor_strike",
        "strike_type",
        "rules_primary",
        "rules_secondary",
        "settlement_ts",
        "settlement_value_dollars",
    )
    row = {k: m.get(k) for k in fields}
    if not row["settlement_ts"] or dt(row["settlement_ts"]) > ASOF:
        row.update(settlement_ts=None, settlement_value_dollars=None)
    return row


def acquire(destination):
    inv = read(OUT / "inventory.json")
    api = Public(destination / "requests")
    events = set(inv["mentions"]) | set(inv["nba"])
    series = sorted({e.partition("-")[0] for e in events})

    def costs(s):
        m = api.get("/series/" + s)["series"]
        changes = api.get("/series/fee_changes", series_ticker=s, show_historical="true")[
            "series_fee_change_arr"
        ]
        return s, {"fee_type": m["fee_type"], "fee_multiplier": m["fee_multiplier"], "changes": changes}

    with ThreadPoolExecutor(4) as pool:
        fees = dict(pool.map(costs, series))
        fees["overrides"] = [
            r
            for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
            if r["event_ticker"] in events
        ]

        def get_game(e):
            g = inv["nba"][e]
            if g["reason"] != "ok":
                return e, {}
            at = int(g["decision"])
            ms = {
                k: m for k, m in api.markets(e, at).items() if dt(m["open_time"]) <= at < dt(m["close_time"])
            }
            bars = api.bars(ms, at, at)
            c, b, _, _ = selection(e, at, ms.values(), bars, fees)
            wanted = {
                leg["ticker"]: ms[leg["ticker"]]
                for leg in (c, b)
                if leg and dt(ms[leg["ticker"]]["close_time"]) > at + 60
            }
            arrival = api.bars(wanted, at + 60, at + 60) if at + 60 <= ASOF else {}
            return e, {"markets": [compact(m) for m in ms.values()], "decision": bars, "arrival": arrival}

        def get_mentions(e):
            orders = inv["mentions"][e]
            markets = api.markets(e, min(o["placed"] for o in orders))
            out = {}
            for o in orders:
                t = o["ticker"]
                if t not in markets:
                    continue
                m = markets[t]
                end = min(dt(m["close_time"]), ASOF)
                out[t] = {"market": compact(m), "trades": api.trades(t, o["placed"] - 3600, end)}
            return e, out

        nba = dict(pool.map(get_game, sorted(inv["nba"])))
        mention = dict(pool.map(get_mentions, sorted(inv["mentions"])))
    api.client.close()
    data = {
        "cutoff": api.cut,
        "fees": fees,
        "nba": nba,
        "mentions": mention,
        "inventory_sha256": sha(OUT / "inventory.json"),
    }
    target = destination / "public-inputs.json.gz"
    target.write_bytes(
        gzip.compress(json.dumps(data, sort_keys=True, separators=(",", ":")).encode(), mtime=0)
    )
    dump(destination / "requests.json", api.requests)
    print(len(api.requests), "requests;", target.stat().st_size, "compressed bytes;", sha(target))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="Separate directory for a new public extract")
    destination = parser.parse_args().destination
    if destination.resolve() == OUT.resolve():
        parser.error("Choose a new directory to preserve the original acquisition.")
    acquire(destination)
