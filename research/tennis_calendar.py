"""Public-only tennis rule replay. Run as python -m research.tennis_calendar."""

import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
import gzip
import hashlib
import json

import numpy as np

from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import ROOT, dt, dump, sha
from research.edge_discovery.rules import fee

OUT = ROOT / "research/results/2026-12-10-tennis-calendar"
CACHE = ROOT / "data/raw/tennis-calendar-20261210"
SERIES = (
    "KXATPMATCH",
    "KXWTAMATCH",
    "KXATPCHALLENGERMATCH",
    "KXWTACHALLENGERMATCH",
    "KXITFMATCH",
    "KXITFWMATCH",
)
START = dt("2026-01-01T00:00:00Z")
STOP = dt("2026-12-10T00:00:00Z")
ASOF = dt("2026-12-10T18:00:00Z")
RULES = ("rating_discount", "rating_favorite", "recent_winner", "rising_favorite", "favorite_control")
OUTPUTS = {"primary": OUT, "replication": OUT / "replication", "focused": OUT / "recent-winner-followup"}
MANIFESTS = {
    "primary": "request-manifest.json",
    "replication": "replication-requests.json",
    "focused": "focused-requests.json",
}


def day(t):
    return datetime.fromtimestamp(t, UTC).date().isoformat()


def roster(api, series):
    by_event = defaultdict(dict)
    cut = dt(api.cut["market_settled_ts"])
    for endpoint in ("/historical/markets", "/markets"):
        for m in api.pages(endpoint, "markets", series_ticker=series, limit=1000):
            event = m["event_ticker"]
            assert event.startswith(series + "-") and m["ticker"].startswith(event + "-")
            archived = bool(m.get("settlement_ts") and dt(m["settlement_ts"]) < cut)
            if archived == (endpoint == "/historical/markets"):
                by_event[event][m["ticker"]] = m
    rows = []
    for event, markets in by_event.items():
        if len(markets) != 2:
            continue
        a, b = (markets[k] for k in sorted(markets))
        ids = [(m.get("custom_strike") or {}).get("tennis_competitor") for m in (a, b)]
        if (
            not all(ids)
            or ids[0] == ids[1]
            or not all(m.get("open_time") and m.get("created_time") for m in (a, b))
        ):
            continue
        opened = max(dt(m[k]) for m in (a, b) for k in ("open_time", "created_time"))
        if opened >= STOP:
            continue
        settled = (
            max(dt(m["settlement_ts"]) for m in (a, b))
            if all(m.get("settlement_ts") for m in (a, b))
            else None
        )
        payout = None
        if settled and settled <= ASOF and all(m.get("settlement_value_dollars") is not None for m in (a, b)):
            y, n = (Decimal(m["settlement_value_dollars"]) for m in (a, b))
            if 0 <= y <= 1 and 0 <= n <= 1 and y + n == 1:
                payout = float(y)
        terms = " ".join((a.get("rules_primary") or "").lower().split())
        fixture = hashlib.sha256(terms.encode()).hexdigest() if "match in the " in terms else event
        rows.append(
            dict(
                event=event,
                series=series,
                ticker=a["ticker"],
                ids=ids,
                opened=opened,
                fixture=fixture,
                closed=dt(a["close_time"]),
                settled=settled,
                payout=payout,
                archive=bool(a.get("settlement_ts") and dt(a["settlement_ts"]) < cut),
                waiver=dt(a["fee_waiver_expiration_time"]) if a.get("fee_waiver_expiration_time") else 0,
            )
        )
    # A rescheduled fixture can have two market pairs. Suppress a later opening
    # using the players and contract terms already available when it opens.
    seen = {}
    single = []
    for r in sorted(rows, key=lambda row: (row["opened"], row["event"])):
        key = (tuple(sorted(r["ids"])), r["fixture"])
        if key in seen and r["opened"] - seen[key] <= 3 * 86400:
            continue
        seen[key] = r["opened"]
        single.append(r)
    return single


