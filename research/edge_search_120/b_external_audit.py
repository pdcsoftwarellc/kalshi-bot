"""Independent raw-evidence checks for the gasoline and actual-IOC calibration studies."""

import argparse
import csv
import json
import math
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from statistics import median

from research.edge_discovery.inventory import ROOT, SNAP
from research.edge_search_120.b_common import dump, load, sha
from research.edge_search_120.c_public import Public

P = ROOT / "research/results/edge-search-120"
OUT = P / "b_external_audit"
GAS = P / "e_gas"
IOC = P / "execution_audit"
ID = "KXAAAGASCDCA-26NOV26"


def ts(s):
    return datetime.fromisoformat(s).timestamp()


def stamp(x):
    return datetime.fromtimestamp(x, UTC).isoformat()


def costs(px):
    q = Decimal(str(px)) / 100
    return (100 * (q + Decimal(".07") * q * (1 - q))).quantize(
        Decimal(".01"), rounding=ROUND_CEILING
    )


def outcome(x):
    if x <= Decimal("-1.5"):
        return "LD"
    if x <= Decimal("-.5"):
        return "SD"
    if x < Decimal(".5"):
        return "MC"
    if x < Decimal("1.5"):
        return "SI"
    return "LI"


def get_nov26_candles():
    listings = load(GAS / "markets.json.gz")["markets"][ID]
    selected = next(m for m in listings if m["ticker"].endswith("-LD"))
    api = Public(ROOT / "data/raw/edge-search-b/external_audit")
    try:
        old = ts(selected["settlement_ts"]) < ts(api.cut["market_settled_ts"])
        path = "/historical/markets/" if old else "/series/KXAAAGASCDCA/markets/"
        bars = api.get(
            path + selected["ticker"] + "/candlesticks",
            start_ts=int(ts(selected["open_time"])) - 60,
            end_ts=int(ts(selected["close_time"])) + 60,
            period_interval=1,
        )
        dump(
            OUT / "nov26-candles.json.gz",
            {"data": bars, "requests": api.refs, "cutoff": api.cut},
        )
    finally:
        api.client.close()


