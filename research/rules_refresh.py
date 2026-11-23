"""Rerun the backtest of every rule that trades real money, this season, including the games since the live test began.

Kalshi keeps markets settled after 2026-09-18 on its regular endpoints and everything earlier on its historical
endpoints. This script lists every settled game in the live rules' series from both, reads the one-minute bars of
the six hours before settlement (cached by research.api_cost.fetch, so a rerun costs nothing and an interrupted
download resumes), and replays the rules on them.

Rules and conventions (those of research/dip_surface.py and research/favorite_dip.py)
  Market: the alphabetically first market of each event; the favourite is the side whose pre-game midpoint is
  above 50c.
  Start: college basketball, Kalshi's expected expiration minus three hours. Tennis, the first bar after a 15-bar
  warm-up where the midpoint moved more than 2c in ten minutes or open interest jumped (favourite_gap.detect_start).
  Pre-game price P: college basketball, the median midpoint of the last 10-15 bars ending two minutes before the
  start, each at most 4c wide, all within 3c. Tennis, the midpoint of the last bar before the start, at most 4c wide.
  Resting bids: fill only when a bar ending more than a minute after the start prints STRICTLY below the bid; net per
  contract = 100 x settlement - bid, maker fee zero.
      dip 80        P 90-98.9c, bid 80c                     (live: tennis first-round qualifying, cbb, wcbb)
      dip 75/70/60  the ladder, same favourites              (paper)
      rel 10/20     tennis first-round qualifying, P 80-89.9c, bid P-10 / P-20 rounded down  (live trial)
      rel 15        wcbb, P 80-89.9c, bid P-15                (live trial)
  Takers: pay the ask on the bar closing ten minutes before the start (taker fee charged, 0.07 x p x (1-p) rounded up):
      underdog      cbb, the side priced 35-50c, ask at most 2c above that price  (live trial)
      basket        cbb/wcbb favourites at P 90-98.9c; tennis first-round qualifying (bar before the start)  (paper:
                    a direct read of whether favourites win as often as their price says)
Periods: "archive" = settled before 2026-09-18 (Kalshi's historical endpoints; last season's basketball start is
the close minus 130 minutes, known to about 20 minutes, with the price read 25 minutes before it), "before" = settled
2026-09-18 to 2026-11-18 (what the rules were chosen and checked on), "new" = from 2026-11-19,
the games the live test has traded. Interval: bootstrap over games, 4,000 draws.

    .venv/bin/python research/rules_refresh.py download --minutes 60
    .venv/bin/python research/rules_refresh.py report

Public market data only; no orders, no authentication. Output: data/processed/rules-refresh/.
"""
import argparse
import hashlib
from itertools import product
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
import random
from statistics import median
import sys
import time

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paper import rules
from research.api_cost import COLLECTION, fetch, midnight, pages, save, timestamp
from research.near_end import WINDOW, cents

OUT = Path(__file__).resolve().parents[1] / "data/processed/rules-refresh"
FAMILIES = {"cbb": ("KXNCAAMBGAME",), "wcbb": ("KXNCAAWBGAME",),
            "tennis": ("KXATPCHALLENGERMATCH", "KXWTAMATCH", "KXWTACHALLENGERMATCH", "KXATPMATCH")}
SINCE, SPLIT = date(2026, 9, 18), date(2026, 11, 19)
WARMUP, PACE = 15, 0.35


def listing_file(series, archived):
    return OUT/f"listing-{series}{'-archive' if archived else ''}.json"


def listing(client, series, archived):
    if archived:      # settled before Kalshi's historical cutoff; the archive no longer changes
        markets = list(pages(client, "/historical/markets", "markets", series_ticker=series, limit=1000))
    else:             # max_close_ts changes every day, so the cached listing pages never go stale
        markets = list(pages(client, "/markets", "markets", series_ticker=series, status="settled", limit=1000,
                             min_close_ts=midnight(SINCE), max_close_ts=midnight(date.today()+timedelta(days=1))))
    save(listing_file(series, archived), markets)
    return markets


def events(markets, family, archived=False):
    out = {}
    groups = defaultdict(list)
    for m in markets:
        groups[m["event_ticker"]].append(m)
    for event, group in groups.items():
        m = min(group, key=lambda m: m["ticker"])
        if family == "tennis" and rules.qualifying(m) != "first":
            continue
        try:
            outcome, settle = float(m["settlement_value_dollars"]), int(timestamp(m["settlement_ts"]))
        except (KeyError, TypeError, ValueError):
            continue
        if archived and settle >= midnight(SINCE):
            continue
        expected, close = m.get("expected_expiration_time"), m.get("close_time")
        out[event] = dict(ticker=m["ticker"], series=m["ticker"].split("-")[0], settle=settle, outcome=outcome,
                          expected=int(timestamp(expected)) if expected else None, archived=archived,
                          close=int(timestamp(close)) if close else None)
    return out


