"""Post-settlement source audit only. The current TWC table is not an as-issued weather feed."""

import json
from concurrent.futures import ThreadPoolExecutor

from research.edge_search_120.b_common import CACHE, OUT, SERIES, days, dump
from research.edge_search_120.b_weather import get


def one(d):
    url = "https://weather.com/kalshi/api/climate/primary?date=" + str(d)
    path = CACHE / "weather" / ("twc-" + str(d) + ".json")
    ref = get(url, path)
    table = json.loads(path.read_bytes())
    assert table["date"] == str(d)
    rows = {}
    for r in table["results"]:
        station = r["station"]
        st = station["icao"][1:]
        if st not in SERIES.values() or station["icao"] != "K" + st:
            continue
        data = r["data"] or {}
        rows[st] = {
            "station_icao": station["icao"],
            "cli_id": station["cliId"],
            "city": station["city"],
            "timezone": station["timezone"],
            "max_f": data.get("maxTemp"),
            "min_f": data.get("minTemp"),
            "twc_report_date": data.get("reportDate"),
            "twc_issue": data.get("issueTime"),
            "status": r["status"],
            "official": data.get("isOfficial"),
            "current_source": table.get("source"),
        }
    return str(d), rows, ref


def run():
    terms = get(
        "https://assets.kalshi.com/contract_terms/GLOBALTEMPERATURE.pdf",
        CACHE / "weather/GLOBALTEMPERATURE.pdf",
    )
    terms["certification"] = get(
        "https://assets.kalshi.com/regulatory/product-certifications/GLOBALTEMPERATURE.pdf",
        CACHE / "weather/GLOBALTEMPERATURE-certification.pdf",
    )
    dump(OUT / "contract-source.json", terms)
    rows = {}
    refs = {}
    with ThreadPoolExecutor(2) as pool:
        for d, r, ref in pool.map(one, days()):
            rows[d] = r
            refs[d] = ref
    dump(OUT / "twc-audit-inputs.json.gz", rows)
    dump(OUT / "twc-audit-requests.json.gz", refs)
    print("source dates", len(rows), "station days", sum(map(len, rows.values())))


if __name__ == "__main__":
    run()
