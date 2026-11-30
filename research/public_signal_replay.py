"""Replay shareholder-letter mentions and daily headline CPI nowcast crossings.

Run from the repository root with .venv/bin/python research/public_signal_replay.py letters|cpi.
Public data only. A zero on a missed entry counts in the results.
"""

import argparse
import json
import math
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from datetime import time as daytime
from hashlib import sha256
from html.parser import HTMLParser
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import fetch, pages, save, timestamp
from research.november_rule_trials import rounded_fee

ET = ZoneInfo("America/New_York")
END = date(2026, 11, 21)
OUT = ROOT / "data/processed/public-signal-replay"
RAW = ROOT / "data/raw/public-signal-replay"
NOWCAST = (
    "https://www.clevelandfed.org/-/media/files/webcharts/inflationnowcasting/nowcast_month.json?sc_lang=en"
)
AGENT = "Kalshi-bot public filings research (individual research; historical archives)"


def source(url):
    cache = RAW / sha256(url.encode()).hexdigest()
    if not cache.exists():
        response = httpx.get(url, headers={"User-Agent": AGENT}, follow_redirects=True, timeout=35)
        response.raise_for_status()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(response.content)
    return cache.read_bytes()


def catalog(client, series):
    markets = {}
    for path in ["/historical/markets", "/markets"]:
        for m in pages(client, path, "markets", series_ticker=series, limit=1000):
            markets[m["ticker"]] = (m, path == "/historical/markets")
    groups = defaultdict(list)
    for m, archived in markets.values():
        if m.get("result") not in ("yes", "no") or not m.get("settlement_ts"):
            continue
        if date.fromisoformat(m["settlement_ts"][:10]) <= END:
            groups[m["event_ticker"]].append((m, archived))
    return groups


def cents(bar, field):
    values = bar.get(field) or {}
    # The archived OHLC fields 'close' are dollar strings, even on old contracts.
    value = values.get("close_dollars", values.get("close"))
    return None if value is None else round(100 * float(value), 4)


def market_candles(client, ticker, archived, begin, end):
    path = (
        f"/historical/markets/{ticker}/candlesticks"
        if archived
        else f"/series/{ticker.split('-')[0]}/markets/{ticker}/candlesticks"
    )
    return fetch(client, path, {"start_ts": begin, "end_ts": end, "period_interval": 1})["candlesticks"]


def replay_entry(client, m, archived, at, side, max_price=100, quote_age=0):
    order = {"at": at, "side": side, "ask": None, "filled": False, "pnl": 0.0, "quote_pnl": 0.0}
    if not timestamp(m["open_time"]) < at or timestamp(m["close_time"]) <= at + 2:
        return dict(order, status="closed")
    ticker = m["ticker"]
    candles = market_candles(client, ticker, archived, at - quote_age - 60, at)
    bar = max(
        (b for b in candles if at - quote_age <= b["end_period_ts"] <= at),
        key=lambda b: b["end_period_ts"],
        default={},
    )
    field = cents(bar, "yes_ask" if side == "yes" else "yes_bid")
    if field is None:
        return dict(order, status="no ask")
    ask = round(field if side == "yes" else 100 - field, 4)
    if not 0 < ask < 100:
        return dict(order, status="no ask")
    order.update(ask=ask, quote_at=bar["end_period_ts"])
    fee = rounded_fee(ask)
    if ask + fee > max_price + 1e-8:
        return dict(order, status="price gate")
    payout = float(m["settlement_value_dollars"]) * 100
    net = round((payout if side == "yes" else 100 - payout) - ask - fee, 4)
    order["quote_pnl"] = net
    end = min(at + 300, int(timestamp(m["close_time"])))
    cutoff = timestamp(fetch(client, "/historical/cutoff", {})["trades_created_ts"])
    paths = (
        ["/historical/trades"]
        if end <= cutoff
        else ["/markets/trades"]
        if at >= cutoff
        else ["/historical/trades", "/markets/trades"]
    )
    for trade_path in paths:
        for t in pages(client, trade_path, "trades", ticker=ticker, min_ts=at, max_ts=end, limit=1000):
            if (
                at + 2 <= timestamp(t["created_time"]) < end
                and not t.get("is_block_trade")
                and (t.get("taker_outcome_side") or t.get("taker_side")) == side
                and float(t["count_fp"]) >= 1
                and 100 * float(t[side + "_price_dollars"]) <= ask + 1e-6
            ):
                return dict(order, status="corroborated", filled=True, pnl=net, trade_id=t["trade_id"])
    return dict(order, status="no corroborating print")