def rating_probability(a, b):
    return 1 / (1 + 10 ** ((b - a) / 400))


def player_history(rows):
    past = defaultdict(list)
    binary = [r for r in rows if r["payout"] in (0, 1) and r["settled"] is not None]
    for r in sorted(binary, key=lambda r: (r["settled"], r["event"])):
        a, b = r["ids"]
        old = [past[i][-1][1] if past[i] else 1500 for i in (a, b)]
        step = 32 * (r["payout"] - rating_probability(*old))
        for i, rating, won in ((a, old[0] + step, r["payout"]), (b, old[1] - step, 1 - r["payout"])):
            past[i].append((r["settled"], rating, won))
    return past


def state_at(past, player, at):
    records = past.get(player, [])
    n = bisect_left(records, (at,))
    if not n:
        return dict(games=0, rating=1500, last=None, won=None)
    t, r, w = records[n - 1]
    return dict(games=n, rating=r, last=t, won=w)


def quote(bar):
    if float(bar.get("volume_fp", bar.get("volume", 0)) or 0) <= 0:
        return None
    prices = []
    for k in ("yes_bid", "yes_ask"):
        v = bar[k].get("close_dollars", bar[k].get("close"))
        if v is None:
            return None
        prices.append(round(100 * float(v), 6))
    b, a = prices
    return (b, a) if 0 < b < a < 100 and a - b <= 5.000001 else None


def recent_winner_side(players, at):
    if all(x["last"] is not None for x in players):
        for i, side in enumerate(("yes", "no")):
            if (
                players[i]["won"]
                and at - players[i]["last"] <= 48 * 3600
                and at - players[1 - i]["last"] >= 72 * 3600
            ):
                return side
    return None


def select(mid, prior, players, at):
    sides = {"yes": mid, "no": 100 - mid}
    fav = "yes" if mid > 50 else "no"
    choices = {}
    rated = all(x["games"] >= 8 for x in players)
    elo = 100 * rating_probability(*(x["rating"] for x in players))
    diff = elo - mid
    if rated and abs(diff) >= 10 and 15 <= mid <= 85:
        choices["rating_discount"] = "yes" if diff > 0 else "no"
    if 55 <= sides[fav] <= 80:
        choices["favorite_control"] = fav
        if rated and (elo - 50) * (mid - 50) > 0:
            choices["rating_favorite"] = fav
        if prior is not None:
            initial = prior if fav == "yes" else 100 - prior
            if initial > 50 and 3 <= sides[fav] - initial <= 10:
                choices["rising_favorite"] = fav
    if 15 <= mid <= 85:
        side = recent_winner_side(players, at)
        if side:
            choices["recent_winner"] = side
    return choices


def prints(api, market, lo, hi):
    cut = dt(api.cut["trades_created_ts"])
    tape = {}
    for path, start, end in (("/historical/trades", lo, min(cut, hi)), ("/markets/trades", max(cut, lo), hi)):
        if start >= end:
            continue
        for v in api.pages(
            path, "trades", ticker=market, min_ts=int(start) - 1, max_ts=int(end) + 1, limit=1000
        ):
            t = dt(v["created_time"])
            if not lo <= t < hi or v["is_block_trade"]:
                continue
            assert v["ticker"] == market
            tape[v["trade_id"]] = (
                t,
                v.get("taker_outcome_side") or v["taker_side"],
                Decimal(v["count_fp"]),
                Decimal(v["yes_price_dollars"]) * 100,
                Decimal(v["no_price_dollars"]) * 100,
            )
    return sorted(tape.values())


