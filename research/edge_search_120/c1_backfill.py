"""Freeze hourly inventory, then retrieve only the required quotes and prints."""

import argparse
import math
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from research.edge_discovery.rules import fee, quote
from research.edge_search_120.c_public import ASOF, ROOT, Public, dump, load, timestamp

OUT = ROOT / "research/results/edge-search-120/c1"
RAW = ROOT / "data/raw/edge-search-120-c"
START = int(timestamp("2026-11-01T00:00:00+00:00"))
CUT = int(timestamp("2026-11-22T00:00:00+00:00"))


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat()


def markets(api, series, start, end):
    cutoff = timestamp(api.cut["market_settled_ts"])
    routes = ["/markets"] if start >= cutoff else ["/historical/markets", "/markets"]
    found = {}
    for route in routes:
        for m in api.pages(
            route,
            "markets",
            series_ticker=series,
            min_close_ts=start - 1,
            max_close_ts=end + 1,
            limit=1000,
        ):
            if start <= timestamp(m["close_time"]) <= end:
                old = m.get("settlement_ts") and timestamp(m["settlement_ts"]) < cutoff
                if (route == "/historical/markets") == bool(old):
                    found[m["ticker"]] = m
    return found.values()


def inventory(api):
    OUT.mkdir(exist_ok=True, parents=True)
    dates = []
    universe = {}
    for start in range(START, int(ASOF), 86400):
        end = min(start + 86399, int(ASOF))
        quarter = list(markets(api, "KXBTC15M", start - 901, end))
        fixed = list(markets(api, "KXBTCD", start, end))
        dates.append(
            {
                "date": iso(start)[:10],
                "quarter_markets": len(quarter),
                "fixed_markets": len(fixed),
                "fixed_events": len({m["event_ticker"] for m in fixed}),
            }
        )
        qt = {int(timestamp(m["close_time"])): m for m in quarter}
        hh = {}
        for m in fixed:
            hh.setdefault(int(timestamp(m["close_time"])), []).append(m)
        for t in range(start, end + 1, 3600):
            row = {"close": t, "eligible": False}
            m, p = qt.get(t), qt.get(t - 900)
            if not (m and p and hh.get(t)):
                row["status"] = "missing_market_family"
            elif not (
                p.get("settlement_ts")
                and timestamp(p["settlement_ts"]) <= t - 300
                and p.get("expiration_value")
            ):
                row["status"] = "previous_reference_unpublished"
            else:
                try:
                    anchor = Decimal(str(p["expiration_value"]).replace(",", ""))
                    opening = Decimal(str(m["floor_strike"]))
                except (InvalidOperation, TypeError, ValueError):
                    anchor = opening = None
                if anchor is None or abs(opening - anchor) > Decimal(".005"):
                    row["status"] = "opening_reference_disagreement"
                elif not (
                    m.get("strike_type") == "greater_or_equal"
                    and m.get("market_type") == "binary"
                    and "BRTI before" in m["rules_primary"]
                    and "at least" in m["rules_primary"]
                    and m.get("custom_strike", {}).get("round_digits") == "2"
                    and timestamp(m["open_time"]) == t - 900
                ):
                    row["status"] = "updown_rules"
                else:
                    listed = [
                        z
                        for z in hh[t]
                        if timestamp(z["open_time"]) <= t - 300
                        and z.get("floor_strike") is not None
                    ]
                    lower = [
                        z
                        for z in listed
                        if Decimal(str(z["floor_strike"])) <= anchor - Decimal(".01")
                    ]
                    higher = [
                        z
                        for z in listed
                        if Decimal(str(z["floor_strike"])) >= anchor + Decimal(".01")
                    ]
                    if not (lower and higher):
                        row["status"] = "unbracketed"
                    else:
                        lo = max(lower, key=lambda z: (z["floor_strike"], z["ticker"]))
                        hi = min(higher, key=lambda z: (z["floor_strike"], z["ticker"]))
                        if not all(
                            z.get("market_type") == "binary"
                            and z.get("strike_type") == "greater"
                            and "(BRTI) before" in z["rules_primary"]
                            and "is above" in z["rules_primary"]
                            and "60 RTI prices" in z["rules_secondary"]
                            and (z.get("custom_strike") or {}).get("round_digits")
                            == "2"
                            for z in [lo, hi]
                        ):
                            row["status"] = "fixed_rules"
                        else:
                            row.update(
                                status="metadata_ready",
                                eligible=True,
                                reference=float(anchor),
                                reference_ticker=p["ticker"],
                                reference_settlement_ts=p["settlement_ts"],
                                quarter=compact(m),
                                lower=compact(lo),
                                higher=compact(hi),
                            )
            universe[str(t)] = row
        print("C1 inventory", dates[-1], flush=True)
    dump(
        OUT / "coverage.json",
        {
            "dates": dates,
            "as_of": iso(ASOF),
            "cutoffs": api.cut,
            "selection": Counter(x["status"] for x in universe.values()),
            "requests": api.refs,
        },
    )
    dump(OUT / "markets.json.gz", universe)


def compact(m):
    keys = [
        "ticker",
        "event_ticker",
        "open_time",
        "close_time",
        "market_type",
        "strike_type",
        "floor_strike",
        "custom_strike",
        "rules_primary",
        "rules_secondary",
        "settlement_ts",
        "settlement_value_dollars",
    ]
    result = {k: m.get(k) for k in keys}
    if not result["settlement_ts"] or timestamp(result["settlement_ts"]) > ASOF:
        result.update(settlement_ts=None, settlement_value_dollars=None)
    return result


