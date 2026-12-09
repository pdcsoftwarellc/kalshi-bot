"""Rebuild the frozen claims forecast inputs without accessing market prices or outcomes."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

OUT = Path("research/results/claims-coverage")
ORIGINAL = Path(
    "data/raw/research-idea-inventory-20261208/ed7d9ae780eb310d1070dc93772eef963c45e5e5eee97b50cfb1bfb2137fecc6.json.gz"
)
END = date(2026, 12, 3)
ET = ZoneInfo("America/New_York")
_LOCK = threading.Lock()
_last = 0.0


def packed(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(body)
        temp = tmp.name
    os.replace(temp, path)


def write(path, obj):
    packed(path, (json.dumps(obj, sort_keys=True, indent=2) + "\n").encode())


def digest(body):
    return hashlib.sha256(body).hexdigest()


def label_date(value):
    tokens = re.search(
        r"week ending\s+([a-z]+)\s+(\d{1,2}),?\s+(\d{4})", value, re.IGNORECASE
    )
    if not tokens:
        raise ValueError(f"unsupported contract date label {value}")
    return datetime.strptime(
        f"{tokens[1][:3]} {tokens[2]} {tokens[3]}", "%b %d %Y"
    ).date()


def identity(r):
    event = r["event_ticker"]
    if not re.fullmatch("KXJOBLESSCLAIMS-[0-9]{2}[A-Z]{3}[0-9]{2}", event):
        raise ValueError(event)
    day = datetime.strptime(event.split("-")[1], "%y%b%d").date()
    if day > END:
        return None
    board_period = label_date(r["sub_title"])
    expected = day - timedelta(days=(day.weekday() - 5) % 7)
    decision_day = day - timedelta(days=1)
    clock = datetime.combine(decision_day, datetime.min.time(), ET).replace(hour=10)
    end_of_vintage = decision_day - timedelta(days=1)
    return {
        "event_ticker": event,
        "release_date": str(day),
        "decision_et": clock.isoformat(),
        "decision_utc": clock.astimezone(UTC).isoformat(),
        "asof_date": str(end_of_vintage),
        "contract_week_ending_label": str(board_period),
        "scheduled_survey_week_ending": str(expected),
        "expected_previous_week_ending": str(expected - timedelta(days=7)),
        "week_label_matches_release_calendar": board_period == expected,
    }


def query(row):
    vintage = row["asof_date"]
    d = date.fromisoformat(row["scheduled_survey_week_ending"])
    return "https://alfred.stlouisfed.org/graph/alfredgraph.csv?" + urlencode(
        {
            "id": "ICSA,IC4WSA",
            "vintage_date": vintage + "," + vintage,
            "cosd": str(d - timedelta(days=112)),
            "coed": str(d - timedelta(days=1)),
        }
    )


def load_inputs(folder, row, capture):
    global _last
    prefix = folder / row["event_ticker"]
    bodyfile = prefix.with_suffix(".csv.gz")
    receiptfile = prefix.with_suffix(".json")
    url = query(row)
    if not capture and receiptfile.exists() and not bodyfile.exists():
        failed = json.loads(receiptfile.read_bytes())
        if failed.get("error") and failed.get("url") == url:
            return None, failed
    if not (bodyfile.exists() and receiptfile.exists()):
        if not capture:
            raise FileNotFoundError(bodyfile)
        for attempt in range(4):
            with _LOCK:
                time.sleep(max(0, _last + 0.4 - time.monotonic()))
                _last = time.monotonic()
            sent = time.time()
            try:
                with urlopen(
                    Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0"}),
                    timeout=12,
                ) as res:
                    body = res.read(65001)
                    ht = res.headers.get("Date")
                    status = res.status
                recv = time.time()
                if len(body) > 65000 or not body.startswith(b"observation_date,"):
                    raise ValueError("unexpected ALFRED response")
                break
            except (OSError, HTTPException, ValueError) as exc:
                if attempt == 3:
                    failure = {
                        "url": url,
                        "sent": sent,
                        "received": time.time(),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                    write(receiptfile, failure)
                    return None, failure
                time.sleep(2**attempt)
        packed(bodyfile, gzip.compress(body, mtime=0))
        write(
            receiptfile,
            {
                "url": url,
                "http_status": status,
                "http_date": ht,
                "sent": sent,
                "received": recv,
                "raw_sha256": digest(body),
            },
        )
    data = gzip.decompress(bodyfile.read_bytes())
    receipt = json.loads(receiptfile.read_bytes())
    if digest(data) != receipt["raw_sha256"] or receipt["url"] != url:
        raise ValueError("pinned source hash or query mismatch")
    return data.decode("ascii"), {
        **receipt,
        "raw_file": "source-inputs/" + folder.name + "/" + bodyfile.name,
    }


def decode(row, raw, receipt):
    result = {
        **row,
        "observation_date": None,
        "last_claims": None,
        "four_week": None,
        "source": receipt,
        "source_name": "ALFRED ICSA + IC4WSA, same real-time vintage, United States, seasonally adjusted persons",
        "observed_last_claims_date": None,
        "observed_four_week_date": None,
        "observation_age_at_decision_days": None,
        "weeks_older_than_expected": None,
        "reason": None,
    }
    if raw is None:
        result["reason"] = "source unavailable"
        return result
    lines = csv.reader(io.StringIO(raw))
    v = row["asof_date"].replace("-", "")
    if next(lines, []) != ["observation_date", "ICSA_" + v, "IC4WSA_" + v]:
        raise ValueError(
            "ALFRED returned a different vintage for one or both indicators"
        )
    col = [{}, {}]
    for fields in lines:
        if len(fields) != 3:
            raise ValueError("unexpected ALFRED columns")
        day = date.fromisoformat(fields[0])
        if day.weekday() != 5 or day >= date.fromisoformat(
            row["scheduled_survey_week_ending"]
        ):
            raise ValueError("source included a target or misaligned observation")
        for c, value in enumerate(fields[1:]):
            if value in ("", "."):
                continue
            n = Decimal(value)
            if n <= 0 or n != n.to_integral_value():
                raise ValueError("unexpected non-integral number of persons")
            if day in col[c] and col[c][day] != int(n):
                raise ValueError("conflicting source observations")
            col[c][day] = int(n)
    latest = [max(x, default=None) for x in col]
    result["observed_last_claims_date"] = str(latest[0]) if latest[0] else None
    result["observed_four_week_date"] = str(latest[1]) if latest[1] else None
    if None in latest or latest[0] != latest[1]:
        result["reason"] = "missing or unaligned most recent available series rows"
        return result
    asof = latest[0]
    lag = (date.fromisoformat(row["expected_previous_week_ending"]) - asof).days
    if lag < 0 or lag % 7:
        raise ValueError("unexpected earlier-period gap")
    result.update(
        observation_date=str(asof),
        last_claims=col[0][asof],
        four_week=col[1][asof],
        weeks_older_than_expected=lag // 7,
        observation_age_at_decision_days=(
            date.fromisoformat(row["decision_et"][:10]) - asof
        ).days,
    )
    result["reason"] = (
        "latest publicly available aligned vintage observation"
        if lag == 0
        else "stale but latest reported aligned vintage observation"
    )
    if not row["week_label_matches_release_calendar"]:
        result["reason"] += (
            "; event heading says June 12 but its primary contract rule names June 7"
        )
    return result


def decision_day_check(base, row, capture):
    # Compare only previous survey weeks. This audit cannot replace either
    # forecast input: an end-of-day vintage does not prove a 10 a.m. receipt.
    same = {**row, "asof_date": row["decision_et"][:10]}
    raw, receipt = load_inputs(base / "alfred-decision-day-audit", same, capture)
    if raw is None:
        return {
            "date": same["asof_date"],
            "changed": None,
            "reason": "diagnostic source unavailable",
            "reference": receipt,
        }
    check = decode(same, raw, receipt)
    keys = ("observation_date", "last_claims", "four_week")
    return {
        "date": same["asof_date"],
        "changed": any(check[k] != row[k] for k in keys),
        "used_in_forecast": False,
        "reason": "compares only prior weeks at end of decision day; intraday publication time unknown",
        "source_sha256": receipt["raw_sha256"],
        "raw_file": "source-inputs/alfred-decision-day-audit/"
        + row["event_ticker"]
        + ".csv.gz",
    }


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("mode", choices=["capture", "replay"])
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--catalog", type=Path, default=ORIGINAL)
    opt = parser.parse_args()
    base = opt.out / "source-inputs"
    if opt.mode == "capture" and not (base / "catalog-frozen.json.gz").exists():
        b = opt.catalog.read_bytes()
        packed(base / "catalog-frozen.json.gz", b)
        write(
            base / "catalog-frozen-receipt.json",
            {
                "copied_from": str(ORIGINAL),
                "file_sha256": digest(b),
                "raw_sha256": digest(gzip.decompress(b)),
            },
        )
    cat = (base / "catalog-frozen.json.gz").read_bytes()
    ref = json.loads((base / "catalog-frozen-receipt.json").read_bytes())
    if digest(cat) != ref["file_sha256"]:
        raise ValueError("catalog cache hash mismatch")
    entries = json.loads(gzip.decompress(cat))
    if entries.get("cursor"):
        raise ValueError("unconsumed catalog cursor")
    ids = [ident for r in entries["events"] if (ident := identity(r)) is not None]
    if len(ids) != 67 or len({r["event_ticker"] for r in ids}) != 67:
        raise ValueError("original 67-event cohort failed")

    def get(row):
        raw, receipt = load_inputs(base / "alfred", row, opt.mode == "capture")
        return decode(row, raw, receipt)

    if opt.mode == "capture":
        with ThreadPoolExecutor(3) as ex:
            rows = list(ex.map(get, ids))
    else:
        rows = [get(q) for q in ids]

    def audit(row):
        return decision_day_check(base, row, opt.mode == "capture")

    with ThreadPoolExecutor(3) as pool:
        audit_rows = list(pool.map(audit, rows))
    for row, diagnostic in zip(rows, audit_rows):
        row["decision_day_vintage_audit"] = diagnostic
        row["calendar_note"] = (
            "Thanksgiving-week Wednesday release"
            if row["release_date"] == "2026-11-25"
            else "holiday-week Wednesday release"
            if row["release_date"] in ("2025-12-24", "2025-12-31")
            else "DOL suspended releases scheduled October 2 to November 13 2025; previous public observation was available"
            if row["release_date"] == "2025-10-02"
            else None
        )
    write(opt.out / "forecasts.json", {v["event_ticker"]: v for v in rows})
    print(
        f"{len(rows)} events; {sum(r['observation_date'] is not None for r in rows)} paired source rows; {sum((r['weeks_older_than_expected'] or 0) > 0 for r in rows)} stale"
    )
    for r in rows:
        if (
            r["weeks_older_than_expected"] != 0
            or not r["week_label_matches_release_calendar"]
        ):
            print(
                r["event_ticker"],
                r["observation_date"],
                r["weeks_older_than_expected"],
                r["reason"],
            )


if __name__ == "__main__":
    main()
