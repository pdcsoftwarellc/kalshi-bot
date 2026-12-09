"""Read-only ERCOT source archives, hourly edition parser, first-release and Kalshi book utilities."""

import csv
import io
import json
import re
import time
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

if __package__:
    from .nba_store import Store as Store, utc as utc, ts as ts
    from .nba_rules import taker_fee
else:
    from nba_store import Store as Store, utc as utc, ts as ts
    from nba_rules import taker_fee

CT = ZoneInfo("America/Chicago")
D = Decimal
SERIES = "KXTXERCOTPEAKD"
BASE = "https://external-api.kalshi.com/trade-api/v2"
DISPLAY = "https://www.ercot.com/content/cdr/html/actual_loads_of_forecast_zones.html"
CATALOG = "https://www.ercot.com/misapp/servlets/IceDocListJsonWS"
DOWNLOAD = "https://www.ercot.com/misdownload/servlets/mirDownload"
DEFAULT = Path.home() / "code/kalshi-bot/data/raw/edge-forward-ercot-v1"


def event_for(day):
    return SERIES + "-" + (day + timedelta(days=1)).strftime("%y%b%d").upper()


def calendar(timestamp):
    return datetime.fromtimestamp(timestamp, CT).date()


class Public:
    def __init__(self, st):
        self.st = st
        st.db.execute(
            "CREATE TABLE IF NOT EXISTS http_headers(request_id INTEGER PRIMARY KEY, last_modified TEXT, etag TEXT)"
        )
        self.last_get = 0
        self.retry = 0

    def get(self, stage, url, params=(), deadline=None):
        kalshi = url.startswith(BASE + "/")
        if kalshi:
            path = url.removeprefix(BASE)
            if not re.fullmatch(
                r"/(?:markets(?:/KXTXERCOTPEAKD-[A-Z0-9-]+(?:/orderbook)?)?|historical/(?:cutoff|markets/KXTXERCOTPEAKD-[A-Z0-9-]+)|series/(?:KXTXERCOTPEAKD|fee_changes)|events/fee_changes)",
                path,
            ):
                raise ValueError("public market GET outside allowlist")
        elif url not in (CATALOG, DOWNLOAD, DISPLAY):
            raise ValueError("unknown public ERCOT endpoint")
        if isinstance(params, dict):
            params = list(params.items())
        wait = (
            max(0, self.last_get + 0.5 - time.monotonic(), self.retry - time.time())
            if kalshi
            else 0
        )
        if deadline and time.time() + wait >= deadline:
            raise TimeoutError("request deadline")
        if wait:
            time.sleep(wait)
        sent = time.time()
        if kalshi:
            self.last_get = time.monotonic()
        headers = {}
        try:
            with urlopen(
                Request(
                    url + ("?" + urlencode(params) if params else ""),
                    headers={"User-Agent": "KalshiBot-ReadOnly-Research/1"},
                    method="GET",
                ),
                timeout=min(8, max(0.1, deadline - sent)) if deadline else 8,
            ) as response:
                raw = response.read()
                headers = response.headers
                code = response.status
        except HTTPError as exc:
            raw = exc.read()
            headers = exc.headers
            code = exc.code
        except Exception as exc:
            self.st.receipt(
                stage, sent, time.time(), url, params, 0, str(exc).encode(), {}
            )
            raise
        received = time.time()
        ref = self.st.receipt(stage, sent, received, url, params, code, raw, headers)
        with self.st.db:
            self.st.db.execute(
                "INSERT INTO http_headers VALUES(?,?,?)",
                (ref["id"], headers.get("Last-Modified"), headers.get("ETag")),
            )
        ref.update(
            server_date=headers.get("Date"),
            last_modified=headers.get("Last-Modified"),
            age=headers.get("Age"),
        )
        if code == 429 and kalshi:
            self.retry = received + 3
        if code == 404:
            return None, ref
        if code != 200:
            raise ValueError(f"GET {url} HTTP {code}, receipt {ref['id']}")
        if deadline and received > deadline:
            raise TimeoutError(f"late receipt {ref['id']}")
        return raw, ref

    def json(self, stage, path, params=(), deadline=None):
        raw, ref = self.get(stage, BASE + path, params, deadline)
        return json.loads(raw) if raw is not None else None, ref

    def pages(self, stage, path, params, key):
        q = dict(params)
        seen = set()
        rows = []
        refs = []
        while True:
            j, ref = self.json(stage, path, q)
            if not j or not isinstance(j.get(key), list):
                raise ValueError("invalid public listing")
            refs.append(ref)
            rows += j[key]
            c = j.get("cursor")
            if not c:
                return rows, refs
            if c in seen:
                raise ValueError("duplicate pagination cursor")
            seen.add(c)
            q["cursor"] = c


