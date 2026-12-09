"""Look for earlier independently indexed exact-product public mirrors for unverified CLI releases."""

import hashlib
import json
import re
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx

from research.edge_search_120.b_common import CACHE, OUT, dump, load, sha, utc
from research.edge_search_120.b_receipts import ENDPOINT


def run():
    wx = load(OUT / "weather-inputs.json.gz")
    main = load(OUT / "receipt-inputs.json.gz")
    result = {}
    actors = {"KAUS": "ewx", "KLAX": "lax", "KMIA": "mia", "KMDW": "chi"}
    client = httpx.Client(timeout=20)
    try:
        for e, w in sorted(wx.items()):
            if (
                w["kind"] != "B1"
                or not w["obs"]
                or (e in main and main[e]["indexed"] <= w["decision"])
            ):
                continue
            actor = actors[w["station"]] + ".nws-bot.us"
            args = {
                "actor": actor,
                "cursor": utc(w["decision"] + 3600).replace("+00:00", "Z"),
                "limit": 100,
            }
            key = hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()
            p = CACHE / "bot" / (key + ".json.gz")
            if not p.exists():
                response = client.get(ENDPOINT, params=args)
                response.raise_for_status()
                dump(p, response.json())
            z = load(p)
            matches = []
            for row in z["feed"]:
                pp = row["post"]
                record = pp["record"]
                if pp["author"]["handle"] != actor:
                    continue
                urls = [
                    f.get("uri", "")
                    for ft in record.get("facets", [])
                    for f in ft["features"]
                ]
                if not any(
                    w["obs"]["product"] in parse_qs(urlparse(u).query).get("pid", [])
                    for u in urls
                ):
                    continue
                m = re.search(r"High:\s*(-?\d+)\b", record["text"])
                if not m or int(m[1]) != w["obs"]["maximum"]:
                    continue
                tm = datetime.fromisoformat(pp["indexedAt"]).timestamp()
                matches.append(
                    {
                        "indexed": tm,
                        "indexed_utc": utc(tm),
                        "timely": tm <= w["decision"],
                        "url": "https://bsky.app/profile/"
                        + actor
                        + "/post/"
                        + pp["uri"].rsplit("/", 1)[-1],
                    }
                )
            result[e] = {
                "actor": actor,
                "url": ENDPOINT,
                "params": args,
                "file_sha256": sha(p),
                "matches": matches,
            }
    finally:
        client.close()
    dump(OUT / "relay-audit.json.gz", result)
    print(
        "checked",
        len(result),
        "matched",
        sum(bool(v["matches"]) for v in result.values()),
        "extra timely",
        sum(any(x["timely"] for x in v["matches"]) for v in result.values()),
    )


# A second NOAA ingest chain can verify the MADIS clock in the locked later dates.
def aviation():
    import time
    from urllib.parse import urlencode

    from research.edge_search_120.b_common import LOW, SPLIT, days, event

    base = "https://aviationweather.gov/api/data/metar"
    wx = load(OUT / "weather-inputs.json.gz")
    records = {}
    refs = {}
    client = httpx.Client(
        timeout=25,
        headers={"User-Agent": "KalshiBot public weather-station research/1.0"},
    )
    try:
        for d in days():
            if d < SPLIT:
                continue
            params = {
                "ids": ",".join(sorted("K" + v for v in LOW.values())),
                "date": str(d) + "T12:15:00Z",
                "hours": 1,
                "format": "json",
            }
            p = CACHE / "weather" / ("awc-" + str(d) + ".json.gz")
            if not p.exists():
                r = client.get(base, params=params)
                r.raise_for_status()
                dump(p, r.json())
                time.sleep(0.85)
            data = load(p)
            refs[str(d)] = {"url": base + "?" + urlencode(params), "sha256": sha(p)}
            for s, st in LOW.items():
                e = event(s, d)
                w = wx[e]

                def clean(raw):
                    return re.sub(r"^(?:METAR|SPECI)\s+", "", raw).strip().rstrip("=")

                matches = []
                for v in data:
                    if v["icaoId"] != "K" + st or v["metarType"] != "METAR":
                        continue
                    hour = datetime.fromtimestamp(v["obsTime"], tz=UTC)
                    if (11, 45) <= (hour.hour, hour.minute) <= (12, 10):
                        matches.append(
                            {
                                "raw": v["rawOb"],
                                "obs": v["obsTime"],
                                "received": v["receiptTime"],
                                "min_c": v.get("minT"),
                                "spot_c": v.get("temp"),
                            }
                        )
                good = [
                    v
                    for v in matches
                    if w["obs"]
                    and v["obs"] == w["obs"]["observed"]
                    and clean(v["raw"]) == clean(w["obs"]["raw"])
                ]
                records[e] = {
                    "observations": matches,
                    "identical_raw": bool(good),
                    "proven_available_by_D": any(
                        datetime.fromisoformat(v["received"]).timestamp()
                        <= w["decision"]
                        for v in good
                    ),
                }
    finally:
        client.close()
    dump(OUT / "awc-audit-inputs.json.gz", records)
    dump(OUT / "awc-audit-requests.json.gz", refs)
    print(
        "AWC later cities",
        len(records),
        "exact matching texts",
        sum(v["identical_raw"] for v in records.values()),
        "in time",
        sum(v["proven_available_by_D"] for v in records.values()),
    )


if __name__ == "__main__":
    run()
    aviation()
