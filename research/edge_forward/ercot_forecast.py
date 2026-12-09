"""Rebuild as-issued ERCOT forecast clocks against 32 pre-selected strikes; anonymous, bounded capture."""

import argparse, csv, gzip, hashlib, io, json, time, zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from statistics import median
from research.edge_forward.nba_store import atomic, utc

CT = ZoneInfo("America/Chicago")
OUT = Path("research/results/edge-forward/ercot-forecast")
CAT = "https://www.ercot.com/misapp/servlets/IceDocListJsonWS?reportTypeId=12311"
DOWN = (
    "https://www.ercot.com/misdownload/servlets/mirDownload?mimic_duns=cdr&doclookupId="
)
PROTOCOL = Path(__file__).with_name("ercot_forecast_protocol.md")
D = Decimal


def save(path, x):
    atomic(path, (json.dumps(x, sort_keys=True, indent=2) + "\n").encode())


def read(path):
    return json.loads(path.read_bytes())


def get_once(path, url, receipt):
    if not path.exists():
        at = time.time()
        with urlopen(
            Request(
                url,
                method="GET",
                headers={"User-Agent": "KalshiBot-ReadOnly-Research/1"},
            ),
            timeout=15,
        ) as r:
            body = r.read()
            server = r.headers.get("Date")
            code = r.status
        ref = {
            "url": url,
            "sent": utc(at),
            "received": utc(time.time()),
            "http": code,
            "server_date": server,
            "sha256": hashlib.sha256(body).hexdigest(),
            "content_length": len(body),
        }
        save(receipt, ref)
        atomic(path, gzip.compress(body, mtime=0) if path.suffix == ".gz" else body)
    raw = (
        gzip.decompress(path.read_bytes())
        if path.suffix == ".gz"
        else path.read_bytes()
    )
    ref = read(receipt)
    if (
        ref["url"] != url
        or ref["http"] != 200
        or ref["sha256"] != hashlib.sha256(raw).hexdigest()
    ):
        raise ValueError("receipt hash or URL mismatch")
    return raw


def plan(out):
    cat = gzip.decompress((out / "catalog.json.gz").read_bytes())
    if hashlib.sha256(cat).hexdigest() != read(out / "catalog-receipt.json")["sha256"]:
        raise ValueError("catalog hash mismatch")
    docs = sorted(
        [
            x["Document"]
            for x in json.loads(cat)["ListDocsByRptTypeRes"]["DocumentList"]
            if x["Document"]["ReportTypeID"] == "12311"
            and x["Document"]["FriendlyName"] == "LFCCONGESTNP3560_csv"
        ],
        key=lambda r: (datetime.fromisoformat(r["PublishDate"]), r["DocID"]),
    )
    if not docs:
        raise ValueError("empty forecast catalog")
    rows = []
    for r in read(out / "fixed-cohort.json")["rows"]:
        d = datetime.fromisoformat(r["clock"])
        earlier = [x for x in docs if datetime.fromisoformat(x["PublishDate"]) < d]
        later = [x for x in docs if datetime.fromisoformat(x["PublishDate"]) >= d]
        row = {**r, "doc": None, "why": "outside retained primary forecast catalogue"}
        if earlier and later:
            prior = earlier[-1]
            nxt = later[0]
            first = datetime.fromisoformat(prior["PublishDate"])
            second = datetime.fromisoformat(nxt["PublishDate"])
            if second - first > timedelta(minutes=65):
                row["why"] = "gap in hourly catalog"
            elif (
                len(
                    {
                        x["DocID"]
                        for x in docs
                        if x["PublishDate"] == prior["PublishDate"]
                    }
                )
                != 1
            ):
                row["why"] = "ambiguous latest simultaneous issuances"
            else:
                row.update(
                    doc=prior["DocID"],
                    why="matched",
                    published=prior["PublishDate"],
                    archive_name=prior["ConstructedName"],
                    following_published=nxt["PublishDate"],
                    publication_lead_minutes=(d - first).total_seconds() / 60,
                    before_market_open=first < datetime.fromisoformat(r["open"]),
                )
        rows.append(row)
    return {
        "protocol_sha256": hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
        "cohort_sha256": hashlib.sha256(
            (out / "fixed-cohort.json").read_bytes()
        ).hexdigest(),
        "catalog_sha256": hashlib.sha256(cat).hexdigest(),
        "csv_editions": len(docs),
        "first_clock": docs[0]["PublishDate"],
        "last_clock": docs[-1]["PublishDate"],
        "rows": rows,
    }


