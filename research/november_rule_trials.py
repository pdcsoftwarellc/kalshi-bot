"""Replay one-contract November rule candidates using public market history.

The sports sample is split by US Eastern game date: tune Nov 1–11, evaluate Nov 12–18,
then report the already-monitored Nov 19–20 separately. The primary earnings panel
excludes the 64 series used in prior research and the five live-recorded series.
A skipped or unfilled entry returns zero. See november-rule-trials.md for assumptions.
"""

import argparse
import json
import math
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paper.earnings import fetch_closes, market_regime, phrase
from research.api_cost import fetch, pages, save, timestamp

OUT = ROOT / "data/processed/november-rule-trials"
EASTERN = ZoneInfo("America/New_York")
SPORT = "KXNCAAMBGAME"


def quotes(bar):
    if not bar:
        return None
    try:
        bid = float(bar["yes_bid"]["close_dollars"]) * 100
        ask = float(bar["yes_ask"]["close_dollars"]) * 100
    except (KeyError, ValueError, TypeError):
        return None
    return (round(bid, 4), round(ask, 4)) if 0 < bid <= ask < 100 else None


def on_side(book, yes):
    return book if yes else (round(100 - book[1], 4), round(100 - book[0], 4))


def rounded_fee(price, maker=False):
    # Conservative whole-cent round-up per one-contract trade, multiplier 1.
    return math.ceil((1.75 if maker else 7) * price / 100 * (1 - price / 100) - 1e-9)


def bars(client, tickers, begin, end, period):
    data = fetch(
        client,
        "/markets/candlesticks",
        {
            "market_tickers": ",".join(tickers),
            "period_interval": period,
            "start_ts": begin,
            "end_ts": end,
        },
    )
    return {
        m["market_ticker"]: {z["end_period_ts"]: z for z in m["candlesticks"]}
        for m in data["markets"]
    }


def contracts(bar):
    return float(bar.get("volume_fp") or 0)


def swept(bar, yes, price):
    value = (bar.get("price") or {}).get("low_dollars" if yes else "high_dollars")
    if value is None or contracts(bar) < 1:
        return False
    trade = float(value) * 100
    return (trade if yes else 100 - trade) < price - 1e-6


def aggregate(rows, pnl, group, alternative=None):
    """Paired net cents per baseline opportunity, resampling whole days or calls."""
    sums = defaultdict(lambda: [0.0, 0])
    for r in rows:
        sums[r[group]][0] += r[pnl] - (r[alternative] if alternative else 0)
        sums[r[group]][1] += 1
    if not sums:
        return {"n": 0}
    data = np.array(list(sums.values()))
    idx = np.random.default_rng(1121).integers(0, len(data), size=(5000, len(data)))
    boot = data[idx].sum(axis=1)
    ci = np.quantile(boot[:, 0] / boot[:, 1], [0.025, 0.975])
    return {
        "n": len(rows),
        "groups": len(data),
        "total": round(data[:, 0].sum(), 2),
        "per_opportunity": round(data[:, 0].sum() / len(rows), 3),
        "ci": np.round(ci, 3).tolist(),
    }