def grade(row, side, b, a, tape, fees):
    prices = (b, a) if side == "yes" else (round(100 - a, 6), round(100 - b, 6))
    result = {}
    for mode, delay, window, index in (("maker", 2, 1800, 0), ("delayed", 60, 1800, 0), ("taker", 2, 60, 1)):
        price = prices[index]
        size = Decimal(0)
        for t, aggressor, q, yp, np_ in tape:
            if not row["at"] + delay <= t < row["at"] + window:
                continue
            print_price = yp if side == "yes" else np_
            if mode == "taker":
                eligible = aggressor == side and print_price <= Decimal(str(price))
            else:
                eligible = (
                    aggressor != side and aggressor in ("yes", "no") and print_price < Decimal(str(price))
                )
            if eligible:
                size += q
                if size >= 1:
                    charge = 0 if row["waiver"] > t else fee(fees, row["event"], t, price, mode != "taker")
                    result[mode] = dict(time=t, price=price, fee=charge)
                    break
    return result


def evaluate(api, row, past, fees):
    r = dict(row, status="no qualifying quote")
    lo = int(row["opened"])
    hi = min(lo + 10800, int(row["closed"]), int(STOP))
    if hi < row["opened"] + 1800:
        return r
    path = (
        f"/historical/markets/{row['ticker']}/candlesticks"
        if row["archive"]
        else f"/series/{row['series']}/markets/{row['ticker']}/candlesticks"
    )
    bars = api.get(path, start_ts=lo, end_ts=hi, period_interval=1)["candlesticks"]
    prior = None
    for bar in sorted(bars, key=lambda x: x["end_period_ts"]):
        t = bar["end_period_ts"]
        if not row["opened"] + 60 <= t < min(row["closed"], STOP) or t > row["opened"] + 10800:
            continue
        top = quote(bar)
        if not top:
            continue
        b, a = top
        mid = (b + a) / 2
        if t < row["opened"] + 1800:
            if prior is None:
                prior = mid
            continue
        players = [state_at(past, i, t) for i in row["ids"]]
        choices = select(mid, prior, players, t)
        if "gate_side" in row:
            side = choices.get("recent_winner")
            choices = {"recent_winner": side} if side == row["gate_side"] else {}
        r.update(status="quoted", at=t, bid=b, ask=a, opening_mid=prior, players=players, choices=choices)
        if choices:
            tape = prints(api, row["ticker"], t + 2, min(t + 1800, row["closed"]))
            r["legs"] = {s: grade(r, s, b, a, tape, fees) for s in ("yes", "no")}
        break
    return r


def followup_matches(candidates, past):
    quarters = defaultdict(list)
    for r in candidates:
        gate = r["opened"] + 1800
        if gate >= min(r["closed"], STOP):
            continue
        players = [state_at(past, i, gate) for i in r["ids"]]
        side = recent_winner_side(players, gate)
        if side:
            quarter = (int(day(r["opened"])[5:7]) - 1) // 3
            quarters[r["series"], quarter].append(dict(r, gate_side=side))
    sampled = []
    for group in quarters.values():
        sampled.extend(sorted(group, key=lambda r: hashlib.sha256(r["event"].encode()).digest())[:180])
    return sampled, sum(len(group) for group in quarters.values())


def evaluate_with_retry(api, row, past, fees):
    try:
        return evaluate(api, row, past, fees)
    except RuntimeError as exc:
        if not str(exc).endswith(": exhausted retries"):
            raise
        # One slow public market request should not discard a completed cohort.
        # Reuse the same request arguments and all previously cached responses.
        return evaluate(api, row, past, fees)


