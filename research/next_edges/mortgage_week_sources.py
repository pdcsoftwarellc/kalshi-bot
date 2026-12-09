"""Public source receipts for the Dec 9/10 mortgage watch and Dec 2/3 validation.

The target is the Thursday contract date. observe_mba also accepts the Wednesday
release date. A successful receipt is immutable for its week and kind. The local
receive clock is when this observer first finished reading the supporting bytes.
"""

import csv
import fcntl
import gzip
import hashlib
import html
import io
import json
import os
import re
import tempfile
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
THURSDAYS = {date(2026, 12, 3), date(2026, 12, 10)}
CALENDAR = "https://tradingeconomics.com/united-states/mortgage-rate"
PMMS = "https://www.freddiemac.com/pmms"
PERCENT = r"(\d{1,2}\.\d{2})"
LIMIT = 2_500_000
ALLOWED = {
    "www.mba.org": r"/news-and-research/newsroom/news/2026/12/(?:02|09)/mortgage-applications-(?:increase|decrease|unchanged)-in-latest-mba-weekly-survey/?",
    "tradingeconomics.com": r"/united-states/mortgage-rate/?",
    "www.freddiemac.com": r"/pmms(?:/archive)?/?",
    "alfred.stlouisfed.org": r"/graph/alfredgraph\.csv",
}


def _allowed(url):
    u = urlsplit(url)
    return (
        u.scheme == "https"
        and u.netloc in ALLOWED
        and re.fullmatch(ALLOWED[u.netloc], u.path)
        and (not u.query or u.netloc == "alfred.stlouisfed.org")
    )


