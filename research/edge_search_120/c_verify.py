"""Independently check cash, quote decisions, evidence IDs and pinned raw receipts."""

import argparse
import hashlib
from collections import Counter, defaultdict
from decimal import ROUND_CEILING, Decimal

import numpy as np

from research.edge_search_120.c_public import ASOF, CACHE, ROOT, dump, load, timestamp

D = Decimal


def cent(value):
    return D(str(value))


def fee_cents(price, multiplier):
    price = cent(price)
    return (D(".07") * multiplier * price * (1 - price / 100)).quantize(
        D(".01"), rounding=ROUND_CEILING
    )


def raw_files(out):
    refs = {
        **load(out / "coverage.json")["requests"],
        **load(out / "execution_requests.json.gz"),
    }
    for key, receipt in refs.items():
        f = CACHE / (key + ".json.gz")
        match = hashlib.sha256(f.read_bytes()).hexdigest() == receipt["file_sha256"]
        if not match:
            f = CACHE / (key + "." + receipt["file_sha256"] + ".json.gz")
            assert (
                f.exists()
                and hashlib.sha256(f.read_bytes()).hexdigest() == receipt["file_sha256"]
            )
        yield receipt, load(f)


def raw_bar(b):
    bid = b.get("yes_bid") or {}
    ask = b.get("yes_ask") or {}
    if bid.get("close_dollars") is None or ask.get("close_dollars") is None:
        return None
    bpx = 100 * D(bid["close_dollars"])
    apx = 100 * D(ask["close_dollars"])
    v = cent(b.get("volume_fp") or 0)
    changed = any(
        q.get("low_dollars") is not None
        and q.get("high_dollars") is not None
        and D(q["low_dollars"]) != D(q["high_dollars"])
        for q in [bid, ask]
    )
    if 0 < bpx < apx < 100 and (changed or v > 0):
        return bpx, apx
    return None


