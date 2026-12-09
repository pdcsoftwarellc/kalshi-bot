"""Inventory preserved intraday grid vintages and pre-close evidence clocks."""

import csv
import io
import re
import zipfile
from datetime import datetime
from decimal import Decimal

import httpx

from research.edge_search_120.c_ercot_inventory import (
    CACHE,
    DISPLAY,
    OUT,
    TZ,
    frozen_get,
)
from research.edge_search_120.c_public import dump, load, timestamp


def main():
    clocks = load(OUT / "ercot_release_clock.json")
    retained = []
    with httpx.Client(follow_redirects=True, timeout=20) as client:
        for m in clocks["matches"]:
            day = m["day"]
            path = day.replace("-", "") + "_actual_loads_of_forecast_zones.html"
            url = DISPLAY.rsplit("/", 1)[0] + "/" + path
            try:
                data, receipt = frozen_get(client, path, url)
            except httpx.HTTPError as e:
                retained.append({"day": day, "status": type(e).__name__})
                continue
            html = data.decode()
            source = re.search(r"Last Date and Time:\s*([^<]+)", html)
            when = (
                datetime.strptime(source.group(1).strip(), "%b %d, %Y %H:%M").replace(
                    tzinfo=TZ
                )
                if source
                else None
            )
            direct = when is not None and when.timestamp() < timestamp(m["last_close"])
            row = {
                "day": day,
                "source": receipt,
                "display_date": when.isoformat() if when else None,
                "status": "preclose_source_clock"
                if direct
                else "latest_source_clock_after_close_or_missing",
            }
            if direct:
                date_text = datetime.fromisoformat(day).strftime("%m/%d/%Y")
                rows = []
                for tr in re.findall(
                    r"<tr[^>]*>(.*?)</tr>", html, re.IGNORECASE | re.DOTALL
                ):
                    cells = [
                        re.sub(r"<[^>]+>", "", c).strip()
                        for c in re.findall(
                            r"<td[^>]*>(.*?)</td>", tr, re.IGNORECASE | re.DOTALL
                        )
                    ]
                    if len(cells) == 7 and cells[0] == date_text and cells[6]:
                        rows.append([cells[1], Decimal(cells[6].replace(",", ""))])
                finals = sorted(
                    (x for x in clocks["docs"][day] if x["complete"]),
                    key=lambda x: timestamp(x["published"]),
                )
                with zipfile.ZipFile(CACHE / (finals[0]["document"] + ".zip")) as z:
                    final = {
                        x["HourEnding"].replace(":", ""): Decimal(x["TOTAL"])
                        for x in csv.DictReader(
                            io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig"))
                        )
                    }
                compares = [p - final[t] for t, p in rows if t in final]
                row.update(
                    intraday_hours=len(rows),
                    matched_hours=len(compares),
                    max_preliminary_excess_mw=str(max(compares)) if compares else None,
                )
            retained.append(row)
        archive = {
            "url": "https://web.archive.org/cdx/search/cdx",
            "from": "20261105",
            "to": "20261207",
        }
        try:
            params = {
                "url": "www.ercot.com/content/cdr/html/",
                "matchType": "prefix",
                "from": archive["from"],
                "to": archive["to"],
                "filter": [
                    "statuscode:200",
                    "original:.*actual_loads_of_forecast_zones.*",
                ],
                "output": "json",
                "fl": "timestamp,original,digest",
                "limit": 4000,
            }
            query_url = str(httpx.URL(archive["url"], params=params))
            _, receipt = frozen_get(client, "wayback-rolling-prefix.json", query_url)
            archive.update(
                http=200,
                receipt=receipt,
                captures=load(CACHE / "wayback-rolling-prefix.json")[1:],
            )
        except (httpx.HTTPError, ValueError) as err:
            archive["error"] = type(err).__name__
        exact_receipts = []
        for suffix, target in (
            ("html", DISPLAY),
            ("short", DISPLAY.removesuffix(".html")),
        ):
            try:
                search_file = "wayback-rolling-" + suffix + ".json"
                args = {
                    "url": target,
                    "from": "20261105",
                    "to": "20261207",
                    "output": "json",
                    "filter": "statuscode:200",
                    "fl": "timestamp,original,digest",
                    "limit": 4000,
                }
                query_url = str(httpx.URL(archive["url"], params=args))
                _, receipt = frozen_get(client, search_file, query_url)
                captures = load(CACHE / search_file)
                exact_receipts.append(
                    {"target": target, "receipt": receipt, "captures": captures[1:]}
                )
            except (httpx.HTTPError, ValueError) as err:
                exact_receipts.append({"target": target, "error": type(err).__name__})
        archive["exact_rolling_page_receipts"] = exact_receipts
    report = {
        "checked_canonical_day_files": len(retained),
        "documents": retained,
        "dated_intraday_clock_before_market_close": sum(
            r["status"] == "preclose_source_clock" for r in retained
        ),
        "archive_index": archive,
        "revision_estimate": None,
        "interpretation": "The latest published day table alone cannot establish what the source showed before trading closed.",
    }
    dump(OUT / "ercot_vintage_coverage.json", report)
    print(
        report["checked_canonical_day_files"],
        report["dated_intraday_clock_before_market_close"],
        len(archive.get("captures", [])),
        archive.get("http"),
    )


if __name__ == "__main__":
    main()