def audit_gas():
    listings = load(GAS / "markets.json.gz")
    receipts = load(GAS / "receipts_v3.json.gz")["by_date"]
    raw = [
        r
        for f in (
            "archive_inputs.json.gz",
            "homepage_inputs.json.gz",
            "commoncrawl_inputs.json.gz",
        )
        for r in load(GAS / f)["rows"]
        if r.get("receipt")
    ]
    windows = load(GAS / "oracle_windows.json.gz")["windows"]
    fees = listings["fees"]
    assert fees["KXAAAGASCDCA"]["fee_type"] == "quadratic" and not fees["overrides"]
    assert (
        fees["KXAAAGASCDCA"]["fee_multiplier"] == 1
        and not fees["KXAAAGASCDCA"]["changes"]
    )
    first = {}
    eligible = []
    earlier = []
    cheap_events = 0
    split_only = {}
    cheap_prints = 0
    known = matching = 0
    missing = []
    for e, markets in listings["markets"].items():
        day = datetime.strptime(e.split("-")[1], "%y%b%d").date()
        win = [
            m for m in markets if Decimal(m["settlement_value_dollars"]) == Decimal(1)
        ]
        assert len(win) == 1
        assert len(markets) == 5 and len({m["close_time"] for m in markets}) == 1
        winner = win[0]
        r = receipts[str(day)]["chronological_official"]
        x = None
        if r:
            a, b = r["current"], r["previous"]
            assert a["value_date"] == str(day) and b["value_date"] == str(
                day - timedelta(days=1)
            )
            # Derive the receipt and price from the original dated extracts,
            # not the exchange winner or a copy of its date-to-receipt field.
            x = 0
            for leg in (a, b):
                rows = [v for v in raw if v["source"] == leg["source"]]
                assert len(rows) >= 1 and all(
                    v["current"]["CA"] == leg["value"] for v in rows
                )
                assert all(v["aaa_asof"] == leg["value_date"] for v in rows)
                x = max(x, max(ts(v["receipt"]) for v in rows))
            assert x == ts(r["receipt_utc"])
            diff = (Decimal(a["value"]) - Decimal(b["value"])) * 100
            known += 1
            matching += winner["ticker"] == e + "-" + outcome(diff)
            entry = math.ceil((x + 60) / 60) * 60
            if ts(winner["open_time"]) <= entry and entry + 75 < ts(
                winner["close_time"]
            ):
                eligible.append(e)
                first[e] = (entry, x, ts(winner["close_time"]))
        else:
            missing.append(str(day))
        w = windows[e]
        assert w["winner"] == winner["ticker"]
        assert len({t["id"] for t in w["trades"]}) == len(w["trades"])
        affordable = [
            t
            for t in w["trades"]
            if w["start"] <= t["ts"] < w["end"]
            and t["block"] is False
            and t["side"] == "yes"
            and costs(t["yes"]) <= 98
        ]
        units = [t for t in affordable if Decimal(t["size"]) >= 1]
        cheap_events += bool(units)
        cheap_prints += len(units)
        if not units:
            for trade in affordable:
                end = trade["ts"]
                group = [t for t in affordable if end - 15 < t["ts"] <= end]
                if sum(Decimal(t["size"]) for t in group) >= 1:
                    split_only[e] = {
                        "trades": group,
                        "confirmation": stamp(end),
                        "source_received": stamp(x) if x else None,
                    }
                    break
        if units and x:
            earlier.append((x - max(t["ts"] for t in units)) / 60)
    assert eligible == [ID]
    entry, source, close = first[ID]
    b = load(OUT / "nov26-candles.json.gz")["data"]["candlesticks"]
    b = sorted(b, key=lambda q: q["end_period_ts"])
    old = [v for v in b if v["end_period_ts"] < source]
    new = [v for v in b if source <= v["end_period_ts"] <= close]
    low = []
    for v in b:
        ask = v["yes_ask"].get("low_dollars")
        if ask and 0 < Decimal(ask) < 1 and costs(Decimal(ask) * 100) <= 98:
            low.append(v["end_period_ts"])
    return {
        "listed_dates": len(listings["markets"]),
        "verified_source_dates": known,
        "source_value_selects_exchange_winner": matching,
        "missing_source_dates": sorted(missing),
        "two_endpoints_open_after_verified_receipt": eligible,
        "nov26": {
            "receipt": stamp(source),
            "decision": stamp(entry),
            "arrival": stamp(entry + 60),
            "close": stamp(close),
            "all_day_candles": len(b),
            "last_candle_before_receipt": old[-1] if old else None,
            "decision_to_close_candles": new,
            "last_intraminute_ask_at_cap_anytime": stamp(max(low)) if low else None,
            "all_winner_trades_from_0300_eastern": len(windows[ID]["trades"]),
        },
        "hindsight_qualified_single_prints": cheap_prints,
        "hindsight_qualified_markets": cheap_events,
        "hindsight_with_source_timing": len(earlier),
        "with_size_split_only_across_multiple_trades": split_only,
        "within_earliest_known_source": sum(v <= 0 for v in earlier),
        "receipt_after_last_trade_minutes": [
            min(earlier),
            median(earlier),
            max(earlier),
        ],
        "source_sha256": {
            p.name: sha(p)
            for p in (
                GAS / "receipts_v3.json.gz",
                GAS / "markets.json.gz",
                GAS / "oracle_windows.json.gz",
                GAS / "archive_inputs.json.gz",
                GAS / "commoncrawl_inputs.json.gz",
                GAS / "homepage_inputs.json.gz",
                OUT / "nov26-candles.json.gz",
            )
        },
    }


def pin_costs():
    path = SNAP / "paper/state.json"
    state = json.loads(path.read_bytes(), parse_float=Decimal)
    investigated = load(IOC / "submission_tape.json.gz")["data"]
    data = {
        o["event"]: {
            "id": o["id"],
            "ticker": o["ticker"],
            "ask": o["price"],
            "side": o["side"],
            "filled": str(o["live"]["filled"]),
            "dollar_cost": str(o["live"]["cost"]),
            "exchange_status": o["live"]["exchange_status"],
        }
        for o in state["orders"]
        if o["rule"] == "cbb_underdog"
        and o["event"] in investigated
        and "order_id" in (o.get("live") or {})
        and "pnl" in o["live"]
        and o["live"]["filled"] > 0
    }
    dump(
        OUT / "college-decimal-costs.json.gz",
        {"sha256": sha(path), "accepted_settled": data},
    )