def parse_display(raw, day):
    html = raw.decode()
    label = re.search(r"Last Date and Time:\s*([^<]+)", html)
    if not label:
        raise ValueError("missing edition label")
    issued = datetime.strptime(label[1].strip(), "%b %d, %Y %H:%M").replace(tzinfo=CT)
    vals = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.I | re.S):
        cells = [
            re.sub(r"<[^>]+>", "", c).strip()
            for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.I | re.S)
        ]
        if len(cells) != 7 or cells[0] != day.strftime("%m/%d/%Y") or not cells[6]:
            continue
        h = cells[1]
        if h in vals:
            raise ValueError("duplicate operating hour")
        vals[h] = str(D(cells[6].replace(",", "")))
    return issued, vals


def first_csv(api, day):
    raw, cat = api.get("official-catalog", CATALOG, {"reportTypeId": 14836})
    docs = [
        x["Document"] for x in json.loads(raw)["ListDocsByRptTypeRes"]["DocumentList"]
    ]
    # The document name dates publication. The CSV OperDay identifies the operating day.
    # A rolling index that no longer spans the start cannot prove which version was first.
    archive_days = [
        calendar(ts(x["PublishDate"]))
        for x in docs
        if x.get("FriendlyName") == "ACTUALSYSLOADFZNP6346_csv"
    ]
    if not archive_days or min(archive_days) > day:
        raise ValueError(
            "ERCOT catalog no longer covers the first possible publication"
        )
    candidates = sorted(
        (
            x
            for x in docs
            if x.get("FriendlyName") == "ACTUALSYSLOADFZNP6346_csv"
            and ((day + timedelta(days=1)) <= calendar(ts(x["PublishDate"])))
        ),
        key=lambda x: (ts(x["PublishDate"]), x["DocID"]),
    )
    tried = []
    for doc in candidates:
        data, ref = api.get(
            "official-document",
            DOWNLOAD,
            {"mimic_duns": "cdr", "doclookupId": doc["DocID"]},
        )
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if len(z.namelist()) != 1:
                raise ValueError("unexpected ERCOT zip")
            rows = list(
                csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig")))
            )
        tried.append(
            {"document": doc["DocID"], "published": doc["PublishDate"], "receipt": ref}
        )
        if {r["OperDay"] for r in rows} != {day.strftime("%m/%d/%Y")}:
            continue
        vals = {r["HourEnding"].replace(":", ""): r["TOTAL"] for r in rows}
        if (
            set(vals) != {f"{h:02d}00" for h in range(1, 25)}
            or len(rows) != 24
            or not all(vals.values())
        ):
            continue
        peak = max(map(D, vals.values()))
        return {
            "catalog": cat,
            "checked": tried,
            "document": doc["DocID"],
            "published": doc["PublishDate"],
            "received": ref["received"],
            "receipt": ref["id"],
            "hours": vals,
            "peak_mw": str(peak),
            "peak_hours": [k for k, v in vals.items() if D(v) == peak],
        }
    return None


def settlement(api, ticker):
    cut, cr = api.json("cutoff", "/historical/cutoff")
    bound = ts(cut["market_settled_ts"])
    obj, ref = api.json("settlement", "/markets/" + ticker)
    if (
        not obj
        or obj["market"].get("settlement_ts")
        and ts(obj["market"]["settlement_ts"]) < bound
    ):
        obj, ref = api.json("settlement", "/historical/markets/" + ticker)
    if not obj:
        return None
    m = obj["market"]
    if m["ticker"] != ticker:
        raise ValueError("settlement mismatch")
    if m.get("settlement_value_dollars") is None or not m.get("settlement_ts"):
        return None
    cents = D(m["settlement_value_dollars"]) * 100
    if not 0 <= cents <= 100:
        raise ValueError("invalid settlement")
    return {
        "ticker": ticker,
        "payout_cents": str(cents),
        "settled_utc": m["settlement_ts"],
        "result": m.get("result"),
        "close_utc": m["close_time"],
        "expiration_value": m.get("expiration_value"),
        "receipt": ref,
        "cutoff_request": cr["id"],
        "market_cutoff": cut["market_settled_ts"],
    }


def matched_hours(pre, final):
    official = final["hours"]
    labels = sorted(pre.keys() & official.keys())
    delta = {k: str(D(official[k]) - D(pre[k])) for k in labels}
    returned = max((D(official[k]) for k in labels), default=None)
    return {
        "paired_hours": len(labels),
        "changed_hours": sum(D(v) != 0 for v in delta.values()),
        "official_minus_preliminary_mw": delta,
        "largest_downward_revision_mw": str(min([D(0), *map(D, delta.values())])),
        "largest_upr_revision_mw": str(max([D(0), *map(D, delta.values())])),
        "matched_window_final_peak_mw": str(returned) if returned is not None else None,
    }