def bar(r):
    def val(s, k):
        value = r.get(s, {}).get(k + "_dollars")
        return None if value is None else round(float(value) * 100, 6)

    moved = any(
        val(s, "high") is not None
        and val(s, "low") is not None
        and val(s, "high") != val(s, "low")
        for s in ("yes_bid", "yes_ask")
    )
    return {
        "end": r["end_period_ts"],
        "bid": val("yes_bid", "close"),
        "ask": val("yes_ask", "close"),
        "active": moved or float(r.get("volume_fp", 0) or 0) > 0,
    }


def candles(api, ms, start, end):
    result = {}
    params = {"start_ts": int(start) - 60, "end_ts": int(end), "period_interval": 1}
    recent = []
    for m in ms:
        t = m["ticker"]
        if m.get("settlement_ts") and timestamp(m["settlement_ts"]) < timestamp(
            api.cut["market_settled_ts"]
        ):
            candles = api.get(f"/historical/markets/{t}/candlesticks", **params)[
                "candlesticks"
            ]
            result[t] = {str(r["end_period_ts"]): bar(r) for r in candles}
        else:
            recent.append(t)
    if recent:
        for chunk in range(0, len(recent), 75):
            wanted = recent[chunk : chunk + 75]
            for group in api.get(
                "/markets/candlesticks", market_tickers=",".join(wanted), **params
            )["markets"]:
                t = group["market_ticker"]
                assert t in wanted
                result[t] = {
                    str(r["end_period_ts"]): bar(r) for r in group["candlesticks"]
                }
    return result


def trades(api, t, lo, hi):
    cut = timestamp(api.cut["trades_created_ts"])
    rows = {}
    for path, a, b in [
        ("/historical/trades", lo, min(cut, hi)),
        ("/markets/trades", max(lo, cut), hi),
    ]:
        if a >= b:
            continue
        for r in api.pages(
            path,
            "trades",
            ticker=t,
            min_ts=math.floor(a) - 1,
            max_ts=math.ceil(b) + 1,
            limit=1000,
        ):
            at = timestamp(r["created_time"])
            if not lo < at <= hi:
                continue
            assert r["ticker"] == t
            row = {
                "id": r["trade_id"],
                "ts": at,
                "side": r.get("taker_outcome_side") or r.get("taker_side"),
                "size": r["count_fp"],
                "yes": round(float(r["yes_price_dollars"]) * 100, 6),
                "no": round(float(r["no_price_dollars"]) * 100, 6),
                "block": r.get("is_block_trade"),
            }
            if row["id"] in rows and rows[row["id"]] != row:
                raise ValueError("conflicting trade ID")
            rows[row["id"]] = row
    return sorted(rows.values(), key=lambda r: (r["ts"], r["id"]))


def fees(api, tickers):
    result = {}
    for s in sorted(set(tickers)):
        series = api.get("/series/" + s)["series"]
        changes = api.get(
            "/series/fee_changes", series_ticker=s, show_historical="true"
        )["series_fee_change_arr"]
        result[s] = {
            "fee_type": series["fee_type"],
            "fee_multiplier": series["fee_multiplier"],
            "changes": changes,
        }
    result["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"].partition("-")[0] in result
    ]
    return result


def select(row, bars, costs):
    at = row["close"] - 300
    quotes = [
        quote(bars.get(row[k]["ticker"], {}).get(str(at)), at)
        for k in ("quarter", "lower", "higher")
    ]
    if not all(quotes):
        return None, "missing_decision_quote"
    opts = []
    for role, side, bid, ask in [
        ("lower", "yes", quotes[0][0], quotes[1][1]),
        ("higher", "no", 100 - quotes[0][1], 100 - quotes[2][0]),
    ]:
        af = fee(costs, row[role]["event_ticker"], at, ask, False)
        bf = fee(costs, row["quarter"]["event_ticker"], at, bid, False)
        if af is None or bf is None:
            return None, "missing_fee"
        opts.append(
            {
                "ticker": row[role]["ticker"],
                "role": role,
                "side": side,
                "cap": ask,
                "advantage": round(bid - bf - ask - af, 6),
            }
        )
    return min(
        opts, key=lambda x: (-x["advantage"], x["ticker"], x["side"])
    ), "selected"


def acquire(api):
    univ = load(OUT / "markets.json.gz")
    costs = fees(api, ["KXBTC15M", "KXBTCD"])
    data = {}
    for key, row in sorted(univ.items()):
        if not row["eligible"]:
            continue
        t = int(key)
        at = t - 300
        arrival = at + 60
        ms = [row[k] for k in ("quarter", "lower", "higher")]
        bars = candles(api, ms, at, arrival)
        selected, status = select(row, bars, costs)
        staged = {"bars": bars, "selection": selected, "status": status}
        if selected:
            q = quote(bars.get(selected["ticker"], {}).get(str(arrival)), arrival)
            if (
                q
                and (q[1] if selected["side"] == "yes" else 100 - q[0])
                <= selected["cap"]
            ):
                staged["trades"] = trades(
                    api, selected["ticker"], arrival, arrival + 15
                )
        data[key] = staged
        if len(data) % 100 == 0:
            print("C1 execution windows", len(data), flush=True)
    dump(OUT / "execution.json.gz", data)
    dump(OUT / "fees.json", costs)
    dump(OUT / "execution_requests.json.gz", api.refs)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["inventory", "acquire", "both"])
    p.add_argument(
        "--out-dir",
        type=Path,
        default=OUT,
        help="Choose a separate directory for another dated extract",
    )
    a = p.parse_args()
    OUT = a.out_dir
    if (OUT / "input_sha256.json").exists():
        p.exit(
            message=f"Immutable inputs already exist in {OUT}. Use the offline replay or --out-dir for a fresh extract.\n"
        )
    api = Public()
    if a.stage in ("inventory", "both"):
        inventory(api)
    if a.stage in ("acquire", "both"):
        acquire(api)