def collect(cohort):
    output = OUTPUTS[cohort]
    api = Public(CACHE, min_interval=0.32)
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            roster_rows = [r for rows in pool.map(lambda s: roster(api, s), SERIES) for r in rows]
            assert len({r["event"] for r in roster_rows}) == len(roster_rows)
            past = player_history(roster_rows)
            groups = defaultdict(list)
            for r in roster_rows:
                if START <= r["opened"] < STOP:
                    groups[r["series"], day(r["opened"])[:7]].append(r)
            selected = []
            eligible_history = None
            for (_, month), group in sorted(groups.items()):
                ranked = sorted(group, key=lambda r: hashlib.sha256(r["event"].encode()).digest())
                if cohort == "focused":
                    selected.extend(ranked[72 if month >= "2026-07" else 36 :])
                elif cohort == "primary":
                    selected.extend(ranked[:36])
                elif month >= "2026-07":
                    selected.extend(ranked[36:72])
            if cohort == "focused":
                selected, eligible_history = followup_matches(selected, past)
            fees = {}
            for s in SERIES:
                desc = api.get("/series/" + s)["series"]
                fees[s] = {k: desc[k] for k in ("fee_type", "fee_multiplier")}
                fees[s]["changes"] = list(
                    api.pages(
                        "/series/fee_changes",
                        "series_fee_change_arr",
                        series_ticker=s,
                        show_historical="true",
                    )
                )
            events = {r["event"] for r in selected}
            fees["overrides"] = [
                o
                for o in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
                if o["event_ticker"] in events
            ]
            print(
                f"{len(roster_rows)} matches in rating history and roster, {len(selected)} sampled",
                flush=True,
            )
            output.mkdir(parents=True, exist_ok=True)
            tmp = output / "matches.jsonl.gz.tmp"
            with gzip.open(tmp, "wt") as out:
                for index, r in enumerate(
                    pool.map(lambda r: evaluate_with_retry(api, r, past, fees), selected), 1
                ):
                    out.write(json.dumps(r, sort_keys=True) + "\n")
                    if index % 300 == 0:
                        print(f"{index}/{len(selected)} matches", flush=True)
            tmp.replace(output / "matches.jsonl.gz")
            dump(
                output / "coverage.json",
                dict(
                    roster={k + " " + m: len(v) for (k, m), v in groups.items()},
                    cutoff_utc=day(ASOF),
                    sample=len(selected),
                    followup_history_eligible=eligible_history,
                    fees=fees,
                    matches_sha256=sha(output / "matches.jsonl.gz"),
                ),
            )
            dump(CACHE / MANIFESTS[cohort], api.requests)
    finally:
        api.client.close()


def trades_for(rows, rule, mode="maker", opposite=False):
    records = []
    for row in rows:
        choice = row.get("choices", {}).get(rule)
        if choice is None:
            continue
        if opposite:
            choice = "no" if choice == "yes" else "yes"
        entry = row["legs"][choice].get(mode)
        cost = net = None
        if entry and entry["fee"] is not None and row["payout"] is not None:
            cost = (entry["price"] + entry["fee"]) / 100
            payout = row["payout"] if choice == "yes" else 1 - row["payout"]
            net = payout - cost
        records.append(
            dict(
                event=row["event"],
                date=day(row["at"]),
                series=row["series"],
                cost=cost,
                net=net,
                unscored=bool(entry and cost is None),
            )
        )
    return records


def stats(records, interval=False):
    fills = [r for r in records if r["cost"] is not None]
    spent = sum(r["cost"] for r in fills)
    net = sum(r["net"] for r in fills)
    count = len(fills)
    result = dict(
        signals=len(records),
        unscored=sum(r["unscored"] for r in records),
        fills=count,
        dates=len({r["date"] for r in fills}),
        cost=round(spent, 6),
        net=round(net, 6),
        roi=round(100 * net / spent, 3) if spent else None,
        net_with_extra_cent=round(net - count / 100, 6),
    )
    if interval and count:
        daily = defaultdict(lambda: np.zeros(2))
        for r in records:
            daily[r["date"]] += (r["cost"] or 0, r["net"] or 0)
        result["without_best_date"] = round(net - max(a[1] for a in daily.values()), 6)
        rng = np.random.default_rng(1210)
        a = np.stack(list(daily.values()))
        boot = a[rng.integers(0, len(a), size=(10000, len(a)))].sum(axis=1)
        roi = 100 * boot[boot[:, 0] > 0, 1] / boot[boot[:, 0] > 0, 0]
        for key, q in (("interval95", [2.5, 97.5]), ("interval_family", [0.625, 99.375])):
            result[key] = np.percentile(roi, q).round(3).tolist()
    return result


