"""Acquire only the frozen signal/arrival candle windows and eligible tape windows."""

import re
import unicodedata
from collections import Counter, defaultdict
from datetime import timedelta

from research.edge_search_120.c_public import ASOF, Public, dump, load, timestamp
from research.edge_search_120.d_data import DATA, OUT, SERIES, fixture_day

ALIASES = {
    "bremen": "werder bremen",
    "frankfurt": "ein frankfurt",
    "leipzig": "rb leipzig",
    "schalke": "schalke 04",
    "parma calcio": "parma",
    "paris": "paris fc",
    "psg": "paris sg",
    "stade brest 29": "brest",
    "stade rennais": "rennes",
    "strasbourg alsace": "strasbourg",
}


def norm(s):
    s = "".join(x for x in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(x))
    s = " ".join(re.findall(r"[a-z0-9]+", s))
    return ALIASES.get(s, s)


def link_fixtures(fixtures, markets):
    joined, left = {}, {}
    by_day = defaultdict(list)
    for div, rows in fixtures.items():
        for r in rows:
            by_day[(SERIES[div], r["date"])].append(r)
    for e, m in markets.items():
        day = fixture_day(e).isoformat()
        teams = sorted(norm(t) for t in m["outcomes"] if t != "Tie")
        matches = [
            r for r in by_day[(e.split("-")[0], day)] if sorted([norm(r["home"]), norm(r["away"])]) == teams
        ]
        if not matches:
            nearby = ((fixture_day(e) + timedelta(days=offset)).isoformat() for offset in range(-7, 8))
            matches = [
                r
                for d in nearby
                for r in by_day[(e.split("-")[0], d)]
                if sorted([norm(r["home"]), norm(r["away"])]) == teams
            ]
        if len(matches) != 1:
            left[e] = "fixture unmatched"
            continue
        if not m.get("ticker"):
            left[e] = "missing draw market"
            continue
        rule = m.get("rules_primary") or ""
        if "90 minutes plus stoppage" not in rule or "Tie" not in rule:
            left[e] = "regulation draw rules unverified"
            continue
        joined[e] = matches[0]
    by_fixture = defaultdict(list)
    for e, r in joined.items():
        by_fixture[(e.split("-")[0], r["dt"], r["home"], r["away"])].append(e)
    for aliases in by_fixture.values():
        if len(aliases) > 1:
            for event in aliases:
                del joined[event]
                left[event] = "ambiguous exchange listings for same fixture"
    return joined, left


def summarize(bar):
    def get(field, key):
        x = bar.get(field, {})
        v = x.get(key + "_dollars", x.get(key))
        return None if v in (None, "") else round(float(v) * 100, 6)

    volume = float(bar.get("volume_fp", bar.get("volume", 0)) or 0)
    moved = any(
        None not in (get(k, "high"), get(k, "low")) and get(k, "high") != get(k, "low")
        for k in ("yes_ask", "yes_bid")
    )
    return {
        "end": bar["end_period_ts"],
        "bid": get("yes_bid", "close"),
        "ask": get("yes_ask", "close"),
        "active": moved or volume > 0,
        "volume": volume,
    }


def good(q):
    return (
        q is not None
        and q["active"]
        and q["bid"] is not None
        and q["ask"] is not None
        and 0 < q["bid"] <= q["ask"] < 100
    )


def collect_quotes():
    inv = load(OUT / "inventory.json.gz")
    fixtures = load(OUT / "fixtures.json.gz")["divisions"]
    markets = inv["markets"]
    joined, left = link_fixtures(fixtures, markets)
    api = Public(DATA / "requests")
    cutoff = timestamp(api.cut["market_settled_ts"])
    group = defaultdict(list)
    result = {}
    for e, f in sorted(joined.items()):
        m = markets[e]
        t = m["ticker"]
        archive = bool(m["settlement_ts"] and timestamp(m["settlement_ts"]) < cutoff)
        for rule, offset in (("D1", -30), ("D2", 5)):
            at = int(f["dt"]) // 60 * 60 + offset * 60
            if not timestamp(m["open_time"]) <= at < at + 75 < min(ASOF, timestamp(m["close_time"])):
                result[t + "|" + str(at)] = {"status": "not open for entire window"}
                continue
            group[(at, t if archive else "")].append(t)
    fields = {"joined": sorted(joined), "unmatched": left, "groups": len(group)}
    dump(OUT / "quote_coverage_plan.json", fields)
    for (at, single), tickers in sorted(group.items()):
        pars = {"start_ts": at - 60, "end_ts": at + 60, "period_interval": 1}
        if single:
            bundles = [
                (single, api.get(f"/historical/markets/{single}/candlesticks", **pars)["candlesticks"])
            ]
        else:
            raw = api.get("/markets/candlesticks", market_tickers=",".join(sorted(tickers)), **pars)
            bundles = [(x["market_ticker"], x["candlesticks"]) for x in raw["markets"]]
        for t in tickers:
            result[t + "|" + str(at)] = {"status": "ok", "bars": {}}
        for t, bars in bundles:
            assert t in tickers
            for b in bars:
                if b["end_period_ts"] in (at, at + 60):
                    result[t + "|" + str(at)]["bars"][str(b["end_period_ts"])] = summarize(b)
    dump(OUT / "quotes.json.gz", {"rows": result, "requests": api.refs, "cutoff": api.cut})
    print("joined", len(joined), "left", Counter(left.values()), "windows", len(result), flush=True)
    tape = {}
    tcut = timestamp(api.cut["trades_created_ts"])
    for key, row in result.items():
        if row["status"] != "ok":
            continue
        t, a = key.split("|")
        at = int(a)
        arrival = at + 60
        q = row["bars"].get(a)
        arr = row["bars"].get(str(arrival))
        if not good(q) or not good(arr) or arr["ask"] > q["ask"]:
            continue
        uniq = {}
        for path, lo, hi in [
            ("/historical/trades", arrival, min(arrival + 15, tcut)),
            ("/markets/trades", max(arrival, tcut), arrival + 15),
        ]:
            if hi <= lo:
                continue
            for r in api.pages(
                path, "trades", ticker=t, min_ts=int(lo) - 1, max_ts=int(hi) + 1, limit=1000
            ):
                assert r["ticker"] == t
                ts = timestamp(r["created_time"])
                if not arrival < ts <= arrival + 15:
                    continue
                trade = {
                    "id": r["trade_id"],
                    "time": ts,
                    "side": r.get("taker_outcome_side") or r.get("taker_side"),
                    "size": r["count_fp"],
                    "yes": float(r["yes_price_dollars"]) * 100,
                    "block": r["is_block_trade"],
                }
                if trade["id"] in uniq and uniq[trade["id"]] != trade:
                    raise ValueError("conflicting trade ID")
                uniq[trade["id"]] = trade
        tape[key] = sorted(uniq.values(), key=lambda x: (x["time"], x["id"]))
    dump(OUT / "tape.json.gz", {"rows": tape, "requests": api.refs, "cutoff": api.cut})
    print("tape windows", len(tape))


if __name__ == "__main__":
    collect_quotes()
