"""Pinned public metadata inventory and bounded draw-contract acquisition."""

import csv
import hashlib
import io
import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from research.edge_search_120.c_public import ASOF, Public, dump, timestamp

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data/raw/edge-search-120-d"
OUT = ROOT / "research/results/edge-search-120/d_soccer"
SERIES = {"D1": "KXBUNDESLIGAGAME", "I1": "KXSERIEAGAME", "F1": "KXLIGUE1GAME"}
FIRST = date(2026, 8, 1)
LAST = datetime.fromtimestamp(ASOF, UTC).date()
MARKET_FIELDS = (
    "ticker",
    "event_ticker",
    "rules_primary",
    "rules_secondary",
    "open_time",
    "close_time",
    "settlement_ts",
    "settlement_value_dollars",
    "yes_sub_title",
    "title",
)


def fixture_day(event):
    value = re.match(r"[A-Z0-9]+-(\d{2}[A-Z]{3}\d{2})", event)
    return datetime.strptime(value[1], "%y%b%d").date() if value else None


def inventory():
    api = Public(DATA / "requests")
    cutoff = timestamp(api.cut["market_settled_ts"])
    markets, titles, counts = {}, defaultdict(set), Counter()
    for series in SERIES.values():
        # Both partitions can contain settlements in the research window.
        for path in ("/historical/markets", "/markets"):
            for m in api.pages(path, "markets", series_ticker=series, limit=1000):
                event = m["event_ticker"]
                day = fixture_day(event)
                if not day or not FIRST <= day <= LAST:
                    continue
                archived = m.get("settlement_ts") and timestamp(m["settlement_ts"]) < cutoff
                if bool(archived) != (path == "/historical/markets"):
                    continue
                if timestamp(m["open_time"]) > ASOF:
                    continue
                counts[(series, day.isoformat())] += 1
                titles[event].add(m.get("yes_sub_title") or "")
                if m["ticker"].endswith("-TIE"):
                    row = {key: m.get(key) for key in MARKET_FIELDS}
                    if not row["settlement_ts"] or timestamp(row["settlement_ts"]) > ASOF:
                        row["settlement_ts"] = row["settlement_value_dollars"] = None
                    markets[event] = row
    for e in titles:
        markets.setdefault(e, {"event_ticker": e})["outcomes"] = sorted(titles[e])
    fees = {}
    for series in SERIES.values():
        s = api.get("/series/" + series)["series"]
        fees[series] = {k: s[k] for k in ("fee_type", "fee_multiplier")}
        fees[series]["changes"] = api.get(
            "/series/fee_changes", series_ticker=series, show_historical="true"
        )["series_fee_change_arr"]
    fees["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"] in titles
    ]
    outfile = OUT / "inventory.json.gz"
    dump(
        outfile,
        {
            "asof": ASOF,
            "cutoff": api.cut,
            "markets": markets,
            "fees": fees,
            "by_series_date": [[s, d, n] for (s, d), n in sorted(counts.items())],
            "requests": api.refs,
        },
    )
    return markets


def downloads():
    """Store exact Football-Data files along with their source and retrieval date."""
    DATA.mkdir(exist_ok=True, parents=True)
    refs, fixtures = {}, defaultdict(list)
    for division in SERIES:
        total = []
        for season in ("2425", "2526", "2627"):
            source = f"https://www.football-data.co.uk/mmz4281/{season}/{division}.csv"
            dest = DATA / f"{division}-{season}.csv"
            if not dest.exists():
                resp = httpx.get(source, follow_redirects=True, timeout=30)
                resp.raise_for_status()
                dest.write_bytes(resp.content)
            b = dest.read_bytes()
            refs[dest.name] = {
                "url": source,
                "sha256": hashlib.sha256(b).hexdigest(),
                "fetched": datetime.fromtimestamp(dest.stat().st_mtime, UTC).isoformat(),
            }
            for row in csv.DictReader(io.StringIO(b.decode("utf-8-sig", errors="replace"))):
                if not row.get("Date") or not row.get("Time"):
                    continue
                dt = datetime.strptime(row["Date"] + " " + row["Time"], "%d/%m/%Y %H:%M").replace(
                    tzinfo=ZoneInfo("Europe/London")
                )
                if dt.date() > LAST:
                    continue
                total.append(
                    {
                        "dt": dt.timestamp(),
                        "date": dt.date().isoformat(),
                        "home": row["HomeTeam"],
                        "away": row["AwayTeam"],
                        "result": row.get("FTR"),
                        "odds": [row.get(x) for x in ("AvgCH", "AvgCD", "AvgCA")],
                    }
                )
        fixtures[division] = sorted(total, key=lambda x: (x["dt"], x["home"]))
    dump(OUT / "fixtures.json.gz", {"divisions": fixtures, "files": refs})
    return fixtures


if __name__ == "__main__":
    m = inventory()
    f = downloads()
    for div, s in SERIES.items():
        teams = set()
        for e, r in m.items():
            if e.startswith(s + "-"):
                teams.update(r["outcomes"])
        print(div, sum(e.startswith(s + "-") for e in m), sorted(teams))
        print(
            "teams in fixture list",
            sorted({x[t] for x in f[div] if x["date"] >= FIRST.isoformat() for t in ("home", "away")}),
        )
