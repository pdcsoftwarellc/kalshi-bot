"""Public GET cache and pre-outcome contract inventory for identical-exposure screens."""

from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import hashlib
import gzip
import json
import tempfile
import time
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/raw/edge-search-120-a-20261208"
RESULT = ROOT / "research/results/edge-search-120"
BASE = "https://external-api.kalshi.com/trade-api/v2"


from research.edge_search_120.pacing import before_public_get as pace


class Reader:
    def __init__(self, cache=CACHE):
        self.cache = cache
        self.client = httpx.Client(base_url=BASE, timeout=30)
        self.log = {}
        self.cache.mkdir(parents=True, exist_ok=True)

    def close(self):
        self.client.close()

    def get(self, path, refresh=False, **params):
        key = hashlib.sha256(
            json.dumps([path, params], sort_keys=True).encode()
        ).hexdigest()
        p = self.cache / (key + ".json.gz")
        if not p.exists() or refresh:
            for i in range(6):
                pace()
                try:
                    r = self.client.get(path, params=params)
                    if r.status_code in (429, 500, 502, 503, 504):
                        time.sleep(2**i)
                        continue
                    r.raise_for_status()
                    body = r.content
                    json.loads(body)
                    break
                except httpx.TransportError:
                    if i == 5:
                        raise
            else:
                raise RuntimeError(f"cannot GET {path}")
            with tempfile.NamedTemporaryFile(dir=self.cache, delete=False) as f:
                f.write(gzip.compress(body, mtime=0))
            Path(f.name).replace(p)
        body = gzip.decompress(p.read_bytes())
        self.log[key] = {
            "path": path,
            "params": params,
            "sha256": hashlib.sha256(body).hexdigest(),
        }
        return json.loads(body)

    def pages(self, path, field, **params):
        seen = set()
        while True:
            data = self.get(path, **params)
            yield from data[field]
            cur = data.get("cursor")
            if not cur:
                return
            if cur in seen:
                raise ValueError(f"repeated cursor for {path}")
            seen.add(cur)
            params["cursor"] = cur


if __name__ == "__main__":
    api = Reader()
    print(api.get("/historical/cutoff", refresh=True))
    metadata = api.get("/series", category="Sports")["series"]
    with (RESULT / "a_inventory/catalog.tsv").open("w") as out:
        for s in sorted(metadata, key=lambda s: s["ticker"]):
            out.write(s["ticker"] + "\t" + s["title"] + "\n")
    sample = [
        "KXNBASPREAD",
        "KXNCAAMBSPREAD",
        "KXNCAAWBSPREAD",
        "KXNHLSPREAD",
        "KXMLBSPREAD",
        "KXNFLSPREAD",
    ]

    def probe(series):
        rows = api.get(
            "/events",
            series_ticker=series,
            limit=1,
            status="settled",
            with_nested_markets="true",
        )["events"]
        if not rows:
            return series, None
        event = rows[0]
        keep = (
            "ticker",
            "title",
            "yes_sub_title",
            "floor_strike",
            "cap_strike",
            "strike_type",
            "rules_primary",
            "rules_secondary",
            "open_time",
            "close_time",
            "occurrence_datetime",
        )
        return series, [{f: m.get(f) for f in keep} for m in event.get("markets", [])]

    probed = dict(ThreadPoolExecutor(3).map(probe, sample))
    (RESULT / "a_inventory/probes.json").write_text(json.dumps(probed, indent=2))
    for key, rows in probed.items():
        print(key, [(r["ticker"], r["floor_strike"]) for r in (rows or [])][:18])
    api.close()
