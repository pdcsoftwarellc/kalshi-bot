"""Anonymous, paginated public GET acquisition for an already-enrolled mention event."""

import gzip
import hashlib
import json
import math
import os
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx


def ts(value):
    return datetime.fromisoformat(value).timestamp()


def stamp(value):
    return datetime.fromtimestamp(value, UTC).isoformat()


def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (
        json.dumps(
            obj,
            sort_keys=True,
            allow_nan=False,
            indent=None if path.suffix == ".gz" else 2,
        ).encode()
        + b"\n"
    )
    if path.suffix == ".gz":
        raw = gzip.compress(raw, mtime=0)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def read(path):
    path = Path(path)
    b = path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix == ".gz" else b)


class Public:
    def __init__(self, cache):
        self.cache = cache
        self.client = httpx.Client(
            base_url="https://external-api.kalshi.com/trade-api/v2",
            timeout=25,
            trust_env=False,
        )
        self.refs = {}
        self.memory = {}
        self.latest = 0
        self.cut = self.get("/historical/cutoff")

    def get(self, path, **params):
        key = json.dumps([path, params], sort_keys=True)
        if key in self.memory:
            return self.memory[key]
        for attempt in range(4):
            time.sleep(max(0, self.latest + 0.42 - time.monotonic()))
            self.latest = time.monotonic()
            try:
                response = self.client.get(path, params=params)
                if (
                    response.status_code == 429 or response.status_code >= 500
                ) and attempt < 3:
                    time.sleep(2**attempt)
                    continue
                response.raise_for_status()
                value = response.json()
                break
            except httpx.TransportError:
                if attempt == 3:
                    raise
                time.sleep(2**attempt)
        body = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(body).hexdigest()
        f = self.cache / (digest + ".json.gz")
        if not f.exists():
            write(f, value)
        self.refs[key] = {
            "path": path,
            "params": params,
            "canonical_sha256": digest,
            "received_at": stamp(time.time()),
        }
        self.memory[key] = value
        return value

    def pages(self, path, field, **params):
        seen = set()
        while True:
            obj = self.get(path, **params)
            yield from obj[field]
            cursor = obj.get("cursor")
            if not cursor:
                return
            if cursor in seen:
                raise ValueError("Repeated public cursor")
            seen.add(cursor)
            params["cursor"] = cursor

    def markets(self, event, earliest):
        cut = ts(self.cut["market_settled_ts"])
        paths = ("/historical/markets", "/markets") if earliest < cut else ("/markets",)
        out = {}
        for path in paths:
            for m in self.pages(path, "markets", event_ticker=event, limit=1000):
                assert m["event_ticker"] == event
                archived = bool(m.get("settlement_ts") and ts(m["settlement_ts"]) < cut)
                if archived != (path == "/historical/markets"):
                    continue
                out[m["ticker"]] = {
                    k: m.get(k)
                    for k in (
                        "ticker",
                        "event_ticker",
                        "status",
                        "market_type",
                        "open_time",
                        "close_time",
                        "settlement_ts",
                        "settlement_value_dollars",
                        "rules_primary",
                        "rules_secondary",
                    )
                }
        return out

    def trades(self, ticker, start, end):
        boundary = ts(self.cut["trades_created_ts"])
        found = {}
        for path, lo, hi in [
            ("/historical/trades", start, min(end, boundary)),
            ("/markets/trades", max(start, boundary), end),
        ]:
            if lo >= hi:
                continue
            for t in self.pages(
                path,
                "trades",
                ticker=ticker,
                min_ts=math.floor(lo) - 1,
                max_ts=math.ceil(hi) + 1,
                limit=1000,
            ):
                at = ts(t["created_time"])
                if not lo <= at <= hi:
                    continue
                side = t.get("taker_outcome_side") or t.get("taker_side")
                if (
                    t["ticker"] != ticker
                    or type(t.get("is_block_trade")) is not bool
                    or side not in ("yes", "no")
                ):
                    raise ValueError(
                        "Missing or invalid aggressor / block / market metadata"
                    )
                if t.get("taker_side") is not None and t["taker_side"] != side:
                    raise ValueError("Disagreeing initiator fields")
                if (
                    t.get("taker_book_side") is not None
                    and t["taker_book_side"] != {"yes": "bid", "no": "ask"}[side]
                ):
                    raise ValueError("Disagreeing book side")
                item = {
                    "id": t["trade_id"],
                    "ts": at,
                    "size": t["count_fp"],
                    "side": side,
                    "yes": float(100 * Decimal(t["yes_price_dollars"])),
                    "no": float(100 * Decimal(t["no_price_dollars"])),
                    "block": t["is_block_trade"],
                }
                if Decimal(item["size"]) <= 0:
                    raise ValueError("Nonpositive trade size")
                if item["id"] in found and item != found[item["id"]]:
                    raise ValueError("Conflicting trade ID")
                found[item["id"]] = item
        return sorted(found.values(), key=lambda p: (p["ts"], p["id"]))

    def fees(self, event):
        s = event.partition("-")[0]
        v = self.get("/series/" + s)["series"]
        changes = self.get(
            "/series/fee_changes", series_ticker=s, show_historical="true"
        )["series_fee_change_arr"]
        overrides = [
            r
            for r in self.pages("/events/fee_changes", "event_fee_changes", limit=1000)
            if r["event_ticker"] == event
        ]
        return {
            s: {
                "fee_type": v["fee_type"],
                "fee_multiplier": v["fee_multiplier"],
                "changes": changes,
            },
            "overrides": overrides,
        }
