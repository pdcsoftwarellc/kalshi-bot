"""Capture public AAA source receipts and simultaneous Kalshi depth for one daily event."""

import argparse
import gzip
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from research.edge_search_120.c_public import BASE, ROOT, dump
from research.edge_search_120.e_receipts import parse_aaa

SOURCES = {
    "national_map": "https://gasprices.aaa.com/",
    "summary": "https://gasprices.aaa.com/state-gas-price-averages/",
    "state": "https://gasprices.aaa.com/?state=CA",
}


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def get(client, url, params=None):
    sent = now()
    try:
        response = client.get(url, params=params)
    except httpx.HTTPError as error:
        return {"sent": sent, "received": now(), "url": url, "error": str(error)}, None
    received = now()
    return {
        "sent": sent,
        "received": received,
        "url": str(response.url),
        "status": response.status_code,
        "response_headers": {
            k: response.headers[k]
            for k in ("date", "age", "last-modified", "etag", "cache-control")
            if k in response.headers
        },
    }, response


def source(client, folder, kind):
    receipt, response = get(client, SOURCES[kind])
    if response is None:
        return receipt
    raw = response.content
    digest = hashlib.sha256(raw).hexdigest()
    file = folder / ("page-" + digest + ".html.gz")
    if not file.exists():
        file.write_bytes(gzip.compress(raw, mtime=0))
    parsed = parse_aaa(raw, kind) if response.is_success else None
    return {**receipt, "page": file.name, "sha256": digest, "reported": parsed}


def board(client, event):
    cursor = ""
    seen = set()
    responses = []
    listed = {}
    while True:
        params = {"event_ticker": event, "limit": 100}
        if cursor:
            params["cursor"] = cursor
        receipt, response = get(client, BASE + "/markets", params)
        responses.append(receipt)
        if response is None or not response.is_success:
            return {
                "event": event,
                "listings": listed,
                "listing_receipts": responses,
                "status": "listing unavailable",
            }
        raw = response.json()
        for m in raw["markets"]:
            if m["event_ticker"] != event:
                raise ValueError(m["ticker"])
            listed[m["ticker"]] = {
                k: m.get(k)
                for k in (
                    "ticker",
                    "status",
                    "open_time",
                    "close_time",
                    "rules_primary",
                    "rules_secondary",
                    "price_level_structure",
                    "expected_expiration_time",
                )
            }
        cursor = raw.get("cursor")
        if not cursor:
            break
        if cursor in seen:
            raise ValueError("repeated listing cursor")
        seen.add(cursor)
    tickers = sorted(listed)
    return {
        "event": event,
        "listings": listed,
        "listing_receipts": responses,
        "status": "ok" if tickers else "no current listings",
    }


def capture(out, event_day, samples, interval):
    event = "KXAAAGASCDCA-" + event_day.strftime("%y%b%d").upper()
    out.mkdir(parents=True, exist_ok=True)
    with (
        httpx.Client(follow_redirects=True, timeout=15) as client,
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        initial = board(client, event)
        tickers = sorted(initial["listings"])
        next_time = time.monotonic()
        for i in range(samples):
            time.sleep(max(0, next_time - time.monotonic()))
            start = now()
            futures = {k: pool.submit(source, client, out, k) for k in SOURCES}
            if not tickers and i:
                initial = board(client, event)
                tickers = sorted(initial["listings"])
            depth = None
            if tickers:
                receipt, response = get(
                    client,
                    BASE + "/markets/orderbooks",
                    [("tickers", t) for t in tickers],
                )
                depth = {
                    **receipt,
                    "response": response.json()
                    if response is not None and response.is_success
                    else None,
                }
            sources = {k: future.result() for k, future in futures.items()}
            records = {
                "started": start,
                "completed": now(),
                "event": event,
                "board": initial,
                "sources": sources,
                "depth": depth,
            }
            name = "sample-" + start.replace(":", "").replace("+", "_") + ".json.gz"
            dump(out / name, records)
            returned = (depth or {}).get("response") or {}
            print(
                start,
                "listed",
                len(tickers),
                "returned order books",
                len(returned.get("orderbooks", [])),
                "source dates",
                {
                    k: (r.get("reported") or {}).get("aaa_asof")
                    for k, r in sources.items()
                },
                flush=True,
            )
            next_time += interval


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--event-date",
        required=True,
        type=date.fromisoformat,
        help="daily market's label date in New York",
    )
    p.add_argument("--out", type=Path, default=ROOT / "data/raw/edge-gas-forward")
    p.add_argument("--samples", type=int, default=1)
    p.add_argument("--interval", type=float, default=30)
    args = p.parse_args()
    if args.samples < 1 or args.interval < 1:
        p.error("samples must be positive and interval at least one second")
    capture(args.out, args.event_date, args.samples, args.interval)
