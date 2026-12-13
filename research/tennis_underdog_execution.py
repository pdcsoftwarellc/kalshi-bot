"""Measure whether a recent-winner underdog bid is both fillable and profitable."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from statistics import median
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import ROOT, SNAP, dt, dump, sha
from research.tennis_calendar import (
    CACHE,
    MANIFESTS,
    OUT,
    OUTPUTS,
    SERIES,
    START,
    STOP,
    day,
    evaluate_with_retry,
    grade,
    player_history,
    prints,
    quote,
    recent_winner_side,
    roster,
    state_at,
)
from research.tennis_summer_attribution import FrozenListings, PRIOR

RESULT = OUT / "underdog-execution"
RAW = CACHE.parent / "tennis-underdog-execution-20261210"
FRESH = RESULT / "validation-matches.jsonl.gz"
BOOKS = RESULT / "recorded-entries.json"
CANDLES = RESULT / "pre-start-prior-bids.json"
CHECKS = ("all", "tight", "active", "both")


def read_rows(path):
    with gzip.open(path, "rt") as src:
        return [json.loads(line) for line in src]


def universe():
    frozen = FrozenListings()
    rows = [r for s in SERIES for r in roster(frozen, s)]
    return rows, player_history(rows)


def event_fees(api, events):
    fees = json.loads((OUT / "coverage.json").read_bytes())["fees"]
    fees["overrides"] = [
        x
        for x in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if x["event_ticker"] in events
    ]
    return fees


def collect_validation():
    old = {r["event"] for folder in OUTPUTS.values() for r in read_rows(folder / "matches.jsonl.gz")}
    rows, history = universe()
    groups = defaultdict(list)
    for r in rows:
        gate = r["opened"] + 1800
        if r["event"] in old or not START <= r["opened"] < STOP or gate >= min(r["closed"], STOP):
            continue
        side = recent_winner_side([state_at(history, i, gate) for i in r["ids"]], gate)
        if side:
            quarter = (int(day(r["opened"])[5:7]) - 1) // 3 + 1
            groups[r["series"], quarter].append(dict(r, gate_side=side))
    sample = []
    for (series, quarter), rs in sorted(groups.items()):
        rs.sort(key=lambda r: hashlib.sha256(r["event"].encode()).digest())
        sample.extend(rs[:48] if series in SERIES[4:] else rs)
    assert old.isdisjoint(r["event"] for r in sample)
    api = Public(RAW, min_interval=0.32)
    try:
        fees = event_fees(api, {r["event"] for r in sample})
        print(f"Collecting {len(sample)} separate matches", flush=True)
        tmp = FRESH.with_suffix(".tmp")
        with ThreadPoolExecutor(max_workers=4) as pool, gzip.open(tmp, "wt") as out:
            for i, r in enumerate(pool.map(lambda r: evaluate_with_retry(api, r, history, fees), sample), 1):
                out.write(json.dumps(r, sort_keys=True) + "\n")
                if i % 200 == 0:
                    print(f"{i}/{len(sample)}", flush=True)
        tmp.replace(FRESH)
        dump(
            RESULT / "validation-coverage.json",
            dict(
                sha256=sha(FRESH),
                source_matches=len(sample),
                available={f"{s} Q{q}": len(v) for (s, q), v in groups.items()},
                fees=fees,
            ),
        )
        dump(RAW / "validation-requests.json", api.requests)
    finally:
        api.client.close()


def book_snapshot(rec, market):
    quote_ts = rec.get("quote_ts")
    if (
        not quote_ts
        or not 0 <= rec["ts"] - quote_ts <= 5
        or not market["opened"] <= quote_ts <= rec["ts"] < market["closed"]
    ):
        return None
    listed = [rec, rec.get("other")]
    if (
        not listed[1]
        or {m["ticker"].rsplit("-", 1)[0] for m in listed} != {market["event"]}
        or listed[0]["ticker"] == listed[1]["ticker"]
    ):
        return None
    book = next((m["quote"] for m in listed if m["ticker"] == market["ticker"]), None)
    if book is None or any(
        book.get(k) is None
        for k in ("yes_bid_dollars", "yes_ask_dollars", "yes_bid_size_fp", "yes_ask_size_fp")
    ):
        return None
    return [round(100 * float(book[key]), 6) for key in ("yes_bid_dollars", "yes_ask_dollars")] + [
        float(book[key]) for key in ("yes_bid_size_fp", "yes_ask_size_fp")
    ]


def collect_books():
    rows, history = universe()
    universe_by_id = {r["event"]: r for r in rows}
    entered = {}
    attempts = set()
    reasons = Counter()
    sources = {}
    for path in sorted((ROOT / "data/raw/live-games").glob("*.jsonl")):
        if not "2026-11-21" <= path.stem < "2026-12-10":
            continue
        sources[path.name] = sha(path)
        with path.open("rb") as src:
            for n, line in enumerate(src, 1):
                if not any(token in line for token in (b'"KXATP', b'"KXWTA', b'"KXITF')):
                    continue
                rec = json.loads(line)
                e = rec["event"]
                t = rec["ts"]
                m = universe_by_id.get(e)
                if not m or t >= STOP:
                    continue
                if e in attempts:
                    prev = entered.get(e)
                    if (
                        prev
                        and "mid_5m" not in prev
                        and prev["at"] + 300 <= rec.get("quote_ts", 0) <= prev["at"] + 360
                    ):
                        top = book_snapshot(rec, m)
                        if top and 0 < top[0] < top[1] < 100:
                            mid = sum(top[:2]) / 2
                            prev["mid_5m"] = mid if prev["side"] == "yes" else 100 - mid
                            prev["mark_quote_at"] = rec["quote_ts"]
                    continue
                if not rec.get("start") or not 0 < dt(rec["start"]) - t <= 1800:
                    continue
                state = rec.get("state") or {}
                if (
                    state.get("status") not in ("not_started", "scheduled", "created", "sch")
                    or state.get("live_data_delayed") is True
                ):
                    continue
                top = book_snapshot(rec, m)
                if not top:
                    continue
                attempts.add(e)
                side = recent_winner_side([state_at(history, p, t) for p in m["ids"]], t)
                if not side:
                    reasons["player history"] += 1
                    continue
                b, a, nb, na = top
                price, ask, queue, offer = top if side == "yes" else (100 - a, 100 - b, na, nb)
                mid = (price + ask) / 2
                if not 0 < price < ask < 100 or ask - price > 5.000001 or queue <= 0 or offer < 1:
                    reasons["spread or size"] += 1
                    continue
                if not 15 <= mid < 50:
                    reasons["price band"] += 1
                    continue
                entered[e] = dict(
                    at=t,
                    event=e,
                    series=m["series"],
                    quote_at=rec["quote_ts"],
                    side=side,
                    mid=mid,
                    bid=price,
                    ask=ask,
                    bid_size=queue,
                    ask_size=offer,
                    yes_bid=b,
                    yes_ask=a,
                    source=f"{path.name}#{n}",
                    scheduled=rec["start"],
                    ticker=m["ticker"],
                    closed=m["closed"],
                    payout=m["payout"],
                    waiver=m["waiver"],
                )
    api = Public(RAW / "recorded-books", min_interval=1.0)
    try:
        fees = event_fees(api, set(entered))

        def replay(row):
            t = row["at"]
            tape = prints(api, row["ticker"], t + 2, min(t + 1800, row["closed"]))
            row["legs"] = grade(row, row["side"], row["yes_bid"], row["yes_ask"], tape, fees)
            return row

        print(
            f"{len(attempts)} recorded pre-start paired books, {len(entered)} eligible underdogs", flush=True
        )
        results = [replay(r) for r in entered.values()]
        dump(BOOKS, dict(first_books=len(attempts), excluded=dict(reasons), sources=sources, rows=results))
        dump(RAW / "recorded-books" / "requests.json", api.requests)
    finally:
        api.client.close()


def decision(row, side, legs, bid, mid, conditions, gross=False):
    y = row["payout"]
    if side == "no" and y is not None:
        y = 1 - y
    result = dict(
        event=row["event"],
        series=row["series"],
        date=day(row["at"]),
        at=row["at"],
        bid=bid,
        mid=mid,
        **conditions,
    )
    for mode, leg in legs.items():
        if y is None or (leg["fee"] is None and not gross):
            result[mode] = dict(unscored=True)
        else:
            cost = leg["price"] + (0 if gross else leg["fee"])
            result[mode] = dict(cost=round(cost, 6), net=round(100 * y - cost, 6), at=leg["time"])
    return result


def collect_prior_bids():
    records = json.loads(BOOKS.read_bytes())["rows"]
    frozen = FrozenListings()
    settlements = {r["ticker"]: r["settled"] for series in SERIES for r in roster(frozen, series)}
    api = Public(RAW / "prior-bids", min_interval=0.4)
    try:

        def fetch(r):
            lo, hi = r["at"] - 600, r["at"] - 60
            settled = settlements[r["ticker"]]
            path = (
                f"/historical/markets/{r['ticker']}/candlesticks"
                if settled and settled < dt(api.cut["market_settled_ts"])
                else f"/series/{r['series']}/markets/{r['ticker']}/candlesticks"
            )
            bars = api.get(path, start_ts=int(lo) - 60, end_ts=int(hi), period_interval=1)["candlesticks"]
            for bar in sorted(bars, key=lambda x: x["end_period_ts"], reverse=True):
                top = quote(bar)
                if lo <= bar["end_period_ts"] <= hi and top:
                    bid = top[0] if r["side"] == "yes" else 100 - top[1]
                    return dict(
                        event=r["event"],
                        prior_ts=bar["end_period_ts"],
                        prior_bid=bid,
                        bid_declined=r["bid"] <= bid - 1 + 1e-8,
                    )
            return dict(event=r["event"])

        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = list(pool.map(fetch, records))
        dump(CANDLES, rows)
        dump(RAW / "prior-bids" / "requests.json", api.requests)
    finally:
        api.client.close()


def archive_signals(path, manifest, cache, history, gross=False):
    requests = json.loads(manifest.read_bytes())
    candles = {
        r["path"].split("/")[-2]: (key, r)
        for key, r in requests.items()
        if r["path"].endswith("/candlesticks")
    }
    output = []
    for r in read_rows(path):
        side = r.get("choices", {}).get("recent_winner")
        if side is None:
            continue
        gate = r["opened"] + 1800
        if recent_winner_side([state_at(history, i, gate) for i in r["ids"]], gate) != side:
            continue
        b, a = r["bid"], r["ask"]
        bid = b if side == "yes" else 100 - a
        mid = round((a + b) / 2 if side == "yes" else 100 - (a + b) / 2, 6)
        if not 15 <= mid < 50:
            continue
        key, request = candles[r["ticker"]]
        root = cache if request["source"] == "public" else SNAP / "raw/cost-research-v1"
        data = (root / (key + ".json")).read_bytes()
        assert hashlib.sha256(data).hexdigest() == request["sha256"]
        bars = json.loads(data)["candlesticks"]
        at = r["at"]
        assert len([bar for bar in bars if bar["end_period_ts"] == at]) == 1
        previous = [
            bar
            for bar in bars
            if at - 600 <= bar["end_period_ts"] < at and bar["end_period_ts"] - 60 >= r["opened"]
        ]
        active = any(float(bar.get("volume_fp", bar.get("volume", 0)) or 0) >= 1 for bar in previous)
        tight = a - b <= 2.000001
        output.append(
            decision(
                r,
                side,
                r["legs"][side],
                bid,
                mid,
                dict(
                    tight=tight,
                    active=active,
                    both=tight and active,
                    spread=round(a - b, 6),
                    last_activity=max(
                        (
                            bar["end_period_ts"]
                            for bar in previous
                            if float(bar.get("volume_fp", bar.get("volume", 0)) or 0) >= 1
                        ),
                        default=None,
                    ),
                ),
                gross,
            )
        )
    return output


def summarize(rows, mode="maker"):
    fills = [r for r in rows if mode in r]
    known = [r for r in fills if "net" in r[mode]]
    cost = sum(r[mode]["cost"] for r in known)
    net = sum(r[mode]["net"] for r in known)
    daily = defaultdict(float)
    for r in known:
        daily[r["date"]] += r[mode]["net"]
    return dict(
        orders=len(rows),
        fills=len(fills),
        scored=len(known),
        dates=len({r["date"] for r in known}),
        cost_dollars=round(cost / 100, 6),
        net_dollars=round(net / 100, 6),
        return_pct=100 * net / cost if cost else None,
        fill_pct=100 * len(fills) / len(rows) if rows else None,
        net_cents_per_order=net / len(rows) if rows and len(fills) == len(known) else None,
        stress_net_dollars=round((net - len(known)) / 100, 6),
        net_without_best_fill_date_dollars=round((net - max(daily.values())) / 100, 6) if daily else None,
    )


def matched(rows, flag, mode="maker"):
    groups = defaultdict(lambda: [[], []])
    for r in rows:
        if mode in r and "net" not in r[mode]:
            continue
        groups[(r["series"], int(r["mid"] // 10))][int(r[flag])].append(r)
    daily = defaultdict(lambda: np.zeros(4))
    matched_pass = matched_control = 0
    weighted_fills = [0.0, 0.0]
    for control, selected in groups.values():
        if not control or not selected:
            continue
        matched_pass += len(selected)
        matched_control += len(control)
        for side, grp in enumerate((control, selected)):
            weight = len(selected) / len(grp)
            for r in grp:
                daily[r["date"]][2 * side : 2 * side + 2] += [weight, weight * r.get(mode, {}).get("net", 0)]
                weighted_fills[side] += weight * (mode in r)
    if not daily:
        return dict(screened=0, controls=0)
    a = np.stack(list(daily.values()))
    n0, p0, n1, p1 = a.sum(axis=0)
    rng = np.random.default_rng(121026)
    boot = a[rng.integers(len(a), size=(10000, len(a)))].sum(axis=1)
    keep = boot[(boot[:, 0] > 0) & (boot[:, 2] > 0)]
    interval = np.percentile(keep[:, 3] / keep[:, 2] - keep[:, 1] / keep[:, 0], [2.5, 97.5])
    return dict(
        screened=matched_pass,
        controls=matched_control,
        screened_fill_pct=100 * weighted_fills[1] / n1,
        control_fill_pct=100 * weighted_fills[0] / n0,
        screened_cents=p1 / n1,
        control_cents=p0 / n0,
        difference=p1 / n1 - p0 / n0,
        interval95=interval.tolist(),
    )


def study(rows, flags, primary):
    assert len(rows) == len({r["event"] for r in rows})
    result = {}
    for flag in flags:
        selected = rows if flag == "all" else [r for r in rows if r[flag]]
        result[flag] = summarize(selected)
    selected = [r for r in rows if r[primary]]
    result["quarterly"] = {
        str(q): summarize([r for r in selected if (int(r["date"][5:7]) - 1) // 3 + 1 == q])
        for q in range(1, 5)
    }
    result["comparison"] = matched(rows, primary)
    if primary == "both":
        result["activity_comparison"] = matched(rows, "active")
    result["alternate_execution"] = {mode: summarize(selected, mode) for mode in ("taker", "delayed")}
    return result


def book_followup(records, market_rows, sources):
    entries = {r["event"]: r for r in records}
    markets = {r["event"]: r for r in market_rows if r["event"] in entries}
    result = defaultdict(dict)
    # Diagnostic only. Choose a nonfilled control before looking at either later quote.
    pool = {r["event"]: r for r in records if "maker" not in r["legs"]}
    marks = {}
    for r in sorted(records, key=lambda x: (x["at"], x["event"])):
        if "maker" not in r["legs"]:
            continue
        fill_time = r["legs"]["maker"]["time"]
        marks[r["event"]] = fill_time
        until_start = dt(r["scheduled"]) - r["at"]
        candidates = [
            c
            for c in pool.values()
            if c["series"] == r["series"]
            and int(c["mid"] // 10) == int(r["mid"] // 10)
            and abs(c["at"] - r["at"]) <= 7 * 86400
            and abs(dt(c["scheduled"]) - c["at"] - until_start) <= 600
        ]
        if candidates:
            c = min(
                candidates,
                key=lambda x: (
                    abs(x["mid"] - r["mid"]),
                    abs(dt(x["scheduled"]) - x["at"] - until_start),
                    abs(x["at"] - r["at"]),
                    x["event"],
                ),
            )
            marks[c["event"]] = c["at"] + (fill_time - r["at"])
            result[r["event"]]["control_event"] = c["event"]
            pool.pop(c["event"])
    for filename, digest in sorted(sources.items()):
        path = ROOT / "data/raw/live-games" / filename
        assert sha(path) == digest
        with path.open("rb") as src:
            for line in src:
                if not any(s in line for s in (b'"KXATP', b'"KXWTA', b'"KXITF')):
                    continue
                rec = json.loads(line)
                e = rec["event"]
                if e not in entries:
                    continue
                original = entries[e]
                t = rec.get("quote_ts") or 0
                anchor = marks.get(e)
                follow = result[e]
                recheck = "next_ask" not in follow and original["at"] + 2 <= t <= original["at"] + 30
                prior = original["at"] - 600 <= t <= original["at"] - 60 and rec["ts"] < original["at"]
                after_fill = (
                    anchor is not None
                    and "post_fill_mid" not in follow
                    and "control_mid" not in follow
                    and anchor + 300 <= t <= anchor + 360
                )
                if not (recheck or after_fill or prior):
                    continue
                top = book_snapshot(rec, markets[e])
                if not top:
                    continue
                b, a, bid_size, ask_size = top
                if original["side"] == "no":
                    b, a, ask_size = 100 - a, 100 - b, bid_size
                if prior and 0 < b < a < 100 and a - b <= 5.000001 and t > follow.get("previous_ts", 0):
                    follow.update(previous_ts=t, previous_bid=b, bid_declined=original["bid"] <= b - 1 + 1e-8)
                if recheck:
                    follow.update(
                        next_ask=a,
                        next_ask_size=ask_size,
                        next_quote_ts=t,
                        ask_persisted=0 < a <= original["ask"] + 1e-8 and ask_size >= 1,
                    )
                if after_fill and 0 < b < a < 100:
                    if "maker" in original["legs"]:
                        follow.update(post_fill_mid=(a + b) / 2, post_fill_quote_ts=t)
                    else:
                        follow.update(control_mid=(a + b) / 2, control_quote_ts=t, control_anchor=anchor)
    return result


def score():
    market_rows, history = universe()
    all_rows = {}
    old_ids = set()
    for name, folder in OUTPUTS.items():
        path = folder / "matches.jsonl.gz"
        assert sha(path) == json.loads((folder / "coverage.json").read_bytes())["matches_sha256"]
        old_ids.update(r["event"] for r in read_rows(path))
        all_rows[name] = archive_signals(path, CACHE / MANIFESTS[name], CACHE, history)
    assert sha(FRESH) == json.loads((RESULT / "validation-coverage.json").read_bytes())["sha256"]
    assert old_ids.isdisjoint(r["event"] for r in read_rows(FRESH))
    all_rows["validation"] = archive_signals(FRESH, RAW / "validation-requests.json", RAW, history)
    prior_cache = CACHE.parent / "tennis-summer-attribution-20261210"
    assert sha(PRIOR) == json.loads((PRIOR.parent / "coverage-2025.json").read_bytes())["matches_sha256"]
    all_rows["2025_gross"] = archive_signals(PRIOR, prior_cache / "requests.json", prior_cache, history, True)
    explored = sum([all_rows[k] for k in OUTPUTS], [])
    results = {
        name: study(rows, CHECKS, "both")
        for name, rows in [
            ("explored", explored),
            ("validation", all_rows["validation"]),
            ("2025_gross", all_rows["2025_gross"]),
        ]
    }
    evidence = json.loads(BOOKS.read_bytes())
    recorded = evidence["rows"]
    later = book_followup(recorded, market_rows, evidence["sources"])
    books = []
    for r in recorded:
        condition = dict(
            smaller_queue=r["bid_size"] <= r["ask_size"],
            bid_size=r["bid_size"],
            ask_size=r["ask_size"],
            mid_5m=r.get("mid_5m"),
            **later[r["event"]],
        )
        books.append(decision(r, r["side"], r["legs"], r["bid"], r["mid"], condition))
    books_result = study(books, ("all", "smaller_queue"), "smaller_queue")
    for name, rs in (
        ("all", books),
        ("smaller_queue", [r for r in books if r["smaller_queue"]]),
        ("larger_queue", [r for r in books if not r["smaller_queue"]]),
    ):
        marks = [r["mid_5m"] - r["mid"] for r in rs if r["mid_5m"] is not None]
        after_fill = [r["post_fill_mid"] - r["bid"] for r in rs if "post_fill_mid" in r]
        books_result[name] = dict(
            **summarize(rs),
            mark_count=len(marks),
            mean_mid_move_5m_cents=float(np.mean(marks)) if marks else None,
            post_fill_marks=len(after_fill),
            median_post_fill_cents=median(after_fill) if after_fill else None,
            post_fill_below_bid=sum(v < -1e-8 for v in after_fill),
            repeat_quote_count=sum("ask_persisted" in r for r in rs),
            ask_persisted=sum(r.get("ask_persisted", False) for r in rs),
            taker=summarize(rs, "taker"),
            median_bid_size=median(r["bid_size"] for r in rs) if rs else None,
            median_ask_size=median(r["ask_size"] for r in rs) if rs else None,
        )
    books_result["taker_comparison"] = matched(books, "smaller_queue", "taker")
    trends = {}
    for month in ("all", *sorted({r["date"][:7] for r in books})):
        subset = [r for r in books if month == "all" or r["date"].startswith(month)]
        trends[month] = {
            label: summarize([r for r in subset if r.get("bid_declined") == condition])
            for label, condition in (("falling", True), ("flat_or_rising", False), ("unknown", None))
        }
    books_result["prior_bid_trend"] = trends
    candles = {r["event"]: r for r in json.loads(CANDLES.read_bytes())}
    assert set(candles) == {r["event"] for r in books}
    for r in books:
        candle = candles[r["event"]]
        if "bid_declined" in candle:
            assert r["at"] - 600 <= candle["prior_ts"] <= r["at"] - 60
            r.update(
                candle_bid_declined=candle["bid_declined"],
                candle_prior_ts=candle["prior_ts"],
                candle_prior_bid=candle["prior_bid"],
            )
    overlap = [r for r in books if "bid_declined" in r and "candle_bid_declined" in r]
    separate = [r for r in books if "bid_declined" not in r]
    books_result["candle_trend"] = dict(
        dual_coverage=len(overlap),
        agree=sum(r["bid_declined"] == r["candle_bid_declined"] for r in overlap),
        separate={
            label: summarize([r for r in separate if r.get("candle_bid_declined") == condition])
            for label, condition in (("falling", True), ("flat_or_rising", False), ("unknown", None))
        },
    )
    lookup = {r["event"]: r for r in books}
    pairs = [(r, lookup[r["control_event"]]) for r in books if "control_event" in r]
    changes = [
        (r["post_fill_mid"] - r["mid"], c["control_mid"] - c["mid"])
        for r, c in pairs
        if "post_fill_mid" in r and "control_mid" in c
    ]
    books_result["post_fill_control"] = dict(
        matched=len(pairs),
        observed=len(changes),
        median_filled_change=median(a for a, b in changes) if changes else None,
        median_unfilled_change=median(b for a, b in changes) if changes else None,
        median_paired_difference=median(a - b for a, b in changes) if changes else None,
    )
    prior_times = {r["event"]: r["at"] for r in explored + all_rows["validation"]}
    shared = [r for r in books if r["event"] in prior_times]
    books_result["overlap_with_calendar"] = dict(
        events=len(shared),
        decisions_within_30s=sum(abs(r["at"] - prior_times[r["event"]]) <= 30 for r in shared),
    )
    books_result["by_month"] = {
        month: study(
            [r for r in books if r["date"].startswith(month)], ("all", "smaller_queue"), "smaller_queue"
        )
        for month in sorted({r["date"][:7] for r in books})
    }
    results["recorded"] = books_result
    all_rows["recorded"] = books
    dump(RESULT / "metrics.json", results)
    with gzip.open(RESULT / "decisions.jsonl.gz", "wt") as out:
        for name, rs in all_rows.items():
            for r in rs:
                out.write(json.dumps(dict(cohort=name, **r), sort_keys=True) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["validation", "books", "prior-bids", "score"])
    args = cli.parse_args()
    if args.command == "validation":
        collect_validation()
    elif args.command == "books":
        collect_books()
    elif args.command == "prior-bids":
        collect_prior_bids()
    else:
        score()
