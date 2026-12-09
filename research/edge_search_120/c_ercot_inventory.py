"""Check market closes against first complete ERCOT releases without scoring prices."""

import csv
import hashlib
import io
import re
import zipfile
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from statistics import median
from zoneinfo import ZoneInfo

import httpx

from research.edge_search_120.c1_backfill import markets
from research.edge_search_120.c_public import ROOT, Public, dump, load, timestamp

TZ = ZoneInfo("America/Chicago")
OUT = ROOT / "research/results/edge-search-120/c_inventory"
CACHE = ROOT / "data/raw/edge-search-120-c/ercot_feasibility"
MIS = "https://www.ercot.com/misapp/servlets/IceDocListJsonWS"
DOWN = "https://www.ercot.com/misdownload/servlets/mirDownload"
DISPLAY = "https://www.ercot.com/content/cdr/html/actual_loads_of_forecast_zones.html"


def frozen_get(client, file, url, **params):
    path = CACHE / file
    if not path.exists():
        resp = client.get(url, params=params) if params else client.get(url)
        resp.raise_for_status()
        record = {
            "url": str(resp.url),
            "received": datetime.now(UTC).isoformat(),
            "server_date": resp.headers.get("date"),
            "sha256": hashlib.sha256(resp.content).hexdigest(),
        }
        path.write_bytes(resp.content)
        dump(CACHE / (file + ".receipt.json"), record)
    data = path.read_bytes()
    rec = load(CACHE / (file + ".receipt.json"))
    assert hashlib.sha256(data).hexdigest() == rec["sha256"]
    return data, rec


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    with httpx.Client(follow_redirects=True, timeout=25) as cli:
        _, cat = frozen_get(cli, "np6-346-list.json", MIS, reportTypeId=14836)
        rows = load(CACHE / "np6-346-list.json")["ListDocsByRptTypeRes"]["DocumentList"]
        sources = defaultdict(list)
        for v in rows:
            doc = v["Document"]
            if doc["FriendlyName"] != "ACTUALSYSLOADFZNP6346_csv":
                continue
            raw, receipt = frozen_get(
                cli,
                doc["DocID"] + ".zip",
                DOWN,
                mimic_duns="cdr",
                doclookupId=doc["DocID"],
            )
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                assert len(z.namelist()) == 1
                data = list(
                    csv.DictReader(
                        io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig"))
                    )
                )
            days = {x["OperDay"] for x in data}
            if len(days) != 1:
                continue
            day = datetime.strptime(days.pop(), "%m/%d/%Y").date()
            start = datetime.combine(day, time(), TZ)
            end = datetime.combine(day + timedelta(days=1), time(), TZ)
            expected = round((end.timestamp() - start.timestamp()) / 3600)
            complete = (
                len(data) == expected
                and len({(x["HourEnding"], x["DSTFlag"]) for x in data}) == expected
                and all(x["TOTAL"] for x in data)
            )
            sources[day.isoformat()].append(
                {
                    "published": doc["PublishDate"],
                    "document": doc["DocID"],
                    "complete": complete,
                    "observed_hours": len(data),
                    "source": receipt,
                }
            )
        html, dr = frozen_get(cli, "intraday-display.html", DISPLAY)
    when = re.search(r"Last Date and Time:\s*([^<]+)", html.decode()).group(1).strip()
    intraday_clock = datetime.strptime(when, "%b %d, %Y %H:%M").replace(tzinfo=TZ)
    hours = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html.decode(), re.IGNORECASE | re.DOTALL):
        cells = [
            re.sub("<[^>]+>", "", s).strip()
            for s in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.IGNORECASE | re.DOTALL)
        ]
        if len(cells) == 7 and re.fullmatch(r"\d\d/\d\d/\d{4}", cells[0]) and cells[6]:
            hours.append([cells[0], cells[1]])
    api = Public()
    start = int(
        datetime.combine(date.fromisoformat(min(sources)), time(), TZ).timestamp()
    )
    end = int(
        datetime.combine(
            intraday_clock.date() + timedelta(days=1), time(), TZ
        ).timestamp()
    )
    ms = markets(api, "KXTXERCOTPEAKD", start, end)
    listings = defaultdict(list)
    for m in ms:
        rule = m.get("rules_secondary") or ""
        d = re.search(
            r"published by ERCOT for the ([A-Za-z]+ \d{1,2}, \d{4}) operating day", rule
        )
        if not d:
            continue
        operating = datetime.strptime(d.group(1), "%B %d, %Y").date()
        listings[operating.isoformat()].append(
            {
                "ticker": m["ticker"],
                "event": m["event_ticker"],
                "open": m["open_time"],
                "close": m["close_time"],
            }
        )
    paired = []
    for day, records in sorted(sources.items()):
        public = sorted(
            (d for d in records if d["complete"]),
            key=lambda x: timestamp(x["published"]),
        )
        cols = listings.get(day, [])
        if not public or not cols:
            continue
        published = public[0]["published"]
        latest = max(cols, key=lambda x: timestamp(x["close"]))["close"]
        paired.append(
            {
                "day": day,
                "series_event_ids": sorted({x["event"] for x in cols}),
                "listed": len(cols),
                "first_complete": published,
                "last_close": latest,
                "after_last_close_minutes": (timestamp(published) - timestamp(latest))
                / 60,
            }
        )
    delta = [x["after_last_close_minutes"] for x in paired]
    live = listings.get(intraday_clock.date().isoformat(), [])
    result = {
        "snapshot_cohort": "Historical exact-release check only; intraday receipt is later prospective feasibility.",
        "docs": dict(sources),
        "kalshi_requests": api.refs,
        "catalog": cat,
        "listed": dict(listings),
        "matches": paired,
        "matched_day_count": len(paired),
        "release_before_any_last_close": sum(d < 0 for d in delta),
        "minutes_after_close_min_median_max": [min(delta), median(delta), max(delta)]
        if delta
        else None,
        "intraday": {
            "source": dr,
            "source_time": intraday_clock.isoformat(),
            "observed_hour_count": len(hours),
            "hour_endings": hours,
            "listed_strikes": len(live),
            "open_markets_at_receipt": sum(
                timestamp(m["open"])
                <= timestamp(dr["received"])
                < timestamp(m["close"])
                for m in live
            ),
        },
    }
    dump(OUT / "ercot_release_clock.json", result)
    print(
        {
            k: result[k]
            for k in (
                "matched_day_count",
                "release_before_any_last_close",
                "minutes_after_close_min_median_max",
            )
        },
        result["intraday"]["observed_hour_count"],
        result["intraday"]["open_markets_at_receipt"],
    )


if __name__ == "__main__":
    main()
