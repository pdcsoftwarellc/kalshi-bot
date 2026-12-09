"""Cached, GET-only public data for the cross-contract research stream."""

import fcntl
import gzip
import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path

import httpx

from research.edge_search_120.pacing import before_public_get

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/raw/edge-search-120-c"
BASE = "https://external-api.kalshi.com/trade-api/v2"
ASOF = datetime.fromisoformat("2026-12-07T23:46:17+00:00").timestamp()


def timestamp(value):
    return datetime.fromisoformat(value).timestamp()


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    contents = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    if path.suffix == ".gz":
        contents = gzip.compress(contents, mtime=0)
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_bytes(contents)
    temp.replace(path)


def load(path):
    b = path.read_bytes()
    if path.suffix == ".gz":
        b = gzip.decompress(b)
    return json.loads(b)


class Public:
    def __init__(self, cache=CACHE):
        self.cache = cache
        self.cache.mkdir(exist_ok=True, parents=True)
        self.client = httpx.Client(base_url=BASE, timeout=25)
        self.rate_file = self.cache / ".last_request"
        self.refs = {}
        self.cut = self.get("/historical/cutoff", refresh=True)

    def get(self, path, *, refresh=False, **params):
        key = hashlib.sha256(
            json.dumps([path, params], sort_keys=True).encode()
        ).hexdigest()
        file = self.cache / (key + ".json.gz")
        if refresh or not file.exists():
            for attempt in range(5):
                with self.rate_file.open("a+") as clock:
                    fcntl.flock(clock, fcntl.LOCK_EX)
                    clock.seek(0)
                    last = float(clock.read() or 0)
                    time.sleep(max(0, min(1.02, last + 1.02 - time.monotonic())))
                    clock.seek(0)
                    clock.truncate()
                    clock.write(str(time.monotonic()))
                    clock.flush()
                try:
                    before_public_get()
                    response = self.client.get(path, params=params)
                    if response.status_code == 429 or response.status_code >= 500:
                        time.sleep(2**attempt)
                        continue
                    response.raise_for_status()
                    raw = response.json()
                    dump(file, raw)
                    break
                except httpx.TransportError:
                    if attempt == 4:
                        raise
                    time.sleep(2**attempt)
            else:
                raise RuntimeError(f"GET {path} failed")
        else:
            raw = load(file)
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        if refresh:
            frozen = self.cache / (key + "." + digest + ".json.gz")
            if not frozen.exists():
                dump(frozen, raw)
        self.refs[key] = {"path": path, "params": params, "file_sha256": digest}
        return raw

    def pages(self, path, kind, **params):
        seen = set()
        while True:
            data = self.get(path, **params)
            yield from data[kind]
            cursor = data.get("cursor")
            if not cursor:
                return
            if cursor in seen:
                raise RuntimeError("Repeated cursor")
            seen.add(cursor)
            params["cursor"] = cursor
