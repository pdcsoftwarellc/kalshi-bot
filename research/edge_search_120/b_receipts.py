"""Independent public dissemination times for NWS products from the IEMbot's linked posts."""

import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from datetime import time as daytime
from urllib.parse import parse_qs, urlparse

import httpx

from research.edge_search_120.b_common import CACHE, FIRST, LAST, OUT, dump, load, sha

ENDPOINT = "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed"
OFFICES = {
    "MDW": "lot",
    "MIA": "mfl",
    "AUS": "ewx",
    "DEN": "bou",
    "LAX": "lox",
    "PHL": "phi",
    "BOS": "box",
}


def stream(station, metas):
    actor = OFFICES[station] + ".weather.im"
    events = {
        r["obs"]["product"]: e
        for e, r in metas.items()
        if r["kind"] == "B1" and r.get("obs") and r["station"] == "K" + station
    }
    # Upper bound is after the final target's Pacific evening but before the next day's afternoon.
    cursor = (
        datetime.combine(LAST + timedelta(days=1), daytime(7), UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
    seen = set()
    hits = {}
    refs = {}
    client = httpx.Client(timeout=25)
    try:
        while (
            cursor
            and cursor not in seen
            and datetime.fromisoformat(cursor).date() >= FIRST
        ):
            seen.add(cursor)
            params = {"actor": actor, "limit": 100, "cursor": cursor}
            key = hashlib.sha256(
                json.dumps(params, sort_keys=True).encode()
            ).hexdigest()
            p = CACHE / "bot" / f"{key}.json.gz"
            if not p.exists():
                for i in range(5):
                    resp = client.get(ENDPOINT, params=params)
                    if resp.status_code == 429 or resp.status_code >= 500:
                        time.sleep(2**i)
                        continue
                    resp.raise_for_status()
                    dump(p, resp.json())
                    break
                else:
                    raise RuntimeError("Bot archive exhausted retries")
            obj = load(p)
            refs[key] = {"params": params, "url": ENDPOINT, "sha256": sha(p)}
            for post in (row["post"] for row in obj.get("feed", [])):
                if post["author"]["handle"] != actor:
                    continue
                record = post["record"]
                uris = [
                    f.get("uri", "")
                    for facet in record.get("facets", [])
                    for f in facet["features"]
                ]
                ids = [
                    pid
                    for u in uris
                    for pid in parse_qs(urlparse(u).query).get("pid", [])
                    if pid in events
                ]
                if not ids:
                    continue
                e = events[ids[0]]
                high = re.search(r"High:\s*(-?\d+)\b", record["text"])
                created, indexed = (
                    datetime.fromisoformat(t).timestamp()
                    for t in (record["createdAt"], post["indexedAt"])
                )
                if not high or int(high[1]) != metas[e]["obs"]["maximum"]:
                    continue
                if indexed < created - 5:
                    continue
                item = {
                    "product": ids[0],
                    "high": int(high[1]),
                    "created": created,
                    "indexed": indexed,
                    "date_utc": post["indexedAt"],
                    "url": "https://bsky.app/profile/"
                    + actor
                    + "/post/"
                    + post["uri"].rsplit("/", 1)[-1],
                    "cid": post["cid"],
                    "post_key": key,
                }
                if e not in hits or indexed < hits[e]["indexed"]:
                    hits[e] = item
            cursor = obj.get("cursor")
    finally:
        client.close()
    print(station, len(hits), len(refs), flush=True)
    return hits, refs


def run():
    weather = load(OUT / "weather-inputs.json.gz")
    receipts = {}
    refs = {}
    with ThreadPoolExecutor(2) as pool:
        for hits, reqs in pool.map(lambda s: stream(s, weather), sorted(OFFICES)):
            receipts.update(hits)
            refs.update(reqs)
    dump(OUT / "receipt-inputs.json.gz", receipts)
    dump(OUT / "receipt-requests.json.gz", refs)
    print(
        "dated receipts",
        len(receipts),
        sum(r["indexed"] <= weather[e]["decision"] for e, r in receipts.items()),
    )


if __name__ == "__main__":
    run()
