"""Verify first weekly seasonally adjusted initial-claims prints after coverage registration."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import random
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from research.next_edges.claims_sources import packed, write

OUT = Path("research/results/claims-coverage")
RAW = Path("data/raw/claims-first-prints-20261208")
PILOT = {"2026-11-12", "2026-11-19", "2026-11-25", "2026-12-03"}
LAPSE = "2025-10-02"
_locks = {h: threading.Lock() for h in ("alfred.stlouisfed.org", "oui.doleta.gov")}
_last = {}
ET = ZoneInfo("America/New_York")


def sha(body):
    return hashlib.sha256(body).hexdigest()


def get_public(url, folder, name, capture):
    path = folder / (name + ".gz")
    receipt_path = folder / (name + ".json")
    if not receipt_path.exists():
        if not capture:
            raise FileNotFoundError(receipt_path)
        host = urlsplit(url).netloc
        for n in range(4):
            with _locks[host]:
                time.sleep(max(0, _last.get(host, 0) + 0.45 - time.monotonic()))
                _last[host] = time.monotonic()
            st = time.time()
            try:
                req = Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0"})
                try:
                    response = urlopen(req, timeout=12)
                except HTTPError as exc:
                    response = exc
                with response:
                    body = response.read(4_000_001)
                    headers = response.headers
                    status = response.status
                if len(body) > 4_000_000:
                    raise ValueError("oversize response")
                if status in (429, 500, 502, 503, 504) and n < 3:
                    time.sleep(2**n)
                    continue
                rec = {
                    "url": url,
                    "http_status": status,
                    "http_date": headers.get("Date"),
                    "sent": st,
                    "received": time.time(),
                    "sha256": sha(body),
                }
                packed(path, gzip.compress(body, mtime=0))
                write(receipt_path, rec)
                break
            except (OSError, HTTPException) as exc:
                if n == 3:
                    write(
                        receipt_path,
                        {
                            "url": url,
                            "http_status": None,
                            "error": str(exc),
                            "sent": st,
                            "received": time.time(),
                        },
                    )
                else:
                    time.sleep(2**n)
    rec = json.loads(receipt_path.read_bytes())
    if rec["url"] != url:
        raise ValueError("cache URL mismatch")
    if "sha256" not in rec:
        return None, rec
    data = gzip.decompress(path.read_bytes())
    if sha(data) != rec["sha256"]:
        raise ValueError("raw hash mismatch")
    return data if rec["http_status"] == 200 else None, rec


def extract_dol(txt, target, week):
    norm = " ".join(txt.split())
    date_pattern = r"([A-Za-z]+),?\s+([A-Za-z]+)\s+(\d{1,2}),\s+(\d{4})"
    clock = re.search(
        r"EMBARGOED UNTIL\s+(\d{1,2}:\d{2})\s*([AP])\.?M\.?\s*\(Eastern\)\s*"
        + date_pattern,
        norm,
        re.IGNORECASE,
    )
    if not clock:
        return {"matched": False, "reason": "dated embargo header unavailable"}
    wday, mon, num, year = clock[3], clock[4], clock[5], clock[6]
    d = datetime.strptime(
        f"{mon} {num} {year} {clock[1]} {clock[2]}M", "%B %d %Y %I:%M %p"
    ).replace(tzinfo=ET)
    if d.date() != target or d.strftime("%A").lower() != wday.lower():
        return {"matched": False, "reason": "DOL publication date mismatch"}
    word = r"In the week ending\s+([A-Za-z]+)\s+(\d{1,2})(?:,\s*(\d{4}))?,\s*the advance figure for seasonally adjusted initial claims was\s+([\d,]+)"
    wr = re.search(word, norm, re.IGNORECASE)
    if not wr:
        return {"matched": False, "reason": "advance seasonally adjusted figure absent"}
    y = int(wr[3]) if wr[3] else week.year
    period = datetime.strptime(f"{wr[1]} {wr[2]} {y}", "%B %d %Y").date()
    value = int(wr[4].replace(",", ""))
    if week != period or value <= 0:
        return {
            "matched": False,
            "reason": "DOL reference week or numerical value mismatch",
        }
    return {
        "matched": True,
        "release_date": str(d.date()),
        "embargo_et": d.isoformat(),
        "observation_date": str(period),
        "advance_claims": value,
        "measure": "advance figure for seasonally adjusted initial claims",
        "page": 1,
    }


def extract_alfred(data, target, week):
    lines = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    if not lines or lines[0] != [
        "observation_date",
        "ICSA_" + target.strftime("%Y%m%d"),
    ]:
        raise ValueError("ALFRED release-day header mismatch")
    valid = []
    for row in lines[1:]:
        if len(row) != 2 or date.fromisoformat(row[0]) > week:
            raise ValueError("ALFRED returned a future or invalid period")
        if row[0] != str(week):
            # ALFRED can return its full earlier history for an empty range.
            # No vintage value is inferred from a previous observation.
            continue
        if row[1] not in ("", "."):
            if not re.fullmatch(r"[1-9]\d*", row[1]):
                raise ValueError("invalid ICSA count")
            valid.append(int(row[1]))
    if len(valid) > 1:
        raise ValueError("duplicate ALFRED row")
    return valid[0] if valid else None


def one(fc, out, raw, capture, verify_pdf=False):
    target = date.fromisoformat(fc["release_date"])
    week = date.fromisoformat(fc["scheduled_survey_week_ending"])
    ticker = fc["event_ticker"]
    inputs = out / "outcome-inputs"
    pdf_url = f"https://oui.doleta.gov/press/{target.year}/{target:%m%d%y}.pdf"
    csv_url = "https://alfred.stlouisfed.org/graph/alfredgraph.csv?" + urlencode(
        {
            "id": "ICSA",
            "vintage_date": str(target),
            "cosd": str(week),
            "coed": str(week),
        }
    )
    cached = inputs / "dol" / (ticker + ".json")
    if capture or verify_pdf:
        data, meta = get_public(pdf_url, raw / "dol", ticker, capture)
        parsed = {
            "matched": False,
            "reason": "no dated DOL release document at this endpoint",
        }
        if data is not None and data.startswith(b"%PDF-"):
            from pypdf import PdfReader, __version__

            parsed = extract_dol(
                PdfReader(io.BytesIO(data)).pages[0].extract_text(), target, week
            )
            parsed["extraction_version"] = "pypdf " + __version__
        extract = {
            **meta,
            **parsed,
            "raw_file": f"data/raw/claims-first-prints-20261208/dol/{ticker}.gz",
        }
        if verify_pdf:
            existing = json.loads(cached.read_bytes())
            if {k: v for k, v in existing.items() if k != "extraction_version"} != {
                k: v for k, v in extract.items() if k != "extraction_version"
            }:
                raise ValueError("new DOL parsing disagrees with pinned extraction")
        else:
            write(cached, extract)
    else:
        extract = json.loads(cached.read_bytes())
    if extract["url"] != pdf_url:
        raise ValueError("DOL URL mismatch")
    data, meta = get_public(csv_url, inputs / "alfred", ticker, capture)
    actual = extract_alfred(data, target, week) if data is not None else None
    parsed = extract.get("advance_claims") if extract["matched"] else None
    outcome = None
    if str(target) == LAPSE:
        if parsed is not None or actual is not None:
            raise ValueError("unexpected release-day first value on suspended date")
        status = "no target-date publication during funding lapse"
    elif parsed is not None and actual is not None:
        if parsed != actual:
            raise ValueError("official print and release-day vintage disagree")
        outcome = parsed
        status = "dated DOL advance print and same-day ALFRED agree"
    elif parsed is not None:
        outcome = parsed
        status = "dated DOL advance print only"
    elif actual is not None:
        outcome = actual
        status = "release-day ALFRED only; intraday version unknown"
    else:
        status = "no target-date evidence"
    return {
        "event_ticker": ticker,
        "release_date": str(target),
        "observation_date": str(week),
        "initial_claims": outcome,
        "source_quality": status,
        "original_dol_print_verified": parsed is not None,
        "release_day_alfred_claims": actual,
        "is_preliminary": True if parsed is not None else None,
        "dol": extract,
        "alfred": {**meta, "raw_file": "outcome-inputs/alfred/" + ticker + ".gz"},
        "previously_inspected": str(target) in PILOT,
        "target_week_heading_matches_primary_rule": fc[
            "week_label_matches_release_calendar"
        ],
    }


def maes(outcomes, forecasts):
    result = {}
    for stratum in ("all", "previously inspected", "other historical"):
        rows = [
            r
            for r in outcomes.values()
            if r["initial_claims"] is not None
            and r["original_dol_print_verified"]
            and (
                stratum == "all"
                or r["previously_inspected"] == (stratum == "previously inspected")
            )
        ]
        errs = {"four_week": [], "last_claims": []}
        for r in rows:
            forecasts_row = forecasts[r["event_ticker"]]
            for k, arr in errs.items():
                arr.append(abs(forecasts_row[k] - r["initial_claims"]))
        gaps = [
            control - candidate
            for control, candidate in zip(errs["last_claims"], errs["four_week"])
        ]
        rng = random.Random(1208)
        boot = sorted(
            statistics.mean(rng.choices(gaps, k=len(gaps))) for _ in range(10000)
        )

        def q(values, p):
            ix = (len(values) - 1) * p
            return values[math.floor(ix)] * (1 - (ix % 1)) + values[math.ceil(ix)] * (
                ix % 1
            )

        result[stratum] = {
            "n": len(rows),
            "four_week_mae": statistics.mean(errs["four_week"]),
            "last_claims_mae": statistics.mean(errs["last_claims"]),
            "improvement_in_claimants": statistics.mean(gaps),
            "improvement_ci97_5": [q(boot, 0.0125), q(boot, 0.9875)],
            "candidate_lower_error": sum(x > 0 for x in gaps),
            "equal_error": gaps.count(0),
            "control_lower_error": sum(x < 0 for x in gaps),
        }
    return result


def main():
    ap = argparse.ArgumentParser(__doc__)
    ap.add_argument("mode", choices=("capture", "replay", "verify-pdfs"))
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--raw", type=Path, default=RAW)
    args = ap.parse_args()
    forecasts = json.loads((args.out / "forecasts.json").read_bytes())
    if len(forecasts) != 67:
        raise ValueError("original claims cohort changed")
    with ThreadPoolExecutor(max_workers=5 if args.mode == "capture" else 1) as pool:
        rows = list(
            pool.map(
                lambda r: one(
                    r,
                    args.out,
                    args.raw,
                    args.mode == "capture",
                    args.mode == "verify-pdfs",
                ),
                forecasts.values(),
            )
        )
    outcome = {r["event_ticker"]: r for r in rows}
    write(args.out / "outcomes.json", outcome)
    study = maes(outcome, forecasts)
    write(args.out / "outcome-mae.json", study)
    print(
        "rows",
        len(rows),
        "official",
        sum(r["original_dol_print_verified"] for r in rows),
        "missing",
        sum(r["initial_claims"] is None for r in rows),
    )
    print(json.dumps(study["all"]))


if __name__ == "__main__":
    main()