def normalized_listing(api, day):
    e = event_for(day)
    ms, refs = api.pages(
        "listing", "/markets", {"event_ticker": e, "limit": 1000}, "markets"
    )
    allowed = []
    for m in ms:
        t = m["ticker"]
        if m["event_ticker"] != e or not t.startswith(e + "-T"):
            raise ValueError("unexpected threshold or event")
        strike = D(t.rpartition("-T")[2])
        if m.get("strike_type") != "greater" or D(str(m["floor_strike"])) != strike:
            raise ValueError("ambiguous threshold")
        rule = m.get("rules_secondary") or ""
        date_label = day.strftime("%B ") + str(day.day) + day.strftime(", %Y")
        terms = (
            "first complete",
            "actual system load by forecast zone",
            date_label.lower() + " operating day",
            "without rounding",
            "later revisions",
        )
        if (
            not all(x in rule.lower() for x in terms)
            or " is above " not in (m.get("rules_primary") or "").lower()
        ):
            raise ValueError("unmatched settlement language")
        allowed.append(
            {
                k: m.get(k)
                for k in (
                    "ticker",
                    "event_ticker",
                    "floor_strike",
                    "open_time",
                    "close_time",
                    "status",
                    "fee_waiver_expiration_time",
                )
            }
        )
    if len({q["ticker"] for q in allowed}) != len(allowed):
        raise ValueError("duplicate ticker")
    return {
        "received": refs[-1]["received"],
        "requests": [r["id"] for r in refs],
        "markets": allowed,
    }


def fees(api):
    s, r = api.json("fees", "/series/" + SERIES)
    c, rc = api.json(
        "fees",
        "/series/fee_changes",
        {"series_ticker": SERIES, "show_historical": "true"},
    )
    ov, os = api.pages(
        "fees", "/events/fee_changes", {"limit": 1000}, "event_fee_changes"
    )
    return {
        "received": os[-1]["received"],
        "requests": [q["id"] for q in [r, rc, *os]],
        "values": {
            SERIES: {
                "fee_type": s["series"]["fee_type"],
                "fee_multiplier": s["series"]["fee_multiplier"],
                "changes": c["series_fee_change_arr"],
            },
            "overrides": [v for v in ov if v["event_ticker"].startswith(SERIES + "-")],
        },
    }


def choose(markets, source, when):
    peak = max(map(D, source.values()))
    active = [
        m
        for m in markets
        if m["status"] == "active" and ts(m["open_time"]) <= when < ts(m["close_time"])
    ]
    eligible = [m for m in active if D(str(m["floor_strike"])) <= peak - D(500)]
    return min(
        eligible, key=lambda m: (-D(str(m["floor_strike"])), m["ticker"]), default=None
    )


def market_book(api, market, fee_info, deadline):
    from email.utils import parsedate_to_datetime

    t = market["ticker"]
    j, ref = api.json(
        "direct-depth", "/markets/" + t + "/orderbook", {"depth": 10}, deadline
    )
    if not j or not j.get("orderbook_fp"):
        raise ValueError("missing direct orderbook")
    if (
        not ref.get("server_date")
        or parsedate_to_datetime(ref["server_date"]).timestamp() + 1 < int(ref["sent"])
        or float(ref.get("age") or 0) > 0
    ):
        raise ValueError("stale or unverified book origin date")
    vals = j["orderbook_fp"]
    if not isinstance(vals.get("no_dollars"), list) or not isinstance(
        vals.get("yes_dollars"), list
    ):
        raise ValueError("missing raw direct size field")

    def best(key):
        levels = [(D(p), D(q)) for p, q in vals[key] if D(q) > 0]
        if not levels:
            return None, None
        top = max(p for p, q in levels)
        return top, sum(q for p, q in levels if p == top)

    yes, ys = best("yes_dollars")
    no, ns = best("no_dollars")
    status = {
        "request": ref["id"],
        "sent": ref["sent"],
        "received": ref["received"],
        "bid_cents": str(yes * 100) if yes is not None else None,
        "bid_size": str(ys) if ys is not None else "0",
    }
    if no is None:
        return {**status, "ask_cents": None, "size": "0", "state": "no YES offer"}
    ask = (1 - no) * 100
    status.update(ask_cents=str(ask), size=str(ns))
    if not 0 < ask < 100 or yes is not None and yes * 100 >= ask:
        return {**status, "state": "unknown or crossed book"}
    if ns < 1:
        return {**status, "state": "sub-one-lot ask"}
    if not fee_info or not 0 <= ref["received"] - fee_info["received"] <= 86400:
        return {**status, "state": "missing dated fee"}
    f = taker_fee(fee_info["values"], market, ref["received"], float(ask))
    if f is None:
        return {**status, "state": "missing dated fee"}
    cost = ask + D(str(f))
    return {
        **status,
        "fee_cents": str(f),
        "fee_requests": fee_info["requests"],
        "all_in": str(cost),
        "state": "inside cap" if cost <= 97 else "above cap",
    }
