"""Web idea pilot. Frozen New York forecast-band rule, public reads only."""

import argparse
import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import pages, save, timestamp
from research.daily_fuel_tsa import window_trades
from research.game_edges import cash, dates, execution, flows, intervals, totals
from research.nba_thresholds import paced_client
from research.public_signal_replay import cents, market_candles

RAW = ROOT / "data/raw/forecast-band-2026-12-02"
LEDGER = ROOT / "research/results/2026-12-02-forecast-band.json"
PROTO = ROOT / "research/2026-12-02-web-ideas-protocol.md"
DIGEST = "148f79edd434f59282fbd8cf4e0bf2e2483fb9681af9bf55319edbcebd40d1ac"
START, END = date(2026, 9, 1), date(2026, 10, 31)
NY = ZoneInfo("America/New_York")
STANDARD = timezone(timedelta(hours=-5))
FILES = ("central_park_as_issued_forecast_highs", "central_park_nws_climate_reports")


def read_source(client, filename):
    path = RAW / (filename + ".csv.gz")
    if not path.exists():
        response = client.get(
            "https://kalshireport.com/downloads/2026-11-02/" + path.name, follow_redirects=True
        )
        response.raise_for_status()
        gzip.decompress(response.content)
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(response.content)
    with gzip.open(path, "rt", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def morning(d):
    return int(datetime.combine(d, time(8), NY).timestamp())


def vintages(client):
    highs, reports = (read_source(client, f) for f in FILES)
    forecasts = defaultdict(list)
    cli = defaultdict(list)
    for r in highs:
        d = date.fromisoformat(r["valid_local_date"])
        available = max(timestamp(r[k]) for k in ("snapshot_utc", "wmo_issue_utc", "archive_utc"))
        if morning(d) - 86400 <= available <= morning(d) - 300:
            forecasts[d].append((available, int(r["forecast_daytime_high_f"]), r["bulletin_hash"]))
    chosen = {}
    for d, rows in forecasts.items():
        latest = max(t for t, _, _ in rows)
        match = [r for r in rows if r[0] == latest]
        if len({r[1] for r in match}) == 1:
            chosen[d] = min(match)
    for r in reports:
        d = date.fromisoformat(r["climate_date"])
        published = timestamp(r["report_issue_utc"])
        if (
            datetime.fromtimestamp(published, STANDARD).date() > d
            and r["reported_high_f"].lstrip("-").isdigit()
        ):
            cli[d].append((published, int(r["reported_high_f"])))
    return chosen, cli


def forecast_errors(day, chosen, cli):
    errors = []
    for d in sorted((d for d in cli if d < day and d in chosen), reverse=True):
        available = [p for p in cli[d] if p[0] <= morning(day) - 300]
        if available:
            latest = max(t for t, _ in available)
            values = {v for t, v in available if t == latest}
            if len(values) == 1:
                errors.append(values.pop() - chosen[d][1])
        if len(errors) == 90:
            break
    return errors


def replay(client, day, chosen, cli, cutoffs):
    at = morning(day)
    event = "KXHIGHNY-" + day.strftime("%y%b%d").upper()
    r = {"day": str(day), "event": event, "at": at}
    if day not in chosen:
        return dict(r, skip="missing timely forecast")
    published, point, digest = chosen[day]
    r.update(forecast=point, available=published, bulletin_hash=digest)
    errors = forecast_errors(day, chosen, cli)
    if len(errors) < 60:
        return dict(r, skip="insufficient past errors")
    cutoff = timestamp(cutoffs["market_settled_ts"])
    endpoints = []
    if at < cutoff:
        endpoints.append(("/historical/markets", True))
    if at + 4 * 86400 >= cutoff:
        endpoints.append(("/markets", False))
    bands = {}
    for path, archived in endpoints:
        for m in pages(client, path, "markets", event_ticker=event, limit=100):
            if (
                m["strike_type"] == "between"
                and timestamp(m["open_time"]) <= at < timestamp(m["close_time"])
                and m["floor_strike"] <= point <= m["cap_strike"]
                and m["cap_strike"] - m["floor_strike"] == 1
            ):
                bands[m["ticker"]] = m, archived
    if len(bands) != 1:
        return dict(r, skip="no unique listed two-degree band")
    m, archived = next(iter(bands.values()))
    lo, hi = m["floor_strike"], m["cap_strike"]
    outside = sum(not lo <= point + e <= hi for e in errors)
    ticker = m["ticker"]
    r.update(ticker=ticker, low=lo, high=hi, errors=len(errors), outside=outside)
    bars = [b for b in market_candles(client, ticker, archived, at - 60, at) if b["end_period_ts"] == at]
    if len(bars) != 1:
        return dict(r, skip="no exact close")
    b, a = (cents(bars[0], f) for f in ("yes_bid", "yes_ask"))
    if b is None or a is None or not 0 < b < a < 100 or a - b > 5.000001:
        return dict(r, bid=b, ask=a, skip="quote gate")
    cap = round(100 - b, 4)
    cost = cash(cap, True, grid=1)
    gate = 100 * outside >= (cost + 5) * len(errors)
    end = min(at + 60, int(timestamp(m["close_time"])))
    tape = window_trades(client, ticker, at, end, timestamp(cutoffs["trades_created_ts"]))
    arm = execution("no", cap, tape, ticker)
    assert m["settlement_value_dollars"] is not None and m["settlement_ts"]
    return dict(
        r,
        bid=b,
        ask=a,
        gate=gate,
        candidate=arm if gate else None,
        unfiltered=arm,
        yes_cash=100 * float(m["settlement_value_dollars"]),
        settled=m["settlement_ts"],
        prints=len(tape),
    )


def build():
    with paced_client() as client:
        chosen, cli = vintages(client)
        path = RAW / "cutoffs.json"
        if not path.exists():
            resp = client.get("https://external-api.kalshi.com/trade-api/v2/historical/cutoff")
            resp.raise_for_status()
            save(path, resp.json())
        cutoffs = json.loads(path.read_text())
        with ThreadPoolExecutor(4) as pool:
            rows = list(pool.map(lambda d: replay(client, d, chosen, cli, cutoffs), dates(START, END)))
    save(
        LEDGER,
        {
            "protocol": DIGEST,
            "historical_cutoffs": cutoffs,
            "source_hashes": {f: sha256((RAW / (f + ".csv.gz")).read_bytes()).hexdigest() for f in FILES},
            "rows": rows,
        },
    )


def summarize(rows):
    common = [r for r in rows if "ticker" in r]
    signals = [r for r in rows if r.get("gate")]
    best = max(
        (r for r in signals if flows(r, "candidate")[0]),
        default=None,
        key=lambda r: flows(r, "candidate")[1] - flows(r, "candidate")[0],
    )
    cand = totals(common, "candidate")
    base = totals(common, "unfiltered")
    return {
        "calendar_days": len(rows),
        "eligible": len(common),
        "quotes": sum("gate" in r for r in common),
        "reasons": dict(Counter(r["skip"] for r in rows if "skip" in r)),
        "signals": len(signals),
        "per_signal": totals(signals, "candidate"),
        "candidate": cand,
        "control": base,
        "paired": cand["net_signal"] - base["net_signal"] if common else None,
        "stressed": totals(signals, "candidate", worse=1)["lift"],
        "best_day": best and best["day"],
        "without_best": totals([r for r in signals if r is not best], "candidate")["lift"],
        # The shared paired bootstrap calls its comparator "favorite".
        "interval": intervals([dict(r, favorite=r.get("unfiltered")) for r in common]),
        "month": cand["fills"] * 30.44 / len(rows),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "report"])
    args = parser.parse_args()
    if sha256(PROTO.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Protocol changed")
    if args.action == "build":
        build()
    data = json.loads(LEDGER.read_text())
    assert data["protocol"] == DIGEST
    for month in ("2026-09", "2026-10"):
        print(month, json.dumps(summarize([r for r in data["rows"] if r["day"].startswith(month)])))