def audit_ioc():
    college = ROOT / "research/results/next-edges-college"
    public = load(college / "public-inputs.json.gz")["data"]
    near = load(IOC / "submission_tape.json.gz")["data"]
    original = load(OUT / "college-decimal-costs.json.gz")["accepted_settled"]
    stdout = (college / "stdout-order-lines.txt").read_text().splitlines()
    with (college / "events.csv").open() as f:
        allrows = list(csv.DictReader(f))
    rows = [
        r
        for r in allrows
        if r["disposition"] == "accepted settled"
        and r["signal"]
        and r["event"] in public
    ]
    assert len({r["event"] for r in rows}) == len(rows) == len(near)
    report = Counter()
    offsets = []
    weaker = []
    for r in rows:
        e = r["event"]
        side = r["side"]
        saved = original[e]
        assert saved["exchange_status"] == "executed" and saved["ticker"] == r["ticker"]
        assert saved["side"] == side and int(r["id"]) == saved["id"]
        qty = Decimal(saved["filled"])
        avg = Decimal(100) * Decimal(saved["dollar_cost"]) / qty
        assert abs(avg - Decimal(r["actual_price"])) < Decimal(".000000001")
        cap = Decimal(r["ask"])
        sig = float(r["signal"])
        log = sig - 1
        prefix = (
            datetime.fromtimestamp(log, UTC).strftime("%H:%M:%S")
            + " order id="
            + r["id"]
            + " "
        )
        assert (
            sum(v.startswith(prefix) and ("event=" + e + " ") in v for v in stdout) == 1
        )
        arrival = float(r["arrival"])
        assert arrival == sig + 2
        older = {t["id"]: t for t in near[e]}
        later = {t["id"]: t for t in public[e]["trades"]}
        assert len(older) == len(near[e]) and len(later) == len(public[e]["trades"])
        for tid in set(older) & set(later):
            assert older[tid] == later[tid]
        alltrades = {**older, **later}
        at = [
            t
            for t in alltrades.values()
            if log <= t["ts"] <= log + 4
            and not t["block"]
            and t["side"] == side
            and Decimal(str(t[side])) <= cap
        ]
        paid = [t for t in at if Decimal(str(t[side])) == avg]
        exact = [t for t in paid if Decimal(t["size"]) == qty]
        full = sum(Decimal(t["size"]) for t in paid)
        report["real_positive"] += qty >= 1
        report["same_price_covers_volume"] += full >= qty
        report["same_price_volume_exactly_quantity"] += full == qty
        report["unique_print_at_qty_and_price"] += len(exact) == 1
        if len(exact) == 1:
            report["exact_print_after_later_window_begins"] += exact[0]["ts"] > arrival
        if not exact:
            weaker.append(
                {
                    "event": e,
                    "actual": str(qty),
                    "matched_sizes": [t["size"] for t in paid],
                    "matching_seconds": [t["ts"] for t in paid],
                }
            )
        if paid:
            offsets.append(min(t["ts"] for t in paid) - log)
        after = [
            t
            for t in alltrades.values()
            if arrival < t["ts"] <= arrival + 15
            and not t["block"]
            and t["side"] == side
            and Decimal(str(t[side])) <= cap
        ]
        report["later_support"] += sum(Decimal(t["size"]) for t in after) >= 1
    return {
        "counts": dict(report),
        "dates": len({r["date"] for r in rows}),
        "actual_orders": len(rows),
        "aggregates_without_exact_single_print": weaker,
        "first_price_match_seconds_after_log": [
            min(offsets),
            median(offsets),
            max(offsets),
        ],
        "source_sha256": {
            p.name: sha(p)
            for p in (
                college / "events.csv",
                college / "public-inputs.json.gz",
                IOC / "submission_tape.json.gz",
                college / "stdout-order-lines.txt",
                OUT / "college-decimal-costs.json.gz",
            )
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--acquire", action="store_true")
    if parser.parse_args().acquire:
        get_nov26_candles()
        pin_costs()
    findings = {"gas": audit_gas(), "college": audit_ioc()}
    dump(OUT / "checks.json", findings)
    print(findings)
