"""Two pre-specified one-contract Kalshi replays. Public GETs and local research files only."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import sys
import time

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import midnight, pages, save, timestamp
from research.daily_fuel_tsa import window_trades
from research.game_state import RAW as ESPN_RAW, plays, schedule
from research.nba_thresholds import cash, paced_client
from research.public_signal_replay import cents, market_candles

RAW = ROOT / "data/raw/game-edges-2026-12-01"
OUT = ROOT / "data/processed/game-edges-2026-12-01"
LEDGER = ROOT / "research/results/2026-12-01-game-edges.jsonl"
PROTOCOL = ROOT / "research/2026-12-01-game-edges-protocol.md"
DIGEST = "9de2f15ca5d7f47d17fee0e846ae74b6e3097313b9c8a53b62c4d6c863d1ec96"
PERIODS = {"development": (date(2026, 1, 1), date(2026, 3, 31)),
           "holdout": (date(2026, 10, 20), date(2026, 11, 30))}
DAY = timedelta(days=1)
NHL_CODES = {"NJD": "NJ", "SJS": "SJ", "TBL": "TB", "LAK": "LA", "WSH": "WAS",
             "VEG": "VGK", "MON": "MTL", "CLB": "CBJ"}


def dates(begin, end):
    for i in range((end - begin).days + 1):
        yield begin + i * DAY


def cached_url(client, filename, url):
    path = RAW / filename
    if path.exists():
        return json.loads(path.read_text())
    for attempt in range(5):
        try:
            r = client.get(url)
            r.raise_for_status()
            result = r.json()
            save(path, result)
            return result
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)


def fixtures_nba(client, begin, end):
    fixtures = []
    for d in dates(begin, end):
        rows = schedule(client, "nba", d)
        # The old ESPN reader can return [] after a transport failure. A valid empty day is cached.
        if not (ESPN_RAW / "nba" / f"day-{d:%Y%m%d}.json").exists():
            raise RuntimeError(f"Missing ESPN schedule {d}")
        for g in rows:
            fixtures.append(dict(day=d, id=g["id"], start=g["start"], **g["teams"]))
    return fixtures


def fixtures_nhl(client, begin, end):
    covered, fixtures = set(), []
    for offset in range(0, (end-begin).days+1, 7):
        start = begin + offset * DAY
        response = cached_url(client, f"nhl-{start}.json", f"https://api-web.nhle.com/v1/schedule/{start}")
        for slate in response["gameWeek"]:
            d = date.fromisoformat(slate["date"])
            if not begin <= d <= end or d in covered:
                continue
            covered.add(d)
            for g in slate["games"]:
                h, a = g["homeTeam"], g["awayTeam"]
                fixtures.append(dict(day=d, id=g["id"], start=int(timestamp(g["startTimeUTC"])),
                                     home=NHL_CODES.get(h["abbrev"], h["abbrev"]),
                                     away=NHL_CODES.get(a["abbrev"], a["abbrev"]), kind=g["gameType"],
                                     home_goals=h.get("score"), away_goals=a.get("score"),
                                     finish=g.get("gameOutcome", {}).get("lastPeriodType")))
    if covered != set(dates(begin, end)):
        raise RuntimeError(f"Missing NHL schedule days: {set(dates(begin, end))-covered}")
    return fixtures


def market_pairs(client, series, begin, end, cutoff, listing_pages=pages):
    # The historical listing filters by series; date filtering is local.
    groups = defaultdict(dict)
    lookback = begin - 7 * DAY
    paths = []
    if midnight(lookback) < cutoff:
        paths.append(("/historical/markets", {}))
    if midnight(end + 4 * DAY) > cutoff:
        paths.append(("/markets", dict(min_close_ts=midnight(lookback), max_close_ts=midnight(end+4*DAY))))
    for path, params in paths:
        for m in listing_pages(client, path, "markets", series_ticker=series, limit=1000, **params):
            event = m["event_ticker"]
            try:
                stamp = event.split("-")[1][:7]
                d = date.fromisoformat(time.strftime("%Y-%m-%d", time.strptime(stamp, "%y%b%d")))
            except (ValueError, IndexError):
                continue
            if lookback <= d <= end:
                groups[d, event][m["ticker"]] = (m, path.startswith("/historical"))
    result = defaultdict(list)
    for (d, event), markets in groups.items():
        if len(markets) != 2:
            continue
        teams = [t.rsplit("-", 1)[1] for t in sorted(markets)]
        if series == "KXNHLGAME":
            teams = [NHL_CODES.get(t, t) for t in teams]
        m, historical = markets[min(markets)]
        result[d, frozenset(teams)].append(dict(event=event, market=m, yes=teams[0], archived=historical,
                                               both_listed=max(timestamp(v[0]["open_time"]) for v in markets.values())))
    return {key: v[0] for key, v in result.items() if len(v) == 1}


def teams(g):
    return frozenset([g["home"], g["away"]])


def past_result(g, pairs, at):
    pair = pairs.get((g["day"], teams(g)))
    if not pair:
        return None
    m = pair["market"]
    if not m.get("settlement_ts") or timestamp(m["settlement_ts"]) >= at or m.get("result") not in ("yes", "no"):
        return None
    winner = pair["yes"] if m["result"] == "yes" else next(iter(teams(g) - {pair["yes"]}))
    return dict(event=pair["event"], settled=m["settlement_ts"], winner=winner)


def setup_nba(client, g, yesterday, pairs, audit):
    opponents = [p for p in yesterday if teams(g) & teams(p)]
    if len(opponents) != 1 or len(teams(g) & teams(opponents[0])) != 1:
        return
    prior = opponents[0]
    audit["unequal_rest_schedule"] += 1
    log = plays(client, "nba", g["id"])
    if not (ESPN_RAW / "nba" / f"game-{g['id']}.json").exists():
        raise RuntimeError(f"Missing NBA plays {g['id']}")
    # The compact ESPN cache stores regulation seconds left, including subsequent periods.
    zeros = [p for p in log if p[1] == 2 and p[2] == 1440]
    if not zeros:
        audit["missing_halftime_clock"] += 1
        return
    at = ceil((zeros[0][0] + 120) / 60) * 60
    if any(p[1] >= 3 and p[0] <= at - 120 for p in log):
        audit["resumed_on_delayed_feed"] += 1
        return
    latest = max(p[0] for p in zeros if p[0] <= at - 120)
    scores = {(p[3], p[4]) for p in zeros if p[0] == latest}
    if len(scores) != 1:
        audit["ambiguous_score"] += 1
        return
    home, away = scores.pop()
    if abs(home-away) > 8:
        return
    proof = past_result(prior, pairs, at)
    if not proof:
        audit["prior_completion_unverified"] += 1
        return
    return dict(at=at, team=next(iter(teams(g)-teams(prior))), halftime=[home, away],
                clock_zero_ts=zeros[0][0], score_ts=latest, prior=[proof])


def setup_nhl(g, previous, pairs, audit):
    if g["kind"] != 2:
        return
    at = (g["start"] - 600) // 60 * 60
    prior, labels = [], {}
    for team in (g["home"], g["away"]):
        p = previous.get(team)
        if not p or p["kind"] != 2 or not 1 <= (g["day"]-p["day"]).days <= 7:
            return
        if p["finish"] not in ("REG", "OT", "SO") or p["home_goals"] == p["away_goals"]:
            return
        winner = p["home"] if p["home_goals"] > p["away_goals"] else p["away"]
        labels[team] = (winner == team, p["finish"])
        prior.append((p, winner))
    buy = [t for t, (won, how) in labels.items() if not won and how in ("OT", "SO")]
    if len(buy) != 1 or (True, "REG") not in labels.values():
        return
    evidence = []
    for p, winner in prior:
        proof = past_result(p, pairs, at)
        if not proof or proof["winner"] != winner:
            audit["prior_result_unverified"] += 1
            return
        evidence.append(dict(proof, finish=p["finish"]))
    return dict(at=at, team=buy[0], prior=evidence)


def execution(side, cap, tape, ticker):
    strict = buyer = None
    for t in tape:
        assert t["ticker"] == ticker
        px = round(100 * float(t[side + "_price_dollars"]), 4)
        aggressor = t.get("taker_outcome_side") or t["taker_side"]
        assert aggressor in ("yes", "no")
        same = aggressor == side
        if (not same and px < cap and strict is None) or (same and px <= cap and buyer is None):
            proof = dict(id=t["trade_id"], ts=t["created_time"], size=t["count_fp"], side=aggressor, price=px)
            if same:
                buyer = proof
            else:
                strict = proof
    return dict(side=side, cap=cap, through=strict, buyer=buyer)


def orders(client, r, pair, cutoff):
    if not pair:
        return dict(r, skip="no unique team market")
    m, at = pair["market"], r["at"]
    ticker = m["ticker"]
    r.update(event=pair["event"], ticker=ticker, yes=pair["yes"])
    if pair["both_listed"] > at or timestamp(m["close_time"]) <= at:
        return dict(r, skip="market not open")
    bars = market_candles(client, ticker, pair["archived"], at-60, at)
    exact = [b for b in bars if b["end_period_ts"] == at]
    if len(exact) != 1:
        return dict(r, skip="missing minute close")
    bid, ask = (cents(exact[0], f) for f in ("yes_bid", "yes_ask"))
    r.update(bid=bid, ask=ask)
    if bid is None or ask is None or not 0 < bid < ask < 100 or ask-bid > 4.00001 or not 30 <= bid+ask <= 170:
        return dict(r, skip="quote gate")
    side = "yes" if r["team"] == pair["yes"] else "no"
    control = "yes" if bid+ask >= 100 else "no"
    end = min(at+60, int(timestamp(m["close_time"])))
    tape = window_trades(client, ticker, at, end, cutoff) if end > at+2 else []
    arms = {s: execution(s, ask if s == "yes" else round(100-bid, 4), tape, ticker) for s in {side, control}}
    if not m.get("settlement_value_dollars") or not m.get("settlement_ts"):
        raise ValueError(f"Unscored order on {ticker}")
    return dict(r, candidate=arms[side], favorite=arms[control], window_end=end, prints=len(tape),
                yes_cash=100*float(m["settlement_value_dollars"]), settled=m["settlement_ts"])


def collect(client, period, sport, cutoffs, *, bounds=None, listing_pages=pages):
    begin, end = bounds or PERIODS[period]
    fixtures = (fixtures_nba if sport == "nba" else fixtures_nhl)(client, begin-7*DAY, end)
    groups = defaultdict(list)
    for g in fixtures:
        groups[g["day"]].append(g)
    pairs = market_pairs(client, "KXNBAGAME" if sport == "nba" else "KXNHLGAME",
                         begin, end, timestamp(cutoffs["market_settled_ts"]), listing_pages)
    audit = Counter()
    work, previous = [], {}
    for d in dates(begin-7*DAY, end):
        for g in groups[d]:
            if d < begin:
                continue
            audit["scheduled_games"] += 1
            pair = pairs.get((d, teams(g)))
            audit["matched_games"] += bool(pair)
            if sport == "nba":
                signal = setup_nba(client, g, groups[d-DAY], pairs, audit)
            else:
                signal = setup_nhl(g, previous, pairs, audit)
            if signal:
                work.append((dict(day=str(d), fixture=g["id"], start=g["start"], **signal), pair))
        for g in groups[d]:
            previous.update({t: g for t in teams(g)})
    print(period, sport, len(work), "eligible games before book checks", flush=True)
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(lambda args: orders(client, *args, timestamp(cutoffs["trades_created_ts"])), work)), audit


def depth_checks(rows):
    by_event = {r["event"]: r for r in rows if "candidate" in r}
    by_date = defaultdict(dict)
    for event, r in by_event.items():
        # Include the preceding UTC day when the observation window straddles midnight.
        for offset in (0, -30):
            stamp = time.strftime("%Y-%m-%d", time.gmtime(r["at"]+offset))
            by_date[stamp][event] = r
    latest = {}
    for stamp, needed in sorted(by_date.items()):
        path = ROOT / "data/raw/live-games" / f"{stamp}.jsonl"
        if not path.exists():
            continue
        with path.open() as f:
            for line in f:
                r = json.loads(line)
                event = r["event"]
                if event not in needed:
                    continue
                signal = needed[event]
                qt = r.get("quote_ts")
                if (qt is not None and signal["at"]-30 <= qt <= r["ts"] <= signal["at"]
                        and qt > latest.get(event, {}).get("quote_ts", 0)):
                    market = next((m for m in (r, r.get("other")) if m and m["ticker"] == signal["ticker"]), None)
                    if market:
                        latest[event] = dict(quote_ts=qt, received=r["ts"], quote=market["quote"],
                                             status=r["state"].get("status"), recorded_start=r["start"],
                                             period=r["state"].get("period"), clock=r["state"].get("period_remaining_time"),
                                             score=[r["state"].get("home_points"), r["state"].get("away_points")])
    for event, depth in latest.items():
        r = by_event[event]
        q = depth["quote"]
        b, a = (100*float(q[k]) if q.get(k) is not None else None for k in ("yes_bid_dollars", "yes_ask_dollars"))
        for arm in ("candidate", "favorite"):
            s = r[arm]
            yes = s["side"] == "yes"
            size = float(q.get("yes_ask_size_fp" if yes else "yes_bid_size_fp") or 0)
            ok = b is not None and a is not None and 0 < b < a < 100 and a-b <= 4.00001
            offer = a if yes else None if b is None else 100-b
            depth[arm] = dict(size=size, offer=offer, supported=bool(ok and size >= 1 and offer <= s["cap"]+1e-8))
        r["listing"] = depth


def flows(r, arm, field="through", worse=0):
    order = r.get(arm)
    if not order or not order[field]:
        return (0, 0)
    paid = cash(order["cap"] + worse, True, grid=1)
    proceeds = r["yes_cash"] if order["side"] == "yes" else 100-r["yes_cash"]
    return paid, proceeds


def lift(paid, received):
    return None if not paid else 100 * (received / paid - 1)


def totals(rows, arm, field="through", worse=0):
    flow = [flows(r, arm, field, worse) for r in rows]
    paid, received = map(sum, zip(*flow)) if flow else (0, 0)
    fills = sum(c > 0 for c, _ in flow)
    return dict(fills=fills, paid=paid, received=received, lift=lift(paid, received),
                net_signal=(received-paid)/len(rows) if rows else None,
                fill_pct=100*fills/len(rows) if rows else None)


def intervals(rows):
    # Resample the cohort of signal dates; each drawn date retains both arms and all misses.
    days = defaultdict(lambda: np.zeros(4))
    for r in rows:
        c, p = flows(r, "candidate")
        fc, fp = flows(r, "favorite")
        days[r["day"]] += (1, c, p, (p-c)-(fp-fc))
    if not days:
        return {}
    data = np.stack([days[d] for d in sorted(days)])
    rng = np.random.default_rng(1201)
    n, cost, proceeds, delta = data[rng.integers(len(data), size=(10000, len(data)))].sum(axis=1).T
    valid = cost > 0
    def ci(a):
        return np.quantile(a, [.025, .975]).tolist() if len(a) else None
    return dict(lift=ci(100*(proceeds[valid]/cost[valid]-1)), net_signal=ci((proceeds-cost)/n),
                delta_signal=ci(delta/n), zero_cost_draws=int((~valid).sum()))


def summary(rows, period, *, calendar_days=None):
    if len({r["fixture"] for r in rows}) != len(rows):
        raise ValueError("Duplicate game")
    n = len(rows)
    c, f = (totals(rows, a) for a in ("candidate", "favorite"))
    def profit(r):
        cost, received = flows(r, "candidate")
        return received-cost
    best = max((r for r in rows if flows(r, "candidate")[0]), key=profit, default=None)
    depth = [r for r in rows if "listing" in r]
    supported = [r for r in depth if r["listing"]["candidate"]["supported"]]
    if calendar_days is None:
        begin, end = PERIODS[period]
        calendar_days = (end-begin).days+1
    paired = defaultdict(Counter)
    for r in rows:
        cost, payout = flows(r, "candidate")
        control_cost, control_payout = flows(r, "favorite")
        if cost and control_cost:
            group = "both"
        elif cost:
            group = "candidate_only"
        elif control_cost:
            group = "favorite_only"
        else:
            group = "neither"
        paired[group]["games"] += 1
        paired[group]["delta_cents"] += payout-cost-control_payout+control_cost
    return dict(signals=n, dates=len({r["day"] for r in rows}), orders=sum("candidate" in r for r in rows),
                filled_dates=len({r["day"] for r in rows if flows(r, "candidate")[0]}), paired_fills=dict(paired),
                skip=dict(Counter(r["skip"] for r in rows if "skip" in r)), candidate=c, favorite=f,
                delta_signal=c["net_signal"]-f["net_signal"] if n else None, ci=intervals(rows),
                same_side_control=sum("candidate" in r and r["candidate"]["side"] == r["favorite"]["side"] for r in rows),
                stressed=totals(rows, "candidate", worse=1), best_game=best and best["event"],
                without_best=totals([r for r in rows if r is not best], "candidate"),
                buyer=totals(rows, "candidate", field="buyer"), listing_observations=len(depth),
                sized_at_cap=len(supported), sized_and_filled=totals(supported, "candidate"),
                expected_month=c["fills"]*30.44/calendar_days)


def archived_report(ledger_path=LEDGER):
    groups = defaultdict(list)
    coverage = {}
    with ledger_path.open() as ledger:
        for line in ledger:
            item = json.loads(line)
            key = item["period"], item["sport"]
            if "coverage" in item:
                assert item["protocol_sha256"] == DIGEST
                coverage[key] = item["coverage"]
            else:
                groups[key].append(item["game"])
    results = {key: summary(groups[key], key[0]) for key in coverage}
    for key, audit in coverage.items():
        result = results[key]
        if key[0] == "holdout":
            decision = "needs data"
            if result["candidate"]["fills"] >= 12:
                stressed = result["stressed"]["lift"]
                delta = result["delta_signal"]
                if stressed <= 0 and delta <= 0:
                    decision = "drop"
                elif (stressed > 0 and delta > 0 and result["without_best"]["lift"] > 0
                      and result["expected_month"] >= 8
                      and results["development", key[1]]["candidate"]["net_signal"] > 0):
                    decision = "paper-test"
            result["decision"] = decision
        print(*key, json.dumps(dict(coverage=audit, **result)))


def export_ledger():
    lines = []
    for period in PERIODS:
        for sport in ("nba", "nhl"):
            prefix = OUT / f"{period}-{sport}"
            result = json.loads(Path(f"{prefix}-summary.json").read_text())
            rows = json.loads(Path(f"{prefix}-games.json").read_text())
            assert result["protocol_sha256"] == DIGEST
            assert result["candidate"] == summary(rows, period)["candidate"]
            tag = dict(period=period, sport=sport)
            lines.append(dict(tag, protocol_sha256=DIGEST, coverage=result["coverage"]))
            lines.extend(dict(tag, game=row) for row in rows)
    LEDGER.parent.mkdir(exist_ok=True)
    LEDGER.write_text("".join(json.dumps(line, separators=(",", ":")) + "\n" for line in lines))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("period", choices=[*PERIODS, "report", "export"],
                    help="Replay historical data, export the dated ledger, or report offline from that ledger")
    ap.add_argument("--ledger", type=Path, help="Read the offline report ledger from this path")
    args = ap.parse_args()
    if args.ledger is not None and args.period != "report":
        ap.error("--ledger applies only to the offline report")
    if sha256(PROTOCOL.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("The registered protocol changed")
    if args.period == "report":
        return archived_report(args.ledger or LEDGER)
    if args.period == "export":
        return export_ledger()
    with paced_client() as client:
        cutoff = cached_url(client, "cutoff.json", "https://external-api.kalshi.com/trade-api/v2/historical/cutoff")
        for sport in ("nba", "nhl"):
            rows, audit = collect(client, args.period, sport, cutoff)
            depth_checks(rows)
            result = dict(protocol_sha256=DIGEST, coverage=dict(audit), **summary(rows, args.period))
            save(OUT / f"{args.period}-{sport}-games.json", rows)
            save(OUT / f"{args.period}-{sport}-summary.json", result)
            print(args.period, sport, json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