def checked_plan(out):
    a = plan(out)
    dest = out / "vintage-selection.json"
    if dest.exists() and read(dest) != a:
        raise ValueError("locked source selection changed")
    if not dest.exists():
        save(dest, a)
    return a


def read_doc(path, day):
    receipt = read(path.with_suffix(".receipt.json"))
    if (
        receipt["url"] != DOWN + path.stem
        or receipt["http"] != 200
        or receipt["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest()
    ):
        raise ValueError("invalid official document")
    with zipfile.ZipFile(path) as z:
        if len(z.namelist()) != 1:
            raise ValueError("unexpected document")
        stream = csv.DictReader(
            io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig"))
        )
        fields = list(stream.fieldnames or [])
        rows = list(stream)
    return rows, fields


def main():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("cmd", choices=["select", "capture", "replay"])
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args()
    out = a.out
    if a.cmd == "capture":
        get_once(out / "catalog.json.gz", CAT, out / "catalog-receipt.json")
    chosen = checked_plan(out)
    print("selected", [r["doc"] for r in chosen["rows"] if r["doc"]])
    if a.cmd == "select":
        return
    if a.cmd == "capture":
        if not (out / "vintage-selection.json").exists():
            raise ValueError("must freeze before capture")
        ids = list(dict.fromkeys(r["doc"] for r in chosen["rows"] if r["doc"]))
        if len(ids) > 32:
            raise ValueError("excess source files")
        for i in ids:
            path = out / "issues" / (i + ".zip")
            get_once(path, DOWN + i, path.with_suffix(".receipt.json"))
    score(out, chosen)


def evaluate_vintage(rows, day, issued, proxy, strike):
    ds = day.strftime("%m/%d/%Y")
    midnight = datetime.combine(day, datetime.min.time(), CT)
    day_rows = {}
    for r in rows:
        if r["DeliveryDate"] != ds:
            continue
        named, mins = r["HourEnding"].split(":")
        if mins != "00" or r["DSTFlag"] not in ("N", "0", ""):
            raise ValueError("ambiguous target delivery interval")
        h = int(named)
        if not 1 <= h <= 24 or h in day_rows:
            raise ValueError("invalid or duplicate forecast delivery")
        day_rows[h] = D(r["SystemTotal"])
    required = [h for h in range(1, 25) if midnight + timedelta(hours=h - 1) >= issued]
    if not required or not set(required).issubset(day_rows):
        return {
            "why": "missing projected remaining delivery hours",
            "observed_delivery_hours": len(day_rows),
        }
    peak = max(day_rows[h] for h in required)
    hi = proxy.hour
    strike = D(str(strike))
    crossing_fully_future = midnight + timedelta(hours=hi - 1) >= issued
    return {
        "why": "observed original publisher vintage",
        "forecast_peak_mw": str(peak),
        "strike_margin_mw": str(peak - strike),
        "cushion_margin_mw": str(peak - strike - 500),
        "above_strike": peak > strike,
        "above_strike_plus_500": peak > strike + 500,
        "projected_full_hours": len(required),
        "first_included_hour_ending": required[0],
        "peak_hour_endings": [h for h in required if day_rows[h] == peak],
        "projected_hourly_system_mw": {str(h): str(day_rows[h]) for h in required},
        "proxy_delivery_not_started_at_issue": crossing_fully_future,
        "proxy_hour_forecast_mw": str(day_rows[hi])
        if crossing_fully_future and hi in day_rows
        else None,
        "delivery_intervals": [
            {
                "hour_ending": h,
                "start": (midnight + timedelta(hours=h - 1)).isoformat(),
                "end": (midnight + timedelta(hours=h)).isoformat(),
                "forecast_mw": str(day_rows[h]),
            }
            for h in required
        ],
    }


def score(out, chosen):
    ledger = []
    for v in chosen["rows"]:
        entry = {
            k: v.get(k)
            for k in (
                "day",
                "clock",
                "ticker",
                "open",
                "doc",
                "why",
                "published",
                "following_published",
                "publication_lead_minutes",
                "before_market_open",
            )
        }
        entry["strike_mw"] = v["ticker"].rsplit("-T", 1)[1]
        if v["doc"]:
            path = out / "issues" / (v["doc"] + ".zip")
            data, fields = read_doc(path, v["day"])
            if fields != [
                "DeliveryDate",
                "HourEnding",
                "North",
                "South",
                "West",
                "Houston",
                "SystemTotal",
                "DSTFlag",
            ]:
                raise ValueError("unexpected ERCOT schema")
            pub = datetime.fromisoformat(v["published"])
            proxy = datetime.fromisoformat(v["clock"])
            if not pub < proxy:
                raise ValueError("issued at or after proxy")
            entry.update(
                evaluate_vintage(
                    data, date.fromisoformat(v["day"]), pub, proxy, entry["strike_mw"]
                )
            )
            entry["url"] = DOWN + v["doc"]
            entry["source_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        ledger.append(entry)
    good = [x for x in ledger if "forecast_peak_mw" in x]
    gaps = [D(x["strike_margin_mw"]) for x in good]
    outp = {
        "fixed_days": len(ledger),
        "paired_days": len(good),
        "missing_dates": [e["day"] for e in ledger if "forecast_peak_mw" not in e],
        "vintages_before_market_open": sum(x["before_market_open"] for x in good),
        "exceeds_strike": sum(x["above_strike"] for x in good),
        "exceeds_strike_plus_500": sum(x["above_strike_plus_500"] for x in good),
        "median_mw_above_strike": str(median(gaps)) if gaps else None,
        "min_mw_above_strike": str(min(gaps)) if gaps else None,
        "max_mw_above_strike": str(max(gaps)) if gaps else None,
        "forecast_for_entire_proxy_crossing_hour_identified": sum(
            x["proxy_hour_forecast_mw"] is not None for x in good
        ),
        "source_product": "NP3-560-CD",
        "catalog_csv_vintages": chosen["csv_editions"],
        "earliest_catalog_clock": chosen["first_clock"],
        "latest_catalog_clock": chosen["last_clock"],
    }
    tape = out.parent / "ercot-tape/trade-ledger.csv"
    if tape.is_file():
        with tape.open() as f:
            trades = list(csv.DictReader(f))
        context = []
        for r in good:
            issued = datetime.fromisoformat(r["published"])
            proxy = datetime.fromisoformat(r["clock"])
            grouped = [v for v in trades if v["ticker"] == r["ticker"]]
            before = [
                v for v in grouped if datetime.fromisoformat(v["trade_utc"]) < issued
            ]
            between = [
                v
                for v in grouped
                if issued <= datetime.fromisoformat(v["trade_utc"]) < proxy
            ]
            context.append(
                {
                    "day": r["day"],
                    "prior_to_selected_forecast_prints": len(before),
                    "prior_to_forecast_contracts": str(
                        sum((D(v["contracts"]) for v in before), D(0))
                    ),
                    "selected_forecast_to_proxy_prints": len(between),
                    "selected_forecast_to_proxy_contracts": str(
                        sum((D(v["contracts"]) for v in between), D(0))
                    ),
                }
            )
        save(
            out / "already-pinned-trade-context.json",
            {
                "trade_ledger_sha256": hashlib.sha256(tape.read_bytes()).hexdigest(),
                "rows": context,
            },
        )
    save(out / "forecast-ledger.json", ledger)
    save(out / "summary.json", outp)
    print({k: v for k, v in outp.items() if k != "missing_dates"})
    for r in good:
        print(
            r["day"],
            r["published"],
            r["clock"],
            r["strike_mw"],
            r["forecast_peak_mw"],
            r["strike_margin_mw"],
            r["peak_hour_endings"],
        )
    return outp, ledger


if __name__ == "__main__":
    main()
