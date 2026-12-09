"""Public Common Crawl official AAA state-price receipts. Validate byte-range, WARC and payload digest."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from datetime import datetime, timezone

import httpx

from research.edge_search_120.e_receipts import (
    CACHE,
    OUT,
    digest,
    parse_aaa,
    read,
    write,
)

COLLECTION = "CC-MAIN-2026-47"
ORIGIN = "https://data.commoncrawl.org/"
INDEX = f"cc-index/collections/{COLLECTION}/indexes/"


def byte_range(client, path, start, end):
    r = client.get(ORIGIN + path, headers={"Range": f"bytes={start}-{end}"})
    if r.status_code != 206 or not r.headers.get("content-range", "").startswith(
        f"bytes {start}-{end}/"
    ):
        raise ValueError(f"bad range {r.status_code}: {path} {start} {end}")
    return r


def inventory(client):
    path = INDEX + "cluster.idx"
    first = byte_range(client, path, 0, 0)
    length = int(first.headers["content-range"].partition("/")[2])

    def bracket(surt):
        lo, hi = 0, length
        while hi - lo > 16384:
            mid = (lo + hi) // 2
            probe = byte_range(client, path, mid, mid + 8191).content.splitlines()[1]
            if probe.decode().split("\t")[0] < surt:
                lo = mid
            else:
                hi = mid
        window = byte_range(
            client, path, max(0, lo - 16384), min(length - 1, hi + 16384)
        ).content
        items = [line.decode().split("\t") for line in window.splitlines()[1:-1]]
        idx = next((i - 1 for i, v in enumerate(items) if v[0] > surt), len(items) - 1)
        return items[max(0, idx) : idx + 3]

    blocks = {
        tuple(i)
        for target in (
            "com,aaa,gasprices)/",
            "com,aaa,gasprices)/state-gas-price-averages",
        )
        for i in bracket(target)
    }
    records = {}
    for _, name, off, size, _ in sorted(blocks):
        raw = byte_range(
            client, INDEX + name, int(off), int(off) + int(size) - 1
        ).content
        for line in gzip.decompress(raw).decode().splitlines():
            if not line.startswith("com,aaa,gasprices)/"):
                continue
            _, ts, j = line.split(" ", 2)
            record = json.loads(j)
            record["timestamp"] = ts
            records[record["recordid"]] = record
    return list(records.values())


def captures():
    cache = CACHE / "common-crawl-domain.json"
    with httpx.Client(timeout=20) as c:
        if not cache.exists():
            write(cache, inventory(c))
        rows = []
        kinds = {
            "https://gasprices.aaa.com/": "national_map",
            "https://gasprices.aaa.com/?state=ca": "state",
            "https://gasprices.aaa.com/state-gas-price-averages/": "summary",
        }
        for obj in read(cache):
            kind = kinds.get(obj["url"].lower())
            if not kind or obj["status"] != "200" or obj["mime"] != "text/html":
                continue
            fname = obj["filename"]
            offset = int(obj["offset"])
            end = offset + int(obj["length"]) - 1
            file = CACHE / ("cc-warc-" + obj["digest"] + "-" + obj["timestamp"] + ".gz")
            if not file.exists():
                response = byte_range(c, fname, offset, end)
                file.write_bytes(response.content)
            pack = gzip.decompress(file.read_bytes())
            wh, http = pack.split(b"\r\n\r\n", 1)

            def headers(txt):
                return {
                    k.strip().lower(): v.strip()
                    for k, v in (
                        line.split(":", 1)
                        for line in txt.decode("latin-1").split("\r\n")[1:]
                        if ":" in line
                    )
                }

            w = headers(wh)
            size = int(w["content-length"])
            h, body = http[:size].split(b"\r\n\r\n", 1)
            hv = headers(h)
            d = base64.b32encode(hashlib.sha1(body).digest()).decode()
            if (
                d != obj["digest"]
                or d != w["warc-payload-digest"].split(":")[1]
                or w["warc-target-uri"] != obj["url"]
            ):
                raise ValueError("WARC mismatch")
            time = datetime.strptime(obj["timestamp"], "%Y%m%d%H%M%S").replace(
                tzinfo=timezone.utc
            )
            if w["warc-date"] != time.strftime("%Y-%m-%dT%H:%M:%SZ"):
                raise ValueError("CDX timestamp mismatch")
            parsed = parse_aaa(body, kind)
            if parsed is None:
                raise ValueError(f"unparsed original AAA page {obj['timestamp']}")
            rows.append(
                {
                    "kind": "cc_" + kind,
                    "receipt": time.isoformat(),
                    "source": ORIGIN + fname + f"#bytes={offset}-{end}",
                    "capture": obj["timestamp"],
                    "sha256": digest(body),
                    "warc_sha1": d,
                    "warc_record": obj["recordid"],
                    "warc_file": fname,
                    "warc_offset": offset,
                    "warc_length": len(file.read_bytes()),
                    "target": obj["url"],
                    "origin_date": hv.get("date"),
                    "origin_last_modified": hv.get("last-modified"),
                    **parsed,
                }
            )
    write(
        OUT / "commoncrawl_inputs.json.gz",
        {
            "collection": COLLECTION,
            "rows": rows,
            "domain_index_records": len(read(cache)),
        },
    )
    print("Common Crawl target captures", len(rows), flush=True)


if __name__ == "__main__":
    captures()