def periods(records):
    return {
        "jan_jun": stats([r for r in records if r["date"] < "2026-07-01"], True),
        "jul_sep": stats([r for r in records if "2026-07-01" <= r["date"] < "2026-10-01"], True),
        "oct_dec": stats([r for r in records if r["date"] >= "2026-10-01"], True),
        "jul_dec": stats([r for r in records if r["date"] >= "2026-07-01"], True),
        "all": stats(records, True),
    }


def score(cohort):
    output = OUTPUTS[cohort]
    coverage = json.loads((output / "coverage.json").read_bytes())
    assert sha(output / "matches.jsonl.gz") == coverage["matches_sha256"]
    with gzip.open(output / "matches.jsonl.gz", "rt") as f:
        rows = [json.loads(line) for line in f]
    assert len(rows) == coverage["sample"] == len({r["event"] for r in rows})
    comparisons = {"primary": [], "replication": ["primary"], "focused": ["primary", "replication"]}
    for prior in comparisons[cohort]:
        with gzip.open(OUTPUTS[prior] / "matches.jsonl.gz", "rt") as f:
            original = {json.loads(line)["event"] for line in f}
        assert original.isdisjoint(r["event"] for r in rows)
    for r in rows:
        if "at" not in r:
            continue
        assert r["opened"] + 1800 <= r["at"] <= r["opened"] + 10800 and r["at"] < min(r["closed"], STOP)
        assert all(s["last"] is None or s["last"] < r["at"] for s in r["players"])
        for leg in r.get("legs", {}).values():
            for mode, entry in leg.items():
                delay = 60 if mode == "delayed" else 2
                expiry = 60 if mode == "taker" else 1800
                assert r["at"] + delay <= entry["time"] < min(r["closed"], r["at"] + expiry)
                assert r["settled"] is None or entry["time"] < r["settled"]
                assert entry["fee"] is None or entry["fee"] >= 0
    results = {}
    for rule in ("recent_winner",) if cohort == "focused" else RULES:
        primary = trades_for(rows, rule)
        blocks = periods(primary)
        months = {
            f"2026-{m:02}": stats([r for r in primary if r["date"].startswith(f"2026-{m:02}")])
            for m in range(1, 13)
        }
        tests = {m: periods(trades_for(rows, rule, m)) for m in ("delayed", "taker")}
        held = [r for r in primary if r["date"] >= "2026-07-01"]
        results[rule] = dict(
            maker=blocks,
            monthly=months,
            sensitivity=tests,
            validation_by_tour={s: stats([r for r in held if r["series"] == s]) for s in SERIES},
            opponent=periods(trades_for(rows, rule, opposite=True)),
            clears_paper_screen=all(
                blocks[k]["fills"] >= 20 and blocks[k]["net"] > 0 for k in ("jul_sep", "oct_dec")
            )
            and blocks["jul_dec"]["net_with_extra_cent"] > 0,
        )
    observed = Counter(r["status"] for r in rows)
    eligible = Counter(r["series"] for r in rows if r["status"] == "quoted")
    summary = dict(
        rules=results,
        sampled=len(rows),
        status=dict(observed),
        quoted_by_series=dict(eligible),
        eligible_roster=sum(coverage["roster"].values()),
        openings_from_utc=datetime.fromtimestamp(START, UTC).isoformat(),
        signals_before_utc=datetime.fromtimestamp(STOP, UTC).isoformat(),
        settlements_through_utc=datetime.fromtimestamp(ASOF, UTC).isoformat(),
    )
    dump(output / "metrics.json", summary)
    for name, v in results.items():
        print(
            name,
            {k: (m["fills"], m["net"], m["roi"]) for k, m in v["maker"].items()},
            "screen",
            v["clears_paper_screen"],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("collect", "score"))
    cohort = parser.add_mutually_exclusive_group()
    cohort.add_argument("--replication", dest="cohort", action="store_const", const="replication")
    cohort.add_argument("--focused", dest="cohort", action="store_const", const="focused")
    parser.set_defaults(cohort="primary")
    args = parser.parse_args()
    if args.command == "collect":
        collect(args.cohort)
    else:
        score(args.cohort)