def wait_for_letter_quote(client, market, archived, first, call_start):
    if first["status"] != "no ask":
        return first
    at = first["at"]
    end = min(at + 15 * 60, call_start - 300, int(timestamp(market["close_time"])) - 2)
    if end <= at:
        return first
    bars = market_candles(client, market["ticker"], archived, at, end)
    for bar in sorted(bars, key=lambda b: b["end_period_ts"]):
        when = bar["end_period_ts"]
        ask = cents(bar, "yes_ask")
        if at < when <= end and ask is not None and 0 < ask < 100:
            return replay_entry(client, market, archived, when, "yes")
    return first


def vintage_date(target, item):
    month, day = map(int, item["tooltext"].split("{br}")[1].split("/"))
    year = target.year + int(target.month - month > 6) - int(month - target.month > 6)
    return date(year, month, day)


def observations(target, series):
    return {vintage_date(target, v): float(v["value"]) for v in series if v["value"] != ""}


def forecasts():
    data = {}
    for chart in json.loads(source(NOWCAST)):
        y, m = map(int, chart["chart"]["subcaption"].split("-"))
        target = date(y, m, 1)
        datasets = {s["seriesname"]: s["data"] for s in chart["dataset"]}
        data[target] = (
            observations(target, datasets["CPI Inflation"]),
            observations(target, datasets["Actual CPI Inflation"]),
        )
    return data


def cpi_probability(data, target, day, forecast, boundary, yes):
    age = day - target
    errors = []
    for older, (vintages, actuals) in sorted(data.items()):
        if older >= target or not actuals:
            continue
        release, actual = min(actuals.items())
        if release >= day:
            continue
        # Compare the same stage of the target month. Allow weekends and holidays.
        prior = [d for d in vintages if older + age - timedelta(days=5) <= d <= older + age and d < release]
        if prior:
            errors.append(actual - vintages[max(prior)])
    errors = errors[-36:]
    if len(errors) < 24:
        return None
    wins = sum((forecast + err >= boundary) == yes for err in errors)
    return (wins + 1) / (len(errors) + 2)


def at_eastern(day, hour, minute):
    return int(datetime.combine(day, daytime(hour, minute), ET).timestamp())


def cpi_study(client):
    data = forecasts()
    groups = catalog(client, "KXCPI")
    rows = []
    counts = Counter()
    for event, group in sorted(groups.items()):
        target = datetime.strptime(event.split("-")[1], "%y%b").date()
        readings, actuals = data.get(target, ({}, {}))
        if not actuals:
            counts["no first release"] += 1
            continue
        counts["months with CPI release"] += 1
        usable = []
        for m, archived in group:
            match = re.fullmatch(r"Above ([-+]?\d*\.?\d+)%", m.get("yes_sub_title", ""), re.IGNORECASE)
            if match:
                # These contracts grade the single-decimal headline change with a strict >.
                usable.append((float(match[1]) + 0.05, m, archived))
        dates = sorted(readings)
        for previous, day in pairwise(dates):
            if day >= min(actuals) or day > END:
                break
            at = at_eastern(day, 10, 10)
            c = readings[day]
            crossed = [
                (abs(c - k), m["ticker"], k, m, archived)
                for k, m, archived in usable
                if (readings[previous] >= k) != (c >= k)
                and timestamp(m["open_time"]) < at < timestamp(m["close_time"])
            ]
            if not crossed:
                continue
            _, ticker, k, m, archived = min(crossed)
            yes = c >= k
            prob = cpi_probability(data, target, day, c, k, yes)
            if prob is None:
                counts["insufficient calibration"] += 1
                break
            tomorrow = day + timedelta(days=1)
            while tomorrow.weekday() >= 5:
                tomorrow += timedelta(days=1)
            row = {
                "event": event,
                "ticker": ticker,
                "day": str(day),
                "forecast": c,
                "previous": readings[previous],
                "probability": prob,
                "boundary": k,
                "result": m["result"],
                "side": "yes" if yes else "no",
            }
            for key, when in [("same_day", at), ("next_weekday", at_eastern(tomorrow, 9, 55))]:
                row[key] = replay_entry(client, m, archived, when, row["side"], 100 * prob - 5, quote_age=300)
            rows.append(row)
            break
    return rows, dict(counts)