def verify(name):
    out = ROOT / "research/results/edge-search-120" / name
    universe = load(out / "markets.json.gz")
    ledger = load(out / "event_ledger.json.gz")
    summary = load(out / "summary.json")
    bars = {}
    prints = {}
    markets = {}
    series = {}
    overrides = []
    request_count = 0
    all_ids = {}
    for request, data in raw_files(out):
        request_count += 1
        path = request["path"]
        params = request["params"]
        if path == "/markets/candlesticks":
            for g in data["markets"]:
                for b in g["candlesticks"]:
                    bars[(g["market_ticker"], b["end_period_ts"])] = raw_bar(b)
        elif path.startswith("/historical/markets/") and path.endswith("/candlesticks"):
            for b in data["candlesticks"]:
                bars[(path.split("/")[3], b["end_period_ts"])] = raw_bar(b)
        elif path in ("/markets/trades", "/historical/trades"):
            ticker = params["ticker"]
            pts = prints.setdefault(ticker, {})
            for trade in data["trades"]:
                assert ticker == trade["ticker"]
                tid = trade["trade_id"]
                if tid in all_ids:
                    assert trade == all_ids[tid]
                all_ids[tid] = trade
                pts[tid] = trade
        elif path in ("/markets", "/historical/markets"):
            for m in data["markets"]:
                if m["ticker"] in markets:
                    assert m["close_time"] == markets[m["ticker"]]["close_time"]
                selected = (
                    "ticker",
                    "event_ticker",
                    "open_time",
                    "close_time",
                    "floor_strike",
                    "settlement_ts",
                    "expiration_value",
                    "settlement_value_dollars",
                    "strike_type",
                )
                compact = {k: m.get(k) for k in selected}
                series_name = m["ticker"].split("-")[0]
                primary = m.get("rules_primary") or ""
                compact["same_index_rule"] = (
                    (
                        "sixty seconds" in primary
                        and "BRTI" in primary
                        and "is above" in primary
                    )
                    if series_name == "KXBTCD"
                    else ("sixty seconds" in primary and "is at least" in primary)
                )
                markets[m["ticker"]] = compact
        elif path.startswith("/series/") and path != "/series/fee_changes":
            item = data["series"]
            assert item["fee_type"] == "quadratic"
            series[item["ticker"]] = cent(item["fee_multiplier"])
        elif path == "/series/fee_changes":
            assert not data["series_fee_change_arr"], (
                "independent fee audit requires support for dated changes"
            )
        elif path == "/events/fee_changes":
            overrides.extend(data["event_fee_changes"])
    relevant = set(series)
    assert not [r for r in overrides if r["event_ticker"].split("-")[0] in relevant], (
        "manual fee overrides need audit"
    )
    by_event = defaultdict(list)
    for row in markets.values():
        by_event[row["event_ticker"]].append(row)
    statuses = Counter()
    tally = {}
    for row in ledger:
        close = int(timestamp(row["close"]))
        meta = universe[str(close)]
        status = row["status"]
        statuses[status] += 1
        if not meta["eligible"]:
            assert status == meta["status"]
            continue
        decision = int(timestamp(row["decision"]))
        arrival = int(timestamp(row["arrival"]))
        assert arrival == decision + 60
        if name == "c1":
            q, lo, hi = [meta[k]["ticker"] for k in ("quarter", "lower", "higher")]
            assert all(markets[t]["same_index_rule"] for t in (q, lo, hi))
            assert markets[q]["strike_type"] == "greater_or_equal" and all(
                markets[t]["strike_type"] == "greater" for t in (lo, hi)
            )
            ref = markets[meta["reference_ticker"]]
            assert timestamp(ref["settlement_ts"]) <= decision
            assert timestamp(ref["close_time"]) == close - 900 and cent(
                ref["expiration_value"].replace(",", "")
            ) == cent(meta["reference"])
            a = cent(meta["reference"])
            eligible = [
                m
                for m in by_event[meta["lower"]["event_ticker"]]
                if timestamp(m["open_time"]) <= decision
            ]
            lower = max(
                cent(m["floor_strike"])
                for m in eligible
                if cent(m["floor_strike"]) <= a - D(".01")
            )
            higher = min(
                cent(m["floor_strike"])
                for m in eligible
                if cent(m["floor_strike"]) >= a + D(".01")
            )
            assert lower == cent(markets[lo]["floor_strike"]) and higher == cent(
                markets[hi]["floor_strike"]
            )
            ref_book, blo, bhi = [
                bars.get((ticker, decision)) for ticker in (q, lo, hi)
            ]
            if not all((ref_book, blo, bhi)):
                assert status == "missing_decision_quote"
                continue
            af, bf = series["KXBTCD"], series["KXBTC15M"]
            opts = []
            for tick, side, px, rb in [
                (lo, "yes", blo[1], ref_book[0]),
                (hi, "no", 100 - bhi[0], 100 - ref_book[1]),
            ]:
                adv = rb - fee_cents(rb, bf) - px - fee_cents(px, af)
                opts.append((-adv, tick, side, px))
            neg, tick, side, cap = min(opts)
            assert cent(row["advantage"]) == -neg
            trigger = -neg >= 3
        else:
            b, e = (meta[k]["ticker"] for k in ("btc", "eth"))
            books = [
                [bars.get((tick, decision + off)) for off in [-60, 0]]
                for tick in [b, e]
            ]
            if not all(q for pair in books for q in pair):
                assert status == "missing_decision_quote"
                continue
            if any(y - x > 6 for pair in books for x, y in pair):
                assert status == "spread_outside"
                continue
            mids = [[sum(q) / 2 for q in pair] for pair in books]
            if any(pair[0] < 25 or pair[0] > 75 for pair in mids):
                assert status == "initial_price_outside"
                continue
            db, de = [m1 - m0 for m0, m1 in mids]
            if db == 0:
                assert status == "no_btc_change"
                continue
            side = "yes" if db > 0 else "no"
            tick = e
            cap = books[1][1][1] if db > 0 else 100 - books[1][1][0]
            trigger = abs(db) >= 8 and (de if db > 0 else -de) <= 2
        assert (row["ticker"], row["side"], cent(row["cap"]), row["trigger"]) == (
            tick,
            side,
            cap,
            trigger,
        )
        aq = bars.get((tick, arrival))
        if not aq:
            assert status == "missing_arrival_quote"
            continue
        px = aq[1] if side == "yes" else 100 - aq[0]
        assert px == cent(row["arrival_ask"])
        if px > cap:
            assert status == "observed_over_cap"
        else:
            hits = []
            unknown_print_classification = False
            for t in prints.get(tick, {}).values():
                if not (arrival < timestamp(t["created_time"]) <= arrival + 15):
                    continue
                aggressor = t.get("taker_outcome_side") or t.get("taker_side")
                unknown_print_classification |= t.get(
                    "is_block_trade"
                ) is None or aggressor not in {"yes", "no"}
                if t.get("is_block_trade") is not False or aggressor != side:
                    continue
                if D(t["count_fp"]) >= 1 and 100 * D(t[side + "_price_dollars"]) <= px:
                    hits.append(t["trade_id"])
            if not hits and unknown_print_classification:
                assert status == "incomplete_tape_metadata"
                continue
            if not hits:
                assert status == "observed_no_print"
            else:
                expiry = markets[tick]["settlement_ts"]
                if (
                    not expiry
                    or timestamp(expiry) > ASOF
                    or markets[tick]["settlement_value_dollars"] is None
                ):
                    assert status == "missing_settlement"
                    continue
                assert status == "supported_fill" and row["support_print"]["id"] in hits
        assert row["scorable"]
        mult = series[tick.split("-")[0]]
        if status == "supported_fill":
            value = 100 * D(markets[tick]["settlement_value_dollars"])
            val = value if side == "yes" else 100 - value
            assert row["control_fill"] and row["candidate_fill"] == trigger
            for variant, premium in [
                ("actual", px),
                ("worse", min(100, px + 1)),
                ("cap", cap),
            ]:
                net = val - premium - fee_cents(premium, mult)
                assert cent(row["control_net_" + variant]) == net
                assert cent(row["candidate_net_" + variant]) == (net if trigger else 0)
        else:
            assert row["candidate_net_actual"] == row["control_net_actual"] == 0
        info = tally.setdefault(row["split"], [0, 0, 0, D(0), D(0)])
        for i, x in enumerate(
            (
                1,
                row["candidate_fill"],
                row["control_fill"],
                cent(row["candidate_net_actual"]),
                cent(row["control_net_actual"]),
            )
        ):
            info[i] += x
    for lab, (n, k, b, net, control) in tally.items():
        s = summary[lab]
        assert (s["scorable"], s["candidate_fills"], s["control_fills"]) == (n, k, b)
        assert abs(net / n - cent(s["actual"]["candidate"]["net_per_event"])) < D(
            "1e-8"
        )
        assert abs((net - control) / n - cent(s["actual"]["paired_per_event"])) < D(
            "1e-8"
        )
    independent_intervals = {}
    generator = np.random.default_rng(160627)
    for label in ("dev", "holdout"):
        keep = [r for r in ledger if r["split"] == label]
        clusters = sorted({r["date"] for r in keep})
        if len(clusters) < 2:
            continue
        if not any(r.get("scorable") for r in keep):
            continue
        mat = np.array(
            [
                [
                    sum(
                        r["candidate_net_actual"]
                        for r in keep
                        if r.get("scorable") and r["date"] == day
                    ),
                    sum(
                        r["paired"]
                        for r in keep
                        if r.get("scorable") and r["date"] == day
                    ),
                    sum(r.get("scorable", False) for r in keep if r["date"] == day),
                ]
                for day in clusters
            ]
        )
        counts = generator.multinomial(
            len(clusters), [1 / len(clusters)] * len(clusters), size=50000
        )
        aggregate = counts @ mat
        aggregate = aggregate[aggregate[:, 2] > 0]
        bands = np.quantile(
            aggregate[:, :2] / aggregate[:, 2, None], [0.003125, 0.996875], axis=0
        ).T.round(6)
        independent_intervals[label] = {
            "candidate": bands[0].tolist(),
            "paired": bands[1].tolist(),
            "distinct_calendar_dates": len(clusters),
        }
    report = {
        "independent_99_375_date_intervals": independent_intervals,
        "verified": True,
        "requests_verified": request_count,
        "raw_market_tickers": len(markets),
        "raw_trade_ids": len(all_ids),
        "quote_timestamps_checked": len(bars),
        "ledger_events": len(ledger),
        "statuses": statuses,
    }
    dump(out / "verification.json", report)
    print(name, report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("test", choices=["c1", "c2", "both"], nargs="?", default="both")
    a = p.parse_args()
    for name in ["c1", "c2"] if a.test == "both" else [a.test]:
        verify(name)