def sport_sample(client, series=SPORT):
    events, starts = {}, {}
    cursor = ""
    while True:
        data = fetch(
            client,
            "/events",
            {
                "series_ticker": series,
                "status": "settled",
                "limit": 200,
                "with_nested_markets": "true",
                "with_milestones": "true",
                "cursor": cursor,
            },
        )
        events.update({e["event_ticker"]: e for e in data["events"]})
        for m in data.get("milestones", []):
            if m["type"] == "basketball_game":
                for e in m.get("primary_event_tickers", []):
                    if e.startswith(series + "-"):
                        starts[e] = int(timestamp(m["start_date"]))
        cursor = data.get("cursor")
        if not cursor:
            break
    blocks = defaultdict(list)
    skipped = Counter()
    for e, row in events.items():
        if e not in starts:
            skipped["no scheduled tip"] += 1
            continue
        tip = starts[e]
        day = datetime.fromtimestamp(tip, EASTERN).date()
        if not date(2026, 11, 1) <= day <= date(2026, 11, 20):
            continue
        markets = sorted(row["markets"], key=lambda m: m["ticker"])
        if (
            len(markets) != 2
            or not row["mutually_exclusive"]
            or any(m.get("settlement_value_dollars") is None for m in markets)
        ):
            skipped["unusable settlement structure"] += 1
            continue
        if tip % 60:
            skipped["subminute tip"] += 1
            continue
        blocks[tip // 3600].append((markets, tip, day.isoformat()))
    rows = []
    for block in sorted(blocks):
        games = blocks[block]
        begin, end = block * 3600 - 31 * 60, (block + 1) * 3600
        for i in range(0, len(games), 40):
            batch = games[i : i + 40]
            tickers = [m["ticker"] for ms, _, _ in batch for m in ms]
            data = bars(client, tickers, begin, end, 1)
            for ms, tip, day in batch:
                tapes = [data.get(m["ticker"], {}) for m in ms]
                at = tip - 10 * 60
                # Require ten historical midpoints and both books at decision.
                # A missing confirmation quote leaves that entry unfilled.
                history = [quotes(tapes[0].get(t)) for t in range(at - 14 * 60, at + 1, 60)]
                mids = [sum(book) / 2 for book in history if book and book[1] - book[0] <= 4]
                if len(mids) < 10:
                    skipped["insufficient pregame quotes"] += 1
                    continue
                mid = median(mids)
                dog_yes = mid <= 50
                fair = mid if dog_yes else 100 - mid
                if not 35 <= fair <= 50:
                    skipped["outside dog band"] += 1
                    continue
                directions = [dog_yes, not dog_yes]
                decision = [quotes(z.get(at)) for z in tapes]
                if not all(decision):
                    skipped["missing decision quotes"] += 1
                    continue
                # Freeze the route and max willingness to pay before observing the next quote.
                offers = [on_side(q, y)[1] for q, y in zip(decision, directions)]
                route = min(range(2), key=lambda j: offers[j])
                limit = offers[route]
                if limit > fair + 2:
                    skipped["outside entry limit"] += 1
                    continue
                tape, yes = tapes[route], directions[route]
                confirm = quotes(tape.get(at + 60))
                paid = on_side(confirm, yes)[1] if confirm else None
                take_ok = paid is not None and paid <= limit
                payout = float(ms[route]["settlement_value_dollars"]) * 100
                if not yes:
                    payout = 100 - payout
                now_net = payout - paid - rounded_fee(paid) if take_ok else 0.0
                volume = [
                    sum(contracts(b) for t, b in z.items() if at - 20 * 60 < t <= at) for z in tapes
                ]
                fav = 1 if dog_yes else 0
                ratio = volume[fav] / sum(volume) if sum(volume) >= 30 and mid != 50 else None
                # Same fixed route. Receive quote at -9; post only if still passive.
                # Strict later print before cancelling at -3; fallback quote at -2.
                bid = limit - 1
                posted = confirm is not None and paid > bid > 0
                filled = posted and any(
                    swept(b, yes, bid) for t, b in tape.items() if at + 60 < t <= tip - 3 * 60
                )
                rest_net = payout - bid - rounded_fee(bid, True) if filled else 0.0
                fallback = quotes(tape.get(tip - 2 * 60))
                catch = on_side(fallback, yes)[1] if fallback else None
                late_ok = catch is not None and catch <= limit
                late_net = payout - catch - rounded_fee(catch) if late_ok else 0.0
                catch_ok = not filled and late_ok
                hybrid = rest_net if filled else late_net
                rows.append(
                    {
                        "event": ms[0]["event_ticker"],
                        "day": day,
                        "share": ratio,
                        "filled": int(take_ok),
                        "maker_filled": int(filled),
                        "fallback_filled": int(catch_ok),
                        "take": now_net,
                        "rest": rest_net,
                        "hybrid": hybrid,
                        "late": late_net,
                        "late_filled": int(late_ok),
                        "tip": tip,
                        "early_ask": paid if take_ok else None,
                        "late_ask": catch if late_ok else None,
                        "payout": payout,
                        "median_mid": mid,
                        "route": ms[route]["ticker"],
                        "side": "yes" if yes else "no",
                        "limit": limit,
                    }
                )
    return rows, dict(skipped)


def sport_report(rows):
    train = [r for r in rows if r["day"] <= "2026-11-11"]
    # Explicitly keep all games as the denominator, including the ones a filter rejects.
    thresholds = (0.60, 2 / 3, 0.75)

    def selected(r, level):
        return r["share"] is not None and r["share"] >= level

    eligible = [v for v in thresholds if sum(selected(r, v) for r in train) >= 10]
    best = max(
        eligible, key=lambda v: sum(r["take"] for r in train if selected(r, v)), default=2 / 3
    )
    out = {
        "trained_share": best,
        "training_grid": {
            str(v): [
                sum(selected(r, v) for r in train),
                round(sum(r["take"] for r in train if selected(r, v)), 2),
            ]
            for v in thresholds
        },
    }
    for r in rows:
        r["crowd"] = r["take"] if selected(r, best) else 0.0
    for label, part in [
        ("train", train),
        ("holdout", [r for r in rows if "2026-11-12" <= r["day"] <= "2026-11-18"]),
        ("previously monitored", [r for r in rows if r["day"] >= "2026-11-19"]),
    ]:
        out[label] = {
            k: aggregate(part, k, "day") for k in ("take", "rest", "hybrid", "late", "crowd")
        }
        out[label]["counts"] = {
            k: sum(r[k] for r in part)
            for k in ("filled", "maker_filled", "fallback_filled", "late_filled")
        }
        out[label]["crowd fills"] = sum(r["filled"] for r in part if selected(r, best))
        out[label]["paired_vs_take"] = {
            k: aggregate(part, k, "day", "take") for k in ("rest", "hybrid", "late", "crowd")
        }
        out[label]["hybrid_vs_late"] = aggregate(part, "hybrid", "day", "late")
    return out


# Frozen Nov 21 discovery universe, after excluding the earlier 64-series study
# and the five recorded issuers. Keep the denominator stable on future runs.
FRESH_SYMBOLS = """
KR WFC DIS YETI DELL TJX ALLY TOL FDX UNH AMZN EBAY LRCX JPM ADBE HLT DPZ RIVN TMUS PYPL
GILD CRWD AAOI ACA UAL RKLB VZ NEE WING ALK CCL SJM HIMS SPOT XOM MKC SNOW WGO GME AMGN
ASTS RACE AXP HPE EA ETOR AMAT DHR LUCID WELL MCD MSFT AVGO GM M LMT MA PANW SNDK MS DAL
LYFT GE TOST TGT FUTU YUM LIN UBER CMG ZM ADOBE SNAP FIG CVNA AAP MRVL COINBASE KMX COST
MU SCHW ADI CSCO F URBN VST NBIS ABT ANET PG SHOP LULU SBUX NYT ORCL CALM GS APH ALIBABA
ANF NKE ACN V NVDA QCOM BA CRCL AVAV KLAR ABBV BLK TFC TSLA ROKU AAL CVX RDDT VSCO CAT
KTOS CRM CAR CBRS LUNR TXN META BB CIEN MRK HOOD AZO GOOGL ATZ ULTA PSKY COHR ASML LEVI
AS DKNG INTC AAPL AC UNP MELI NIO
"""


# Original broad repeat-phrase panel. Its outcomes were previously studied under
# a different rule. Reuse here only as a directional replication check.
PREVIOUS_SYMBOLS = """
ABNB ACI AMC AMD ARITZIA ARM BAC BKNG C CAVA CBRL CELH CHWY COP CRWV DASH DE DEER DKS
DOCUSIGN DOLLARGENERAL DUOL GEV GIS GRAB HD IBM ISRG JNJ KKR KLAC KO LLY LOW MCO MDT MSTR
MTN NEM NFLX OKLO ON PATH PEP PFE PGR PLD PLTR PM RTX RY SFM SKHY SPCX STZ SYUM TLN TMO
TSMC TTWO WEN YOU ZETA ZS
"""


def event_day(ticker):
    try:
        return datetime.strptime(ticker.split("-")[1], "%y%b%d").replace(tzinfo=UTC)
    except (ValueError, IndexError):
        return None


def earnings_markets(client, symbol):
    series = "KXEARNINGSMENTION" + symbol
    markets = list(
        pages(client, "/markets", "markets", series_ticker=series, status="settled", limit=1000)
    )
    events = set()
    for m in markets:
        when = event_day(m["event_ticker"])
        if when and date(2026, 10, 1) <= when.date() <= date(2026, 11, 20):
            events.add(m["event_ticker"])
    if not events:
        return [], {}
    archived = pages(client, "/historical/markets", "markets", series_ticker=series, limit=1000)
    merged = {m["ticker"]: m for m in archived}
    merged.update({m["ticker"]: m for m in markets})
    by_event = defaultdict(list)
    for m in merged.values():
        by_event[m["event_ticker"]].append(m)
    return sorted(events), by_event


def term_groups(markets):
    terms = defaultdict(list)
    for market in markets:
        name = phrase(market.get("yes_sub_title"))
        if name:
            terms[name].append(market)
    return terms


def earnings_call(client, event, history, closes, skipped):
    day = event_day(event)
    cutoff = int(day.timestamp())  # midnight UTC, before the dated call
    decision = cutoff - 4 * 3600
    regime = market_regime(closes, decision)["regime"]
    earlier = [e for e in history if event_day(e) and event_day(e) < day]
    if not earlier:
        skipped["no earlier dated call"] += 1
        return
    previous = max(earlier, key=event_day)
    before, now = term_groups(history[previous]), term_groups(history[event])
    matched = []
    for word in sorted(before.keys() & now.keys()):
        if len(before[word]) != 1 or len(now[word]) != 1:
            continue
        old, current = before[word][0], now[word][0]
        if (
            not old.get("settlement_ts")
            or timestamp(old["settlement_ts"]) > decision
            or old.get("result") not in ("yes", "no")
            or old.get("settlement_value_dollars") is None
            or float(old["settlement_value_dollars"]) != float(old["result"] == "yes")
        ):
            continue
        if (
            timestamp(current["open_time"]) >= decision
            or timestamp(current["close_time"]) <= decision
        ):
            continue
        matched.append((current, old["result"] == "yes"))
    if len(matched) < 4:
        skipped["fewer than four matched terms"] += 1
        return
    tickers = [m["ticker"] for m, _ in matched]
    tapes = bars(client, tickers, decision - 3600, cutoff, 60)
    choices = []
    for m, yes in matched:
        tape = tapes.get(m["ticker"], {})
        book = quotes(tape.get(decision))
        if not book or not 2 <= round(book[1] - book[0], 4) <= 20:
            continue
        midpoint = (book[0] + book[1]) / 2
        bid, ask = on_side(book, yes)
        price = bid + 1
        first = decision + 3600
        confirm = quotes(tape.get(first))
        end = min(cutoff, timestamp(m["close_time"]))
        passive = confirm and first < end and on_side(confirm, yes)[1] > price
        hit = bool(
            passive and any(swept(b, yes, price) for t, b in tape.items() if first < t <= end)
        )
        if m.get("settlement_value_dollars") is None:
            raise ValueError(f"ungraded current market {m['ticker']}")
        cash = float(m["settlement_value_dollars"]) * 100
        payout = cash if yes else 100 - cash
        net = payout - price - rounded_fee(price, maker=True) if hit else 0.0
        buy = on_side(confirm, yes)[1] if confirm and first < end else None
        take = buy is not None and buy <= ask
        take_net = payout - buy - rounded_fee(buy) if take else 0.0
        choices.append(
            {
                "ticker": m["ticker"],
                "yes": yes,
                "delta": midpoint / 100 - int(yes),
                "limit": price,
                "passive": bool(passive),
                "end": end,
                "payout": payout,
                "phrase": m.get("yes_sub_title"),
                "filled": int(hit),
                "net": net,
                "active_ask": buy if take else None,
                "take": int(take),
                "take_net": take_net,
            }
        )
    if len(choices) < 4:
        skipped["fewer than four quoted terms"] += 1
        return
    gap = sum(x["delta"] for x in choices)
    signal = abs(gap) >= 1.5 - 1e-8
    chosen = (
        max(choices, key=lambda x: x["delta"])
        if gap >= 0
        else min(choices, key=lambda x: x["delta"])
    )
    # Expectations under an equal-probability draw of one of the same terms.
    return {
        "event": event,
        "previous": previous,
        "issuer": event.split("-")[0],
        "day": day.date().isoformat(),
        "regime": regime,
        "decision": decision,
        "gap": round(gap, 6),
        "signal": signal,
        "pick": chosen["ticker"],
        "words": len(choices),
        "yes": chosen["yes"],
        "price": chosen["limit"],
        "passive": chosen["passive"],
        "end": chosen["end"],
        "payout": chosen["payout"],
        "phrase": chosen["phrase"],
        "filled": chosen["filled"],
        "pnl": chosen["net"],
        "active_ask": chosen["active_ask"],
        "take": chosen["take"],
        "take_pnl": chosen["take_net"],
        "random": sum(x["net"] for x in choices) / len(choices),
        "random_take": sum(x["take_net"] for x in choices) / len(choices),
    }


def earnings_sample(client, symbols):
    close_path = OUT / "index-closes.json"
    if not close_path.exists():
        save(close_path, fetch_closes())
    closes = json.loads(close_path.read_text())
    counts = Counter()
    rows = []
    for i, symbol in enumerate(symbols, 1):
        events, history = earnings_markets(client, symbol)
        counts["dated calls"] += len(events)
        for event in events:
            row = earnings_call(client, event, history, closes, counts)
            if row:
                rows.append(row)
        if i % 25 == 0:
            print(f"Examined {i} earnings series, {len(rows)} eligible calls", flush=True)
    return rows, dict(counts)


def earnings_prints(client, rows):
    for r in rows:
        r["print_fill"] = 0
        r["active_print"] = 0
        if r["signal"] and (r["passive"] or r["take"]):
            at = r["decision"] + 3600
            side = "yes" if r["yes"] else "no"
            opposite = "no" if r["yes"] else "yes"
            trades = pages(
                client,
                "/markets/trades",
                "trades",
                ticker=r["pick"],
                min_ts=at,
                max_ts=int(r["end"]),
                limit=1000,
            )
            for t in trades:
                when = timestamp(t["created_time"])
                if (
                    t.get("is_block_trade")
                    or float(t["count_fp"]) < 1
                    or not at + 2 <= when < r["end"]
                ):
                    continue
                aggressor = t.get("taker_outcome_side") or t.get("taker_side")
                price = float(t[side + "_price_dollars"]) * 100
                if r["passive"] and aggressor == opposite and price < r["price"] - 1e-6:
                    r["print_fill"] = 1
                if (
                    r["take"]
                    and aggressor == side
                    and when < at + 300
                    and price <= r["active_ask"] + 1e-6
                ):
                    r["active_print"] = 1
        r["active_print_net"] = r["take_pnl"] * r["active_print"]
        r["print_net"] = (r["payout"] - r["price"] - rounded_fee(r["price"], maker=True)) * r[
            "print_fill"
        ]


def earnings_report(rows):
    out = {}
    for label, part in [
        ("eligible", rows),
        ("signals", [r for r in rows if r["signal"]]),
        ("signals_clear", [r for r in rows if r["signal"] and r["regime"] == "clear"]),
        ("more_words", [r for r in rows if r["signal"] and r["gap"] > 0]),
        ("fewer_words", [r for r in rows if r["signal"] and r["gap"] < 0]),
    ]:
        out[label] = {
            "calls": len(part),
            "regimes": dict(Counter(r["regime"] for r in part)),
            "above": sum(r["gap"] > 0 for r in part),
            "fills": sum(r["filled"] for r in part),
            "taker_fills": sum(r["take"] for r in part),
        }
        if label != "eligible":
            out[label]["active_print_fills"] = sum(r["active_print"] for r in part)
            out[label]["active_print_net"] = aggregate(part, "active_print_net", "issuer")
            out[label]["print_fills"] = sum(r["print_fill"] for r in part)
            out[label]["print_net"] = aggregate(part, "print_net", "issuer")
        for strategy, benchmark in [("pnl", "random"), ("take_pnl", "random_take")]:
            out[label][strategy] = aggregate(part, strategy, "issuer")
            out[label][strategy + "_vs_random"] = aggregate(part, strategy, "issuer", benchmark)
            out[label][benchmark] = aggregate(part, benchmark, "issuer")
    return out


def sport_prints(client, rows):
    """Cross-check quoted one-lot buys with ordinary aggressor prints just afterwards."""
    for r in rows:
        tip = r["tip"]
        trades = pages(
            client,
            "/markets/trades",
            "trades",
            ticker=r["route"],
            min_ts=tip - 9 * 60,
            max_ts=tip - 60,
            limit=1000,
        )
        observations = []
        for trade in trades:
            if trade.get("is_block_trade") or float(trade["count_fp"]) < 1:
                continue
            side = trade.get("taker_outcome_side") or trade.get("taker_side")
            if side == r["side"]:
                observations.append(
                    (timestamp(trade["created_time"]), float(trade[side + "_price_dollars"]) * 100)
                )
        for key, at in [("early", tip - 9 * 60), ("late", tip - 2 * 60)]:
            ask = r[key + "_ask"]
            observed = ask is not None and any(
                at + 2 <= t < at + 60 and px <= ask + 1e-6 for t, px in observations
            )
            r[key + "_print"] = int(observed)
            r[key + "_net"] = r["payout"] - ask - rounded_fee(ask) if observed else 0.0


def sport_tape_report(rows, threshold):
    for r in rows:
        r["crowd_net"] = (
            r["early_net"] if r["share"] is not None and r["share"] >= threshold else 0.0
        )
    out = {}
    for name, days in [
        ("all", ("2026-11-01", "2026-11-20")),
        ("train", ("2026-11-01", "2026-11-11")),
        ("holdout", ("2026-11-12", "2026-11-18")),
        ("previously monitored", ("2026-11-19", "2026-11-20")),
    ]:
        part = [r for r in rows if days[0] <= r["day"] <= days[1]]
        out[name] = {k: aggregate(part, k, "day") for k in ("early_net", "late_net", "crowd_net")}
        out[name]["paired_delay"] = aggregate(part, "late_net", "day", "early_net")
        out[name]["counts"] = {k: sum(r[k] for r in part) for k in ("early_print", "late_print")}
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "study", choices=("sports", "tape", "womens", "earnings", "earnings-repeat-panel")
    )
    args = parser.parse_args()
    with httpx.Client(timeout=30, event_hooks={"request": [lambda _: time.sleep(0.65)]}) as client:
        if args.study == "sports":
            rows, counts = sport_sample(client)
            report = sport_report(rows)
        elif args.study == "womens":
            rows, counts = sport_sample(client, "KXNCAAWBGAME")
            sport_prints(client, rows)
            report = {}
            for label, part in [
                ("all", rows),
                ("through Nov 11", [r for r in rows if r["day"] <= "2026-11-11"]),
                ("after Nov 11", [r for r in rows if r["day"] > "2026-11-11"]),
            ]:
                report[label] = {
                    "early": aggregate(part, "take", "day"),
                    "early_tape": aggregate(part, "early_net", "day"),
                    "confirmed": sum(r["early_print"] for r in part),
                    "fills": sum(r["filled"] for r in part),
                }
        elif args.study == "tape":
            rows, counts = sport_sample(client)
            threshold = sport_report(rows)["trained_share"]
            sport_prints(client, rows)
            report = sport_tape_report(rows, threshold)
        else:
            symbols = FRESH_SYMBOLS if args.study == "earnings" else PREVIOUS_SYMBOLS
            rows, counts = earnings_sample(client, symbols.split())
            earnings_prints(client, rows)
            report = earnings_report(rows)
    save(OUT / f"{args.study}-rows.json", rows)
    save(OUT / f"{args.study}-results.json", {"coverage": counts, "results": report})
    print(json.dumps({"coverage": counts, "results": report}, indent=2))


if __name__ == "__main__":
    main()