def params(e):
    return dict(start_ts=e["settle"]-WINDOW, end_ts=e["settle"], period_interval=1)


def cache_path(e):
    path = (f'/historical/markets/{e["ticker"]}/candlesticks' if e.get("archived")
            else f'/series/{e["series"]}/markets/{e["ticker"]}/candlesticks')
    key = hashlib.sha256(json.dumps([path, params(e)], sort_keys=True).encode()).hexdigest()
    return path, COLLECTION/(key+".json")


def download(minutes):
    deadline = time.monotonic()+60*minutes
    with httpx.Client(timeout=40) as client:
        for archived, (family, series_list) in product((False, True), FAMILIES.items()):
            for series in series_list:
                evs = events(listing(client, series, archived), family, archived)
                todo = [e for e in evs.values() if not cache_path(e)[1].exists()]
                print(f"{series}{' archive' if archived else ''}: {len(evs)} events, {len(todo)} to download", flush=True)
                for i, e in enumerate(sorted(todo, key=lambda e: -e["settle"])):
                    if time.monotonic() > deadline:
                        print("  time budget reached", flush=True)
                        return
                    try:
                        fetch(client, cache_path(e)[0], params(e))
                    except RuntimeError as exc:
                        print("  skip", e["ticker"], exc)
                    time.sleep(PACE)
                    if i % 200 == 199:
                        print(f"  {i+1}/{len(todo)}", flush=True)


def path_of(bars, yes):
    """Per bar on the favourite's side: time, bid, ask, low print, open interest."""
    out = []
    for b in sorted(bars, key=lambda b: b["end_period_ts"]):
        bid, ask = cents(b, "yes_bid", "close"), cents(b, "yes_ask", "close")
        low, high = cents(b, "price", "low"), cents(b, "price", "high")
        if not yes:
            bid, ask = (None if ask is None else 100-ask), (None if bid is None else 100-bid)
            low = None if high is None else 100-high
        oi = b.get("open_interest_fp", b.get("open_interest"))
        out.append((b["end_period_ts"], bid, ask, low, float(oi) if oi not in (None, "") else 0.0))
    return out


def mid(p):
    return None if p[1] is None or p[2] is None else (p[1]+p[2])/2


def yes_mid(b):
    bid, ask = cents(b, "yes_bid", "close"), cents(b, "yes_ask", "close")
    return None if bid is None or ask is None or not 0 < bid <= ask < 100 or ask-bid > 4 else (bid+ask)/2


def basketball_price(bars, start, margin=120):
    """Median YES midpoint of the last 10-15 clean bars ending `margin` seconds before the start, all within 3c."""
    before = [b for b in bars if b["end_period_ts"] <= start-margin][-15:]
    mids = [m for m in map(yes_mid, before) if m is not None]
    if len(before) < 10 or len(mids) < 10 or max(mids)-min(mids) > 3:
        return None
    return median(mids)


def tennis_start(bars):
    yes_path = path_of(bars, True)
    for i in range(WARMUP, len(yes_path)):
        j = next((j for j in range(i, -1, -1) if yes_path[j][0] <= yes_path[i][0]-600), None)
        if j is None or mid(yes_path[i]) is None or mid(yes_path[j]) is None:
            continue
        a, b = yes_path[i][4], yes_path[j][4]
        if abs(mid(yes_path[i])-mid(yes_path[j])) > 2 or (a-b >= 2000 and a >= 1.5*b):
            return yes_path[i][0]-60, i
    return None, None


def taker_fee(price):
    return math.ceil(7*price*(100-price)/10000)       # cents per contract, 0.07 x p x (1-p) rounded up


