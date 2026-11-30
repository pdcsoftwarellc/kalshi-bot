"""Does the men's college underdog rule extend to 25–34c home teams?

One fixed market per game. Use rules_refresh's frozen listings and minute bars,
ESPN's scheduled start and neutral-site flag, and Kalshi's subsequent public trades.
"""

import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import fetch, midnight, pages, save, timestamp
from research.daily_fuel_tsa import window_trades
from research.game_state import cached
from research.nba_thresholds import book, paced_client
from research.november_rule_trials import EASTERN, aggregate, rounded_fee
from research.outside_lines import board_file, names_of, norm, slim
from research.rules_refresh import cache_path, events, listing_file

SERIES = "KXNCAAMBGAME"
END = date(2026, 11, 21)
OUT = ROOT / "data/processed/cbb-home-underdogs"


def board(client, day):
    ds = day.strftime("%Y%m%d")
    path = board_file("men", ds)
    data = cached(client, path, "basketball/mens-college-basketball/scoreboard",
                  dict(dates=ds, groups=50, limit=500), slim)
    if not path.exists():
        raise RuntimeError(f"Missing ESPN response for {day}")
    return data


def target_team(market, team):
    code = market["ticker"].rsplit("-", 1)[1]
    return code == team["abbr"] or norm(market["yes_sub_title"]) in names_of(team)


def link(markets, schedule):
    matches = []
    for e in schedule:
        if len(e["teams"]) != 2:
            continue
        for i in (0, 1):
            if target_team(markets[0], e["teams"][i]) and target_team(markets[1], e["teams"][1-i]):
                matches.append((e, i))
    return matches[0] if len(matches) == 1 else (None, None)


def reference_midpoint(bars, at):
    history = []
    for t in range(at - 14 * 60, at + 1, 60):
        bid, ask = book(bars.get(t, {}), "yes")
        if bid is not None and 0 < bid <= ask < 100 and ask-bid <= 4:
            history.append((bid+ask)/2)
    return median(history) if len(history) >= 10 else None


def signal(game, day, markets, schedule):
    event, yes = link(markets, schedule)
    if not event or event["status"] != "STATUS_FINAL" or not isinstance(event["neutral"], bool):
        return "unmatched or incomplete scoreboard"
    if any(not isinstance(t["winner"], bool) for t in event["teams"]):
        return "missing scoreboard result"
    if any(float(m["settlement_value_dollars"]) != event["teams"][(yes+i) % 2]["winner"]
           for i, m in enumerate(markets)):
        return "settlement mismatch"
    tip = int(timestamp(event["date"]))
    if tip % 60 or datetime.fromtimestamp(tip, EASTERN).date() != day:
        return "inconsistent schedule"
    file = cache_path(game)[1]
    if not file.exists():
        return "missing candle file"
    at = tip - 600
    bars = {b["end_period_ts"]: b for b in json.loads(file.read_text()).get("candlesticks", [])
            if at - 14 * 60 <= b["end_period_ts"] <= at + 120}
    mid = reference_midpoint(bars, at)
    if mid is None:
        return "insufficient price history"
    dog = min(mid, 100-mid)
    if not 25 <= dog < 35:
        return "outside midpoint band"
    side = "yes" if mid < 50 else "no"
    dog_team = event["teams"][yes if side == "yes" else 1-yes]
    bid, offer = book(bars.get(at, {}), side)
    if bid is None or bid <= 0 or not 25 <= offer <= 34 or offer > dog+2:
        return "outside initial ask limit"
    venue = "neutral" if event["neutral"] else "home" if dog_team["home"] else "road"
    row = dict(event=markets[0]["event_ticker"], espn=event["id"], day=str(day),
               period="November 2026" if day.year == 2026 and day.month == 11 else "prior season",
               venue=venue, team=dog_team["location"], ticker=game["ticker"], side=side,
               won=dog_team["winner"], tip=tip, at=at+60, midpoint=dog, limit=offer, ask=None,
               trade=None, net=0, stressed=0, quote_net=0)
    bid, ask = book(bars.get(at+60, {}), side)
    if bid is not None and bid > 0 and 25 <= ask <= offer:
        row["ask"] = ask
        row["quote_net"] = 100 * row["won"] - ask - rounded_fee(ask)
    return row


def verify(client, row, cutoff):
    if row["ask"] is None:
        return row
    tape = window_trades(client, row["ticker"], row["at"], row["at"]+60, cutoff)
    buys = [t for t in tape if (t.get("taker_outcome_side") or t["taker_side"]) == row["side"]]
    row.update(window_trades=len(tape), window_buyers=len(buys))
    for t in buys:
        price = round(100*float(t[row["side"]+"_price_dollars"]), 4)
        if price <= row["ask"]:
            row.update(trade=t["trade_id"], traded_at=timestamp(t["created_time"]), trade_price=price,
                       net=row["quote_net"], stressed=row["quote_net"]-2)
            break
    return row


