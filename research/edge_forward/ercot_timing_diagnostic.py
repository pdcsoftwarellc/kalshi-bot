"""Clock-planning diagnostic using final hourly values as a deliberately late proxy."""

import argparse
import csv
import gzip
import io
import json
import zipfile
from collections import Counter
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

if __package__:
    from .ercot_settlement_audit import INDEX_SHA, ROOT, checked, replay
else:
    from ercot_settlement_audit import INDEX_SHA, ROOT, checked, replay

CENTRAL = ZoneInfo("America/Chicago")


def timing(index_path, cache):
    ledger = replay(index_path, cache)
    index = json.loads(checked(index_path, INDEX_SHA))
    key, request = next(
        (k, r) for k, r in index["kalshi_requests"].items() if r["path"] == "/markets"
    )
    page = json.loads(
        gzip.decompress(checked(cache / f"{key}.json.gz", request["file_sha256"]))
    )
    markets = {m["ticker"]: m for m in page["markets"]}
    daily = []
    for day in ledger["days"]:
        doc = day["first_complete_document"]
        name = f"ercot_feasibility/{doc}.zip"
        body = checked(cache / name, ledger["input_sha256"][name])
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            csv_text = z.read(z.namelist()[0]).decode("utf-8-sig")
        rows = {
            int(r["HourEnding"][:2]): Decimal(r["TOTAL"])
            for r in csv.DictReader(io.StringIO(csv_text))
        }
        date = datetime.fromisoformat(day["day"]).date()
        board = [markets[r["ticker"]] for r in day["strikes"]]
        peak = Decimal("-Infinity")
        first = None
        for hour in range(1, 24):
            clock = datetime.combine(date, time(hour, 20), CENTRAL)
            peak = max(peak, rows[hour])
            eligible = [
                m
                for m in board
                if datetime.fromisoformat(m["created_time"]) <= clock
                and datetime.fromisoformat(m["open_time"])
                <= clock
                < datetime.fromisoformat(m["close_time"])
                and peak - Decimal(str(m["floor_strike"])) >= 500
            ]
            if eligible:
                chosen = min(
                    eligible,
                    key=lambda m: (-Decimal(str(m["floor_strike"])), m["ticker"]),
                )
                first = {
                    "hour": hour,
                    "clock": clock.isoformat(),
                    "as_if_published_peak_mw": str(peak),
                    "strike_mw": chosen["floor_strike"],
                    "ticker": chosen["ticker"],
                    "full_market_lifetime_volume_contracts": chosen.get("volume_fp"),
                }
                break
        daily.append({"operating_day": str(date), "first_clock_proxy": first})
    counts = Counter(
        r["first_clock_proxy"]["hour"] for r in daily if r["first_clock_proxy"]
    )
    volumes = [
        Decimal(row["first_clock_proxy"]["full_market_lifetime_volume_contracts"])
        for row in daily
        if row["first_clock_proxy"]
        and row["first_clock_proxy"]["full_market_lifetime_volume_contracts"]
        is not None
    ]
    return {
        "interpretation": "Scheduling diagnostic only. This substitutes the next day's final row for each missing as-published vintage and uses frozen market creation/open/close metadata. Neither historical intraday exchange status, executable prices, nor publication/receipt guarantees are available.",
        "days": len(daily),
        "no_proxy_crossing": len(daily) - sum(counts.values()),
        "proxy_markets_reporting_lifetime_volume": len(volumes),
        "proxy_markets_below_one_contract_lifetime_volume": sum(v < 1 for v in volumes),
        "median_lifetime_volume_contracts": str(median(volumes)) if volumes else None,
        "proxy_count_by_hour_ending": dict(sorted(counts.items())),
        "daily": daily,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--index",
        type=Path,
        default=ROOT
        / "research/results/edge-search-120/c_inventory/ercot_release_clock.json",
    )
    parser.add_argument(
        "--cache", type=Path, default=ROOT / "data/raw/edge-search-120-c"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = timing(args.index, args.cache)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print({k: v for k, v in result.items() if k not in ("interpretation", "daily")})