ISSUERS = {"NFLX": 1065280, "ROKU": 1428439, "DUOL": 1562088, "ABNB": 1559720, "COINBASE": 1679788}


class DocumentText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, text):
        self.text.append(text)


def html_text(content):
    parser = DocumentText()
    parser.feed(content.decode("utf-8", "replace"))
    return " ".join(" ".join(parser.text).replace("\u200b", "").split())


def dated_filings(cik):
    data = json.loads(source(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))["filings"]["recent"]
    return [
        (data["accessionNumber"][i], data["acceptanceDateTime"][i])
        for i, f in enumerate(data["form"])
        if f == "8-K" and "2.02" in data["items"][i].split(",")
    ]


def letter_catalog(client):
    out = []
    for sym, cik in ISSUERS.items():
        series = "KXEARNINGSMENTION" + sym
        filings = dated_filings(cik)
        for event, group in catalog(client, series).items():
            closed = sorted(timestamp(m["close_time"]) for m, _ in group)[len(group) // 2]
            choices = [(a, t) for a, t in filings if 0 < closed - timestamp(t) < 4 * 86400]
            if len(choices) != 1:
                raise ValueError((event, choices))
            accession, accepted = choices[0]
            base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"
            files = json.loads(source(base + "index.json"))["directory"]["item"]
            out.append(
                {
                    "sym": sym,
                    "event": event,
                    "group": group,
                    "base": base,
                    "accepted": accepted,
                    "files": [
                        f["name"]
                        for f in files
                        if f["name"].endswith((".htm", ".pdf")) and f["name"] != "R1.htm"
                    ],
                }
            )
    return out


def summary_section(sym, event, text):
    """Original bullet rule, plus a separately reported opening-prose transfer."""
    if sym == "NFLX":
        return "bullets", text.split("Fellow shareholders,", 1)[1].split("Our summary results", 1)[0]
    if sym == "ROKU":
        return "bullets", text.split("Key Results", 1)[1].split("Summary Financials", 1)[0]
    if event == "KXEARNINGSMENTIONABNB-26NOV05":
        # The relevant page is an image in EDGAR. Manually checked the first 200
        # body words on p.3 of the issuer PDF. None of its 13 target phrases occur.
        return "opening prose", ""
    if sym == "ABNB":
        text = re.split(r"Q[1-4]\s+20\d\d\s+Shareholder Letter", text, maxsplit=1, flags=re.IGNORECASE)[1]
    else:
        text = re.split(r"(?:Dear|Fellow) shareholders,", text, maxsplit=1, flags=re.IGNORECASE)[1]
    return "opening prose", " ".join(text.split()[:200])


def includes_term(section, label):
    # Same words, their plurals or possessives. Keep alternatives explicit and
    # reject longer words sharing only a stem. Normalize hyphens/spacing.
    def normalize(value):
        return re.sub(r"[-‐‑‒–—\s]+", " ", value.casefold())

    for word in label.split(" / "):
        token = normalize(word.strip())
        variants = {token, token + "s"}
        if token.endswith(("sh", "ch", "s", "x", "z")):
            variants.add(token + "es")
        if re.search(r"[^aeiou]y$", token):
            variants.add(token[:-1] + "ies")
        if any(re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", normalize(section)) for v in variants):
            return True
    return False


def letter_study(client):
    rows = []
    for doc in letter_catalog(client):
        sym, event = doc["sym"], doc["event"]
        exhibit = next(f for f in doc["files"] if re.search("ex99|exhibit99|share", f, re.IGNORECASE))
        url = doc["base"] + exhibit
        kind, section = summary_section(sym, event, html_text(source(url)))
        if event == "KXEARNINGSMENTIONABNB-26NOV05":
            url = "https://s26.q4cdn.com/656283129/files/content_files/Airbnb-Q3-2026-Shareholder-Letter.pdf"
        accepted = timestamp(doc["accepted"])
        at = 60 * math.ceil((accepted + 300) / 60)
        call_day = datetime.fromtimestamp(at, ET).date()
        start = {"NFLX": (16, 45), "COINBASE": (17, 30)}.get(sym, (17, 0))
        assert at + 300 < at_eastern(call_day, *start)
        signals, others = [], []
        for m, archive in doc["group"]:
            if (
                not timestamp(m["open_time"]) < at < timestamp(m["close_time"])
                or "times)" in m["yes_sub_title"]
            ):
                continue
            if m.get("settlement_value_dollars") is None or float(m["settlement_value_dollars"]) != int(
                m["result"] == "yes"
            ):
                continue
            (signals if includes_term(section, m["yes_sub_title"]) else others).append((m, archive))
        # Control draws are independent of the settlement and price history.
        others.sort(key=lambda pair: sha256(("letter-control-v1/" + pair[0]["ticker"]).encode()).digest())
        row = {
            "event": event,
            "sym": sym,
            "kind": kind,
            "source": url,
            "accepted": doc["accepted"],
            "at": at,
            "others": len(others),
            "others_yes": sum(m["result"] == "yes" for m, _ in others),
            "signals": [],
            "controls": [],
        }
        for leg, group in [("signals", signals), ("controls", others[: len(signals)])]:
            for m, archive in group:
                fill = replay_entry(client, m, archive, at, "yes")
                delayed = wait_for_letter_quote(client, m, archive, fill, at_eastern(call_day, *start))
                row[leg].append(
                    dict(
                        ticker=m["ticker"],
                        term=m["yes_sub_title"],
                        result=m["result"],
                        wait_for_quote=delayed,
                        **fill,
                    )
                )
        rows.append(row)
        print(event, kind, len(signals), "signals", flush=True)
    return rows


def cpi_limit(client, row, when, market, cutoff):
    """An hour-long fixed limit. Score first ordinary opposing print strictly through
    the cap. Charge the full limit and taker fee regardless of entry type."""
    at = row[when]["at"]
    side = row["side"]
    end = min(at + 3600, int(timestamp(market["close_time"])))
    limit = max((p for p in range(1, 100) if p + rounded_fee(p) <= 100 * row["probability"] - 5), default=0)
    rec = {"limit": limit, "filled": False, "pnl": 0.0, "status": "no trade through"}
    if end <= at + 2 or not limit:
        return dict(rec, status="unavailable")
    paths = (
        ["/historical/trades"]
        if end <= cutoff
        else ["/markets/trades"]
        if at >= cutoff
        else ["/historical/trades", "/markets/trades"]
    )
    for path in paths:
        for t in pages(client, path, "trades", ticker=row["ticker"], min_ts=at, max_ts=end, limit=1000):
            if (
                at + 2 <= timestamp(t["created_time"]) < end
                and not t.get("is_block_trade")
                and (t.get("taker_outcome_side") or t.get("taker_side")) == ("no" if side == "yes" else "yes")
                and float(t["count_fp"]) >= 1
                and round(100 * float(t[side + "_price_dollars"]), 4) < limit
            ):
                payout = 100 * float(market["settlement_value_dollars"])
                return dict(
                    rec,
                    filled=True,
                    status="corroborated",
                    trade_id=t["trade_id"],
                    pnl=round((payout if side == "yes" else 100 - payout) - limit - rounded_fee(limit), 4),
                )
    return rec


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("study", choices=("letters", "cpi"))
    mode = p.parse_args().study
    with httpx.Client(timeout=25, event_hooks={"request": [lambda _: time.sleep(0.55)]}) as client:
        if mode == "letters":
            result = {"rows": letter_study(client)}
        else:
            rows, coverage = cpi_study(client)
            markets = {m["ticker"]: m for group in catalog(client, "KXCPI").values() for m, _ in group}
            cutoff = timestamp(fetch(client, "/historical/cutoff", {})["trades_created_ts"])
            for row in rows:
                for when in ("same_day", "next_weekday"):
                    row[when + "_limit"] = cpi_limit(client, row, when, markets[row["ticker"]], cutoff)
            result = {"rows": rows, "coverage": coverage}
    save(OUT / (mode + ".json"), result)
    print(f"Saved {len(result['rows'])} records to {OUT}", flush=True)


if __name__ == "__main__":
    main()