def summarize(rows):
    results = []
    for period in ("prior season", "November 2026"):
        for venue in ("home", "road", "neutral"):
            group = [r for r in rows if r["period"] == period and r["venue"] == venue]
            buys = [r for r in group if r["trade"] is not None]
            results.append(dict(period=period, venue=venue, signals=len(group), fills=len(buys),
                                wins=sum(r["won"] for r in buys), cost_cents=sum(r["ask"]+rounded_fee(r["ask"]) for r in buys),
                                quote_buys=sum(r["ask"] is not None for r in group),
                                quoted_net=sum(r["quote_net"] for r in group), stress_net=sum(r["stressed"] for r in group),
                                confirmed=aggregate(group, "net", "day")))
    return results


def existing_band(client):
    """Separate check of the previously tested 35–50c band before and during its live trial."""
    markets = defaultdict(dict)
    latest = pages(client, "/markets", "markets", series_ticker=SERIES, status="settled", limit=1000,
                   min_close_ts=midnight(date(2026, 11, 22)), max_close_ts=midnight(date(2026, 11, 24)))
    for m in [*json.loads(listing_file(SERIES, False).read_text()), *latest]:
        markets[m["event_ticker"]][m["ticker"]] = m
    samples = []
    for r in json.loads((ROOT/"data/processed/november-rule-trials/tape-rows.json").read_text()):
        if r["day"] < "2026-11-19":
            samples.append(("Nov 1–18 replay", r["event"], r["route"], r["side"],
                            bool(r["early_print"]), bool(r["payout"]), r["early_net"]/100))
    for o in json.loads((ROOT/"data/paper/state.json").read_text())["orders"]:
        live = o.get("live") or {}
        if o["rule"] != "cbb_underdog" or not live.get("filled") or "pnl" not in live:
            continue
        day = datetime.strptime(o["event"].split("-")[1][:7], "%y%b%d").date()
        if date(2026, 11, 19) <= day <= date(2026, 11, 22):
            samples.append(("Nov 19–22 live", o["event"], o["ticker"], o["side"], True,
                            live["pnl"] > 0, live["pnl"]))
    groups, misses = defaultdict(Counter), Counter()
    for period, name, ticker, side, bought, won, net in samples:
        day = datetime.strptime(name.split("-")[1][:7], "%y%b%d").date()
        pair = sorted(markets[name].values(), key=lambda m: m["ticker"])
        if len(pair) != 2 or ticker not in markets[name] or side not in ("yes", "no"):
            misses[period] += 1
            continue
        game, idx = link(pair, board(client, day))
        if not game or not isinstance(game["neutral"], bool):
            misses[period] += 1
            continue
        team = game["teams"][(idx + int(ticker != pair[0]["ticker"]) + int(side == "no")) % 2]
        if team["winner"] != won:
            misses[period] += 1
            continue
        venue = "neutral" if game["neutral"] else "home" if team["home"] else "road"
        g = groups[(period, venue)]
        g["signals"] += 1
        g["fills"] += bought
        g["wins"] += bought and won
        g["dollars"] += net
    return dict(groups=[dict(period=period, venue=venue, signals=g["signals"], fills=g["fills"],
                             wins=g["wins"], net_dollars=round(g["dollars"], 4))
                        for (period, venue), g in sorted(groups.items())],
                unmatched=dict(misses))


def main():
    skips, rows = Counter(), []
    schedules = {}
    with paced_client() as client, ThreadPoolExecutor(3) as pool:
        cutoff = timestamp(fetch(client, "/historical/cutoff", {})["trades_created_ts"])
        for archived in (True, False):
            listing = json.loads(listing_file(SERIES, archived).read_text())
            games = events(listing, "cbb", archived)
            markets = defaultdict(list)
            for m in listing:
                markets[m["event_ticker"]].append(m)
            for name, game in games.items():
                day = datetime.strptime(name.split("-")[1][:7], "%y%b%d").date()
                if day > END:
                    continue
                if len(markets[name]) != 2 or any(m.get("settlement_value_dollars") is None for m in markets[name]):
                    skips["invalid market pair"] += 1
                    continue
                if day not in schedules:
                    schedules[day] = board(client, day)
                row = signal(game, day, sorted(markets[name], key=lambda m: m["ticker"]), schedules[day])
                if isinstance(row, str):
                    skips[row] += 1
                else:
                    rows.append(row)
        assert len({r["espn"] for r in rows}) == len(rows)
        print("Signals", len(rows), "requiring trade queries", sum(r["ask"] is not None for r in rows), flush=True)
        # Complete the later and home cohorts first when filling an empty cache.
        rows.sort(key=lambda r: (r["period"] != "November 2026", r["venue"] != "home", r["day"], r["event"]))
        rows = list(pool.map(lambda r: verify(client, r, cutoff), rows))
        existing = existing_band(client)
    save(OUT/"games.json", rows)
    report = dict(skips=dict(skips), results=summarize(rows), existing=existing)
    save(OUT/"summary.json", report)
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
