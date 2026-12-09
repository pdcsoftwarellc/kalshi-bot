"""Replay the escrowed first ERCOT release against every listed strike on 32 operating days."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX_SHA = "991eefdae0b81b31d1bdea11dd14ab7824c39320310e7f1be9640bad718ac0ee"


def checked(path, digest):
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != digest:
        raise ValueError(f"Input checksum mismatch for {path}")
    return body


def read_peak(body, day):
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        (name,) = archive.namelist()
        rows = list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8-sig"))))
    # The pinned period begins after the fall DST transition. All its dates have 24 hours.
    if {r["HourEnding"] for r in rows} != {f"{i:02}:00" for i in range(1, 25)} or len(
        rows
    ) != 24:
        raise ValueError(f"Incomplete or duplicated hours for {day}")
    if {
        datetime.strptime(r["OperDay"], "%m/%d/%Y").date().isoformat() for r in rows
    } != {day}:
        raise ValueError(f"Operating date mismatch for {day}")
    return max(Decimal(r["TOTAL"]) for r in rows)


def replay(index_path, cache):
    index = json.loads(checked(index_path, INDEX_SHA))
    cohort = index["matches"]
    markets = {}
    files = {index_path.name: INDEX_SHA}
    catalog_name = "ercot_feasibility/np6-346-list.json"
    files[catalog_name] = index["catalog"]["sha256"]
    catalog = json.loads(checked(cache / catalog_name, files[catalog_name]))
    catalog_csvs = {
        entry["Document"]["DocID"]: entry["Document"]["PublishDate"]
        for entry in catalog["ListDocsByRptTypeRes"]["DocumentList"]
        if entry["Document"]["FriendlyName"] == "ACTUALSYSLOADFZNP6346_csv"
    }
    inventoried = {
        doc["document"]: doc["published"]
        for versions in index["docs"].values()
        for doc in versions
    }
    if inventoried != catalog_csvs or len(inventoried) != len(cohort):
        raise ValueError(
            "Pinned catalog does not have exactly one CSV for each operating day"
        )
    for key, ref in index["kalshi_requests"].items():
        if ref["path"] == "/historical/cutoff":
            # The historical routing boundary is refreshed in its original cache.
            # Its content-addressed, dated copy belongs to this replay.
            name = f"{key}.{ref['file_sha256']}.json.gz"
            files[name] = ref["file_sha256"]
            cutoff = json.loads(gzip.decompress(checked(cache / name, files[name])))
            if not cutoff.get("market_settled_ts"):
                raise ValueError("Missing market settlement cutoff")
            continue
        if ref["path"] != "/markets":
            raise ValueError(f"Unexpected pinned endpoint {ref['path']}")
        name = f"{key}.json.gz"
        files[name] = ref["file_sha256"]
        page = json.loads(gzip.decompress(checked(cache / name, files[name])))
        if page.get("cursor"):
            raise ValueError("Pinned markets page has an unconsumed cursor")
        for market in page["markets"]:
            if market["ticker"] in markets:
                raise ValueError(f"Duplicate ticker {market['ticker']}")
            markets[market["ticker"]] = market
    daily = []
    for observation in cohort:
        day = observation["day"]
        first = min(
            (d for d in index["docs"][day] if d["complete"]),
            key=lambda d: datetime.fromisoformat(d["published"]),
        )
        if first["published"] != observation["first_complete"]:
            raise ValueError(f"First complete document changed for {day}")
        name = f"ercot_feasibility/{first['document']}.zip"
        files[name] = first["source"]["sha256"]
        peak = read_peak(checked(cache / name, files[name]), day)
        listed = index["listed"][day]
        if len(listed) != observation["listed"] or len(
            {m["ticker"] for m in listed}
        ) != len(listed):
            raise ValueError(f"Listing inventory mismatch for {day}")
        results = []
        for listing in listed:
            market = markets[listing["ticker"]]
            day_text = date.fromisoformat(day).strftime("%B %d, %Y").replace(" 0", " ")
            rules = market["rules_secondary"]
            strike = Decimal(str(market["floor_strike"]))
            if (
                market["strike_type"] != "greater"
                or "first complete" not in rules
                or "Actual System Load by Forecast Zone" not in rules
                or f"{day_text} operating day" not in rules
                or f"{int(strike):,} MW" not in market["rules_primary"]
                or "without rounding" not in rules
            ):
                raise ValueError(f"Unexpected written rule for {market['ticker']}")
            expected = Decimal(int(peak > strike))
            value = market.get("expiration_value")
            cash = market.get("settlement_value_dollars")
            result = market.get("result")
            settled = market["status"] == "finalized" and all(
                x not in ("", None) for x in (value, cash, result)
            )
            results.append(
                {
                    "ticker": market["ticker"],
                    "strike_mw": str(strike),
                    "exchange_expiration_mw": value,
                    "expected_payout_dollars": str(expected),
                    "actual_payout_dollars": cash,
                    "result": result,
                    "settled_utc": market.get("settlement_ts"),
                    "graded": settled,
                    "exact_peak": settled and Decimal(value) == peak,
                    "payout_matches": settled and Decimal(cash) == expected,
                    "side_matches": settled and result == ("yes" if expected else "no"),
                }
            )
        yes = [
            Decimal(r["strike_mw"])
            for r in results
            if r["graded"] and r["result"] == "yes"
        ]
        no = [
            Decimal(r["strike_mw"])
            for r in results
            if r["graded"] and r["result"] == "no"
        ]
        daily.append(
            {
                "day": day,
                "published": first["published"],
                "first_complete_document": first["document"],
                "source_url": first["source"]["url"],
                "peak_mw": str(peak),
                "highest_settled_yes_strike_mw": str(max(yes)) if yes else None,
                "lowest_settled_no_strike_mw": str(min(no)) if no else None,
                "all_strikes_agree": all(
                    r["exact_peak"] and r["payout_matches"] and r["side_matches"]
                    for r in results
                ),
                "minutes_from_last_close_to_first_csv": observation[
                    "after_last_close_minutes"
                ],
                "strikes": results,
            }
        )
    rows = [r for d in daily for r in d["strikes"]]
    summary = {
        "first_day": daily[0]["day"],
        "last_day": daily[-1]["day"],
        "days": len(daily),
        "days_all_strikes_agree": sum(d["all_strikes_agree"] for d in daily),
        "days_with_yes_and_no": sum(
            d["highest_settled_yes_strike_mw"] is not None
            and d["lowest_settled_no_strike_mw"] is not None
            for d in daily
        ),
        "listed": len(rows),
        "graded": sum(r["graded"] for r in rows),
        "exact_peak": sum(r["exact_peak"] for r in rows),
        "payout_matches": sum(r["payout_matches"] for r in rows),
        "side_matches": sum(r["side_matches"] for r in rows),
        "max_abs_expiration_discrepancy_mw": str(
            max(
                abs(Decimal(r["exchange_expiration_mw"]) - Decimal(d["peak_mw"]))
                for d in daily
                for r in d["strikes"]
                if r["graded"]
            )
        ),
    }
    return {"summary": summary, "days": daily, "input_sha256": files}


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
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = replay(args.index, args.cache)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["summary"], indent=2))