def replay(family, e, bars):
    """Every rule's order on one game: (rule, kind, price, filled, net cents per contract, settlement value)."""
    bars = sorted(bars, key=lambda b: b["end_period_ts"])
    if family == "tennis":
        start, i = tennis_start(bars)
        if start is None:
            return None, []
        p = yes_mid(bars[i-1])
    else:
        if e.get("archived"):
            # Last season's expected expirations are rounded and unreliable: the start is the close minus 130
            # minutes (known to about 20 minutes), the price read 25 minutes before it (wcbb_backfill's convention).
            start = min(e["close"], e["settle"])-130*60 if e["close"] else None
            margin = 25*60
        else:
            start, margin = (e["expected"]-3*3600 if e["expected"] else None), 120
        if start is None or start < bars[0]["end_period_ts"]+15*60+margin:
            return None, []
        p = basketball_price(bars, start, margin)
    if p is None:
        return None, []
    yes = p > 50
    fav = p if yes else 100-p
    payout = e["outcome"] if yes else 1-e["outcome"]
    path = path_of(bars, yes)
    lows = [q[3] for q in path if q[0] > start+60 and q[3] is not None]
    out = []

    def rest(rule, bid):
        filled = any(low < bid for low in lows)
        out.append((rule, "rest", bid, filled, 100*payout-bid if filled else 0.0, payout))

    if 90 <= fav < 99:
        for bid, rule in ((80, "dip 80"), (75, "dip 75"), (70, "dip 70"), (60, "dip 60")):
            rest(rule, bid)
    if 80 <= fav < 90:
        for d in ((10, 20) if family == "tennis" else (15,) if family == "wcbb" else ()):
            rest(f"rel {d}", math.floor(fav-d))
    # Takers at ten minutes before the start (tennis: the bar before the detected start).
    at = [b for b in bars if b["end_period_ts"] <= (start-600 if family != "tennis" else start)]
    if at:
        b = at[-1]
        ya, yb = cents(b, "yes_ask", "close"), cents(b, "yes_bid", "close")
        if ya is not None and yb is not None and 0 < yb <= ya < 100:
            if 90 <= fav < 99 and family in ("cbb", "wcbb", "tennis"):
                ask = ya if yes else 100-yb
                if ask < 100:
                    out.append(("basket", "take", ask, True, 100*payout-ask-taker_fee(ask), payout))
            if family == "cbb":
                dog_yes = p <= 50
                dog_price = p if dog_yes else 100-p
                if 35 <= dog_price <= 50:
                    ask = ya if dog_yes else 100-yb
                    dog_pay = e["outcome"] if dog_yes else 1-e["outcome"]
                    if 0 < ask <= dog_price+2:
                        out.append(("underdog", "take", ask, True, 100*dog_pay-ask-taker_fee(ask), dog_pay))
    return fav, out


def interval(nets, draws=4000):
    if len(nets) < 10:
        return None
    rng = random.Random(7)
    means = sorted(sum(rng.choice(nets) for _ in nets)/len(nets) for _ in range(draws))
    return means[int(.025*draws)], means[int(.975*draws)]


def report():
    rows = []
    for archived, (family, series_list) in product((False, True), FAMILIES.items()):
        for series in series_list:
            listed = listing_file(series, archived)
            if not listed.exists():
                continue
            evs = events(json.loads(listed.read_text()), family, archived)
            missing = 0
            for event, e in evs.items():
                path, cache = cache_path(e)
                if not cache.exists():
                    missing += 1
                    continue
                bars = json.loads(cache.read_text()).get("candlesticks") or []
                if len(bars) < WARMUP+5:
                    continue
                fav, orders = replay(family, e, bars)
                day = datetime.fromtimestamp(e["settle"], timezone.utc).date()
                for rule, kind, price, filled, net, payout in orders:
                    rows.append(dict(family=family, series=series, event=event, day=str(day),
                                     period="archive" if e["archived"] else "new" if day >= SPLIT else "before", rule=rule, kind=kind,
                                     price=price, fav=fav, filled=filled, net=net, won=payout > .5))
            if missing:
                print(f"{series}: {missing} of {len(evs)} events not downloaded yet")
    save(OUT/"orders.json", rows)
    groups = defaultdict(list)
    for r in rows:
        groups[(r["family"], r["rule"], r["period"])].append(r)
    table = []
    print(f'\n{"family":7}{"rule":10}{"period":8}{"orders":>7}{"fills":>6}{"win%":>6}{"need":>6}{"c/fill":>8}{"return":>8}  95% interval c/fill')
    for (family, rule, period) in sorted(groups, key=lambda k: (k[0], k[1], ("archive", "before", "new").index(k[2]))):
        g = groups[(family, rule, period)]
        fills = [r for r in g if r["filled"]]
        if not fills:
            print(f"{family:7}{rule:10}{period:8}{len(g):7}{0:6}")
            continue
        won = sum(r["won"] for r in fills)
        paid = sum(r["price"] for r in fills)
        nets = [r["net"] for r in fills]
        ci = interval(nets)
        row = dict(family=family, rule=rule, period=period, orders=len(g), fills=len(fills),
                   win=won/len(fills), needed=paid/len(fills)/100, net=sum(nets)/len(fills), ret=sum(nets)/paid, ci=ci)
        table.append(row)
        print(f'{family:7}{rule:10}{period:8}{len(g):7}{len(fills):6}{100*row["win"]:6.1f}{paid/len(fills):6.1f}'
              f'{row["net"]:+8.2f}{100*row["ret"]:+7.1f}%  {"" if ci is None else f"[{ci[0]:+.1f}, {ci[1]:+.1f}]"}')
    save(OUT/"summary.json", table)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cmd", choices=("download", "report"))
    parser.add_argument("--minutes", type=float, default=60, help="download budget")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    download(args.minutes) if args.cmd == "download" else report()


if __name__ == "__main__":
    main()