class _PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_method() != "GET" or not _allowed(newurl):
            raise URLError("redirect outside allowed public source")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _once(path, data):
    """Link complete bytes once, including when two observer processes overlap."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = f.name
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            os.unlink(tmp)


def _encoded(obj):
    return (json.dumps(obj, sort_keys=True, indent=2) + "\n").encode()


def _request(root, url):
    if not _allowed(url):
        raise ValueError("outside public source allowlist")
    host = urlsplit(url).netloc
    # An official Web Application Firewall can block this collector. A cached 403
    # suppresses repeat requests to the same host and week for 15 minutes.
    blocker = root / "blocked" / host / str(int(time.time() // 900))
    if blocker.exists():
        return None
    started = time.time_ns()
    status = None
    err = None
    source_date = final_url = None
    data = b""
    try:
        req = Request(
            url,
            method="GET",
            headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "identity"},
        )
        try:
            response = build_opener(_PublicRedirect).open(req, timeout=4)
        except HTTPError as exc:
            response = exc
        with response:
            status = response.status
            final_url = response.geturl()
            if not _allowed(final_url) or urlsplit(final_url).netloc != host:
                raise URLError("response outside the requested publisher")
            source_date = response.headers.get("Date")
            data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            err = "oversize response, archived prefix only"
    except (URLError, OSError, HTTPException, ValueError) as exc:
        err = type(exc).__name__ + ": " + str(exc)
    ended = time.time_ns()
    digest = hashlib.sha256(data).hexdigest()
    body = root / "bodies" / (digest + ".gz")
    _once(body, gzip.compress(data, mtime=0))
    receipt = (
        root
        / "requests"
        / f"{started}-{os.getpid()}-{hashlib.sha256(url.encode()).hexdigest()[:10]}.json"
    )
    meta = {
        "url": url,
        "final_url": final_url,
        "status": status,
        "sent": started / 1e9,
        "received": ended / 1e9,
        "server_date": source_date,
        "sha256": digest,
        "body": str(body.relative_to(root)),
        "error": err,
    }
    _once(receipt, _encoded(meta))
    if status == 403:
        _once(blocker, _encoded({"receipt": str(receipt.relative_to(root))}))
    if status != 200 or err:
        return None
    return data.decode("utf-8-sig", errors="replace"), {
        **meta,
        "receipt": str(receipt.relative_to(root)),
    }


def _text(value):
    value = re.sub(
        r"<(script|style)\b[^>]*>.*?</\1>", " ", value, flags=re.IGNORECASE | re.DOTALL
    )
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())


def _rate(value):
    m = re.fullmatch(PERCENT + r"\s*%", value)
    return m[1] if m and 0 < Decimal(m[1]) < 30 else None


def _date_pattern(day):
    return day.strftime("%B") + rf"\s+0?{day.day},\s*{day.year}"


def _mba_issuer(source, day):
    txt = _text(source)
    issue = re.search(
        r"WASHINGTON,?\s+D\.?C\.?\s*\(?" + _date_pattern(day) + r"\)?",
        txt,
        re.IGNORECASE,
    )
    week = re.search(
        r"week ending\s+(?:Friday,?\s*)?" + _date_pattern(day - timedelta(days=5)),
        txt,
        re.IGNORECASE,
    )
    if not issue or not week:
        return None
    a = r"average contract interest rate for 30[-– ]year fixed[-– ]rate mortgages with conforming loan balances?\s*\([^)]{1,75}\)\s*"
    pattern = (
        a
        + r"(?:(increased|decreased) to\s+"
        + PERCENT
        + r"\s*percent from\s+"
        + PERCENT
        + r"\s*percent|(?:remained|was) unchanged at\s+"
        + PERCENT
        + r"\s*percent)"
    )
    matches = re.findall(pattern, txt, re.IGNORECASE)
    if len(set(matches)) != 1:
        return None
    direction, current, prev, unchanged = matches[0]
    if unchanged:
        current = prev = unchanged
    if not _rate(current + "%") or not _rate(prev + "%"):
        return None
    if direction and (
        Decimal(current) == Decimal(prev)
        or (Decimal(current) > Decimal(prev)) != (direction.lower() == "increased")
    ):
        return None
    return {
        "current": current,
        "previous": prev,
        "evidence": "Issuer's dated 30-year conforming contract-rate paragraph and preceding survey week",
        "source_kind": "MBA dated press release",
    }


def _calendar(source, day):
    survey_end = day - timedelta(days=5)
    observed = []
    for row in re.findall(r"<tr\b[^>]*>.*?</tr>", source, re.DOTALL | re.IGNORECASE):
        if (
            "MBA 30-Year Mortgage Rate" not in row
            or 'data-category="Mortgage Rate"' not in row
        ):
            continue
        cells = re.findall(r"<td\b([^>]*)>(.*?)</td>", row, re.DOTALL | re.IGNORECASE)
        if not cells or _text(cells[0][1]) != day.isoformat():
            continue
        values = {}
        for attrs, text in cells:
            m = re.search(
                r"\bid\s*=\s*['\x22](actual|previous|reference)['\x22]",
                attrs,
                re.IGNORECASE,
            )
            if m:
                values[m[1].lower()] = _text(text)
        if values.get("reference", "").lower() != survey_end.strftime("%b/%d").lower():
            continue
        pair = (_rate(values.get("actual", "")), _rate(values.get("previous", "")))
        if all(pair):
            observed.append(pair)
    if len(set(observed)) != 1:
        return None
    current, prev = observed[0]
    return {
        "current": current,
        "previous": prev,
        "evidence": f"MBA 30-Year Mortgage Rate | {day} | survey ended {survey_end} | actual {current}% | previous {prev}%",
        "source_kind": "Trading Economics dated MBA release row",
    }


def _freddie_current(source, day):
    matches = re.findall(
        r"(?:The\s+)?30[-– ]year (?:fixed[-– ]rate mortgage|FRM)\s+averaged\s+"
        + PERCENT
        + r"%\s+as of\s+"
        + _date_pattern(day)
        + r"\b",
        _text(source),
        re.IGNORECASE,
    )
    if len(set(matches)) != 1 or not _rate(matches[0] + "%"):
        return None
    return {
        "rate": matches[0],
        "evidence": f"Freddie Mac dated 30-year PMMS release sentence, {day}, {matches[0]}%",
        "source_kind": "Freddie Mac current release",
        "first_print_basis": "dated issuer release, first local observation",
    }


def _freddie_table(source, day):
    block = re.search(
        r"<strong\b[^>]*>\s*"
        + _date_pattern(day)
        + r"\s*</strong>\s*</p>\s*<table\b[^>]*>(.*?)</table>",
        source,
        re.DOTALL | re.IGNORECASE,
    )
    if not block:
        return None
    headers = [
        _text(x)
        for x in re.findall(
            r"<th(?:\s+[^>]*)?>(.*?)</th>", block[1], re.DOTALL | re.IGNORECASE
        )
    ]
    if headers[:3] != ["", "30-Yr FRM", "15-Yr FRM"]:
        return None
    m = re.search(
        r"<th[^>]*>\s*Average Rates\s*</th>\s*<td[^>]*>(.*?)</td>",
        block[1],
        re.DOTALL | re.IGNORECASE,
    )
    val = _rate(_text(m[1])) if m else None
    if not val:
        return None
    return {
        "rate": val,
        "evidence": f"Official dated PMMS archive table, 30-Yr FRM, {day}",
        "source_kind": "Freddie Mac dated archive",
        "first_print_basis": "first locally observed official archive value, revision history unknown",
    }


def _vintage_url(day):
    return "https://alfred.stlouisfed.org/graph/alfredgraph.csv?" + urlencode(
        {
            "id": "MORTGAGE30US",
            "cosd": str(day),
            "coed": str(day),
            "vintage_date": str(day),
        }
    )


def _alfred(source, day):
    rows = list(csv.reader(io.StringIO(source)))
    if len(rows) != 2 or rows[0] != [
        "observation_date",
        "MORTGAGE30US_" + day.strftime("%Y%m%d"),
    ]:
        return None
    if len(rows[1]) != 2 or rows[1][0] != str(day) or not _rate(rows[1][1] + "%"):
        return None
    return {
        "rate": rows[1][1],
        "evidence": f"MORTGAGE30US actual release-day vintage and observation date {day}",
        "source_kind": "ALFRED release-day vintage",
        "first_print_basis": "same-day vintage, within-day revision history unknown",
    }


def _observe(root, day, kind, urls):
    if datetime.now(ET).date() < day:
        return None
    folder = Path(root) / "mortgage-week-sources" / str(day) / kind
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".observe.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        return _first(folder, day, urls)


def _first(folder, day, urls):
    found = folder / "first-observation.json"
    if found.exists():
        return json.loads(found.read_bytes())
    for url, parser in urls:
        raw = _request(folder, url)
        if not raw:
            continue
        text, meta = raw
        parsed = parser(text, day)
        if parsed:
            result = {
                **parsed,
                "release_date": str(day),
                "url": url,
                "urls": [url],
                "provenance": {
                    "kind": parsed["source_kind"],
                    "requested": url,
                    "final_url": meta["final_url"],
                    "date_basis": "target source release date on page or release-day vintage",
                    "clock_basis": "local completion of public GET",
                    "first_print_basis": parsed.get("first_print_basis"),
                },
                "received": meta["received"],
                "sent": meta["sent"],
                "sha256": meta["sha256"],
                "receipt_path": str(folder / meta["receipt"]),
                "body_path": str(folder / meta["body"]),
                "retrospective_read": datetime.fromtimestamp(
                    meta["received"], ET
                ).date()
                > day,
            }
            _once(found, _encoded(result))
            return json.loads(found.read_bytes())
    return None


def observe_mba(raw_root: Path, target: date) -> dict | None:
    """Read the Wednesday release feeding the fixed Thursday, or None."""
    issue = target - timedelta(days=1) if target.weekday() == 3 else target
    if issue.weekday() != 2 or issue + timedelta(days=1) not in THURSDAYS:
        return None
    prefix = (
        "https://www.mba.org/news-and-research/newsroom/news/"
        + issue.strftime("%Y/%m/%d")
        + "/mortgage-applications-"
    )
    urls = [
        (prefix + s + "-in-latest-mba-weekly-survey", _mba_issuer)
        for s in ("increase", "decrease", "unchanged")
    ]
    return _observe(raw_root, issue, "mba", [*urls, (CALENDAR, _calendar)])


def observe_freddie(raw_root: Path, target: date) -> dict | None:
    """Read the dated primary survey result. The provenance identifies fallbacks."""
    if target not in THURSDAYS:
        return None
    return _observe(
        raw_root,
        target,
        "freddie",
        [
            (PMMS, _freddie_current),
            (_vintage_url(target), _alfred),
            (PMMS + "/archive", _freddie_table),
        ],
    )
