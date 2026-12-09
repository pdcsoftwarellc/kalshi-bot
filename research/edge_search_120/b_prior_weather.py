"""Measure whether public station reports revealed the selected boundary before the frozen trigger."""

import math
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from research.edge_search_120.b_common import (
    CACHE,
    OUT,
    SERIES,
    dump,
    load,
    sha,
    utc,
)
from research.edge_search_120.b_public import choose

STANDARD = {
    "AUS": -6,
    "MDW": -6,
    "LAX": -8,
    "DEN": -7,
    "ATL": -5,
    "MIA": -5,
    "PHL": -5,
    "BOS": -5,
}


def to_f(t):
    c = (-1 if t[0] == "1" else 1) * int(t[1:]) / 10
    return round(c * 1.8 + 32, 3)


def run():
    weather = load(OUT / "weather-inputs.json.gz")
    mk = load(OUT / "listings.json.gz")["markets"]
    each = load(OUT / "individual-candles.json.gz")
    url = "https://aviationweather.gov/api/data/metar"
    evidence = {}
    client = httpx.Client(
        timeout=25,
        headers={"User-Agent": "KalshiBot public weather-station research/1.0"},
    )
    try:
        for e, history in sorted(each.items()):
            w = weather[e]
            o = w["obs"]
            s, ds = e.split("-")
            day = datetime.strptime(ds, "%y%b%d").date()
            station = SERIES[s]
            zone = timezone(timedelta(hours=STANDARD[station]))
            midnight = datetime.combine(day, datetime.min.time(), zone).timestamp()
            at = w["decision"]
            primary = o["issue"] if w["kind"] == "B1" else o["received"]
            bound, t, _ = choose(e, w, mk[e])
            lo, hi = bound[t]
            args = {
                "ids": w["station"],
                "date": utc(primary).replace("+00:00", "Z"),
                "hours": math.ceil((primary - midnight) / 3600) + 1,
                "format": "json",
            }
            path = CACHE / "weather" / ("prior-" + e + ".json.gz")
            if not path.exists():
                for i in range(5):
                    resp = client.get(url, params=args)
                    if resp.status_code == 429 or resp.status_code >= 500:
                        time.sleep(2**i)
                        continue
                    resp.raise_for_status()
                    dump(path, resp.json() if resp.content else [])
                    break
                else:
                    raise RuntimeError("AWC retries exhausted")
                time.sleep(0.85)
            reports = []
            usable = 0
            for v in load(path):
                if v["icaoId"] != "K" + station or v["metarType"] not in (
                    "METAR",
                    "SPECI",
                ):
                    continue
                seen = datetime.fromisoformat(v["receiptTime"]).timestamp()
                obs = v["obsTime"]
                if not midnight <= obs <= seen <= primary - 900:
                    continue
                txt = v["rawOb"].rstrip("=")
                if " COR " in (" " + txt + " ") or " RMK " not in txt:
                    continue
                rem = txt.split(" RMK ", 1)[1]
                val = []
                spot = re.findall(r"(?:^|\s)T([01]\d{3})[01]\d{3}(?=\s|$)", rem)
                if len(spot) == 1:
                    val.append(("spot", to_f(spot[0])))
                ext = re.findall(
                    r"(?:^|\s)"
                    + ("1" if w["kind"] == "B1" else "2")
                    + r"([01]\d{3})(?=\s|$)",
                    rem,
                )
                if len(ext) == 1 and midnight <= obs - 21600:
                    val.append(("six-hour", to_f(ext[0])))
                if val:
                    usable += 1
                matches = [
                    k
                    for k, num in val
                    if (hi + 2 <= num if w["kind"] == "B1" else num + 2 <= lo)
                ]
                if matches:
                    reports.append(
                        {
                            "observed": obs,
                            "received": seen,
                            "receipt_utc": v["receiptTime"],
                            "raw": txt,
                            "proof": matches,
                            "values": val,
                        }
                    )
            reports.sort(key=lambda x: x["received"])
            old = [
                x
                for x in history["bars"]
                if x["end"] < at
                and x["complete"]
                and x.get("cost") is not None
                and x["cost"] <= 98
                and x["activity"]
            ]
            evidence[e] = {
                "kind": w["kind"],
                "station": w["station"],
                "ticker": t,
                "primary": primary,
                "decision": at,
                "threshold": [lo, hi],
                "url": url + "?" + urlencode(args),
                "response_sha256": sha(path),
                "prior_usable": usable,
                "earliest_prior_proof": reports[0] if reports else None,
                "qualifying_public_messages": len(reports),
                "first_earlier_qualifying_quote": old[0] if old else None,
                "last_earlier_qualifying_quote": old[-1] if old else None,
            }
    finally:
        client.close()
    dump(OUT / "prior-weather-audit.json.gz", evidence)
    for k in ("B1", "B2"):
        selection = [x for x in evidence.values() if x["kind"] == k]
        print(
            k, len(selection), sum(bool(x["earliest_prior_proof"]) for x in selection)
        )


if __name__ == "__main__":
    run()
