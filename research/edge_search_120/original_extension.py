"""Apply the original frozen NBA ladder to December 7 decisions after the SSD snapshot."""

import argparse
import json
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path

from research.edge_discovery.rules import quote, selection
from research.edge_search_120.c_public import ASOF, ROOT, Public, dump, load, timestamp
from research.edge_search_120.d_quotes import summarize

OUT = ROOT / "research/results/edge-search-120/original_extension"
MAIN = Path("/Users/hyperionpett/code/kalshi-bot/data")
NEW = timestamp("2026-12-08T01:12:00Z")


def extract():
    ticks = defaultdict(list)
    beats = []
    for day in ("2026-12-07", "2026-12-08"):
        for line in (MAIN / "raw/live-games" / (day + ".jsonl")).open("rb"):
            if b'"KXNBAGAME-26DEC07' not in line:
                continue
            r = json.loads(line)
            if r["ts"] <= NEW and r.get("start") and r.get("quote_ts"):
                e = r["event"].replace("KXNBAGAME", "KXNBAPTS")
                ticks[e].append((r["ts"], timestamp(r["start"]), r["quote_ts"]))
        for line in (MAIN / "raw/live-games-heartbeat" / (day + ".jsonl")).open("rb"):
            r = json.loads(line)
            if r["ts"] <= NEW and "open_events" in r:
                beats.append(r["ts"])
    beats.sort()
    docs = {}
    for e, ls in sorted(ticks.items()):
        ls.sort()
        times = sorted({start - 1800 for ts, start, q in ls})
        for t in times:
            if not ASOF < t <= NEW:
                continue
            idx = bisect_right(ls, (t, float("inf"), float("inf"))) - 1
            h = bisect_right(beats, t) - 1
            if idx < 0 or ls[idx][1] - 1800 != t:
                continue
            docs[e] = {
                "decision": t,
                "schedule_observation": ls[idx],
                "heartbeat": beats[h] if h >= 0 else None,
                "ready": h >= 0 and t - beats[h] <= 90,
            }
            break
    # Only the regular non-sports paper scope is included.
    j = json.loads((MAIN / "paper/mentions.json").read_bytes())
    allow = set(j["non_sports_series"])
    scoped = [
        o
        for o in j["orders"]
        if o["rule"] == "mention_no"
        and o.get("family") != "sports broadcasts"
        and o["ticker"].partition("-")[0] in allow
    ]
    newterms = [
        {"event": o["event"], "ticker": o["ticker"], "placed": o["placed"]}
        for o in scoped
        if ASOF < o["placed"] <= NEW
    ]
    newsettle = [
        {"event": o["event"], "ticker": o["ticker"], "settled_at": o["settled_at"]}
        for o in scoped
        if ASOF < (o.get("settled_at") or 0) <= NEW
    ]
    dump(
        OUT / "schedule_extract.json",
        {
            "old_asof": ASOF,
            "asof": NEW,
            "nba": docs,
            "new_regular_mention_orders": newterms,
            "new_regular_mention_settlements": newsettle,
            "date_range": "Dec 7 fixture date only",
        },
    )


def candles(api, market_tickers, at):
    b = {}
    for i in range(0, len(market_tickers), 60):
        subset = market_tickers[i : i + 60]
        raw = api.get(
            "/markets/candlesticks",
            market_tickers=",".join(subset),
            start_ts=int(at) - 60,
            end_ts=int(at),
            period_interval=1,
        )
        for group in raw["markets"]:
            t = group["market_ticker"]
            assert t in subset
            for r in group["candlesticks"]:
                if r["end_period_ts"] == at:
                    b[t] = summarize(r)
    return b


def acquire():
    if not (OUT / "schedule_extract.json").exists():
        extract()
    info = load(OUT / "schedule_extract.json")
    api = Public(ROOT / "data/raw/edge-search-120-nba-extension")
    old = load(ROOT / "research/results/edge-discovery-2026-12-07/public-inputs.json.gz")
    costs = {"KXNBAPTS": old["fees"]["KXNBAPTS"]}
    costs["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"] in info["nba"]
    ]
    inputs = {}
    for e, g in info["nba"].items():
        if not g["ready"]:
            continue
        at = g["decision"]
        assert at > timestamp(api.cut["market_settled_ts"])
        markets = {}
        for m in api.pages("/markets", "markets", event_ticker=e, limit=1000):
            assert m["event_ticker"] == e
            if timestamp(m["open_time"]) <= at < timestamp(m["close_time"]):
                markets[m["ticker"]] = {
                    k: m.get(k)
                    for k in (
                        "ticker",
                        "event_ticker",
                        "open_time",
                        "close_time",
                        "market_type",
                        "custom_strike",
                        "floor_strike",
                        "strike_type",
                        "rules_primary",
                        "rules_secondary",
                    )
                }
        bars = candles(api, sorted(markets), at) if markets else {}
        c, k, _, _ = selection(e, at, markets.values(), bars, costs)
        target = sorted({o["ticker"] for o in (c, k) if o})
        arrival = candles(api, target, at + 60) if target else {}
        inputs[e] = {"markets": markets, "bars": bars, "arrival": arrival}
    dump(
        OUT / "public_inputs.json.gz",
        {"fees": costs, "data": inputs, "cutoff": api.cut, "requests": api.refs},
    )


def replay():
    info = load(OUT / "schedule_extract.json")
    raw = load(OUT / "public_inputs.json.gz")
    out = []
    for e, g in info["nba"].items():
        r = dict(event=e, **g)
        out.append(r)
        if not g["ready"]:
            r["status"] = "missing heartbeat"
            continue
        data = raw["data"][e]
        ms = data["markets"]
        b = data["bars"]
        at = g["decision"]
        c, k, a, s = selection(e, at, ms.values(), b, raw["fees"])
        r.update(
            status=s,
            listed=len(ms),
            fresh=sum(bool(quote(q, at)) for q in b.values()),
            bars=len(b),
            **a,
            candidate=c,
            control=k,
        )
        for name, selected in (("candidate", c), ("control", k)):
            if selected:
                q = quote(data["arrival"].get(selected["ticker"]), at + 60)
                r[name + "_arrival_ask"] = q[1] if q else None
    dump(
        OUT / "new_decisions.json",
        {
            "asof": NEW,
            "rows": out,
            "regular_new_mention_terms": len(info["new_regular_mention_orders"]),
            "regular_new_mention_settlements": len(info["new_regular_mention_settlements"]),
        },
    )
    print(
        [(r["event"], r["status"], r.get("comparable_triples"), r.get("best_discount_cents")) for r in out]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--acquire", action="store_true")
    args = parser.parse_args()
    if args.acquire:
        acquire()
    replay()
