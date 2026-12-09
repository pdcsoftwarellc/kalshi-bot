"""Resolve timestamps of crossing-minute trades for the only candles with a sufficient ask low."""

import argparse
from collections import Counter
from research.edge_search_120.a_replay import dated_fee
from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.a_catalog import Reader, ROOT
from research.edge_search_120.f_history_source import OUT


def candidates():
    t = load(OUT / "liquidity_inputs.json.gz")
    inputs = load(OUT / "primary_market_inputs.json.gz")
    rows = load(OUT / "primary_opportunities.json.gz")
    target = []
    ranges = {}
    for off in range(-5, 3):
        ct = Counter()
        qualified = []
        for r in rows:
            e = r["event"]
            base = int(r["wall_ts"] // 60) * 60
            end = base + off * 60
            m = inputs["data"][e]["market"]
            b = next((v for v in t["data"][e] if v[0] == end), None)
            if b is None:
                continue
            ct["all_returned_candles"] += 1
            open_at_end = end < stamp(m["close_time"])
            ct["minutes_open_at_end_with_candle"] += int(open_at_end)
            low = b[5]
            if low is None:
                continue
            if not 0 < low < 100:
                continue
            ct["any_ask_low_below_100"] += int(open_at_end)
            f = dated_fee(inputs["fees"], m, end, low)
            if f is None or low + f > 97:
                continue
            ct["all_candles_ask_low_within_cap"] += 1
            ct["any_ask_low_within_cap"] += int(open_at_end)
            if stamp(m["close_time"]) <= r["wall_ts"]:
                continue
            qualified.append(
                {
                    "event": e,
                    "ticker": r["ticker"],
                    "wall_ts": r["wall_ts"],
                    "start": end - 60,
                    "end": end,
                    "ask_low": low,
                    "ask_close": b[4],
                    "candle_volume": b[7],
                }
            )
        if off == 1:
            target = qualified
        ranges[str(off)] = dict(ct)
    return target, ranges


def fetch():
    selected, ranges = candidates()
    a = Reader(ROOT / "data/raw/edge-search-120-f-history/kalshi")
    cutoff = a.get("/historical/cutoff", refresh=True)
    tc = stamp(cutoff["trades_created_ts"])
    result = {}
    for r in selected:
        tape = {}
        lo, hi = r["start"], r["end"]
        for n, l, h in (
            ("/historical/trades", lo, min(hi, tc)),
            ("/markets/trades", max(lo, tc), hi),
        ):
            if l >= h:
                continue
            for z in a.pages(
                n,
                "trades",
                ticker=r["ticker"],
                min_ts=int(l) - 1,
                max_ts=int(h) + 1,
                limit=1000,
            ):
                ts = stamp(z["created_time"])
                if not lo < ts <= hi:
                    continue
                if z["ticker"] != r["ticker"]:
                    raise ValueError("unrelated market")
                info = {
                    k: z.get(k)
                    for k in (
                        "trade_id",
                        "created_time",
                        "yes_price_dollars",
                        "count_fp",
                        "is_block_trade",
                        "taker_outcome_side",
                        "taker_side",
                    )
                }
                if z["trade_id"] in tape and tape[z["trade_id"]] != info:
                    raise ValueError("duplicate trade mismatch")
                tape[z["trade_id"]] = info
        result[r["event"]] = {
            "selection": r,
            "tape": sorted(
                tape.values(), key=lambda x: (x["created_time"], x["trade_id"])
            ),
        }
    save(OUT / "intraminute_public_inputs.json.gz", {"cutoff": cutoff, "data": result})
    save(OUT / "intraminute_requests.json.gz", a.log)
    a.close()


def summarize():
    raw = load(OUT / "intraminute_public_inputs.json.gz")
    inputs = load(OUT / "primary_market_inputs.json.gz")
    rec = load(OUT / "recorder_timing.json.gz")
    g, ranges = candidates()
    out = []
    for r in g:
        e = r["event"]
        data = raw["data"][e]
        m = inputs["data"][e]["market"]
        costs = []
        if r != data["selection"]:
            raise ValueError("different timing panel")
        receipt = rec[e].get("first_recorded_team_score")
        for t in data["tape"]:
            p = float(t["yes_price_dollars"]) * 100
            ts = stamp(t["created_time"])
            f = dated_fee(inputs["fees"], m, ts, p)
            if (
                t["is_block_trade"] is not False
                or float(t["count_fp"]) < 1
                or f is None
                or p + f > 97
                or (t["taker_outcome_side"] or t["taker_side"]) != "yes"
            ):
                continue
            costs.append(
                {
                    "created_time": t["created_time"],
                    "seconds_from_play": round(ts - r["wall_ts"], 6),
                    "seconds_from_team_receipt": round(ts - receipt, 6)
                    if receipt
                    else None,
                    "qty": t["count_fp"],
                    "all_in": round(p + f, 6),
                }
            )
        out.append(
            {
                **r,
                "full_minute_trades": len(data["tape"]),
                "qualifying_yes_prints": costs,
                "postplay_qualifying_trades": sum(
                    c["seconds_from_play"] > 0 for c in costs
                ),
                "team_score_receipt": receipt,
                "post_team_receipt_qualifying_trades": sum(
                    c["seconds_from_team_receipt"] is not None
                    and c["seconds_from_team_receipt"] > 0
                    for c in costs
                ),
            }
        )
    summary = {"open_candle_range_counts": ranges, "crossing_minute_rows": out}
    save(OUT / "intraminute_summary.json", summary)
    print(
        {
            v["event"]: (
                v["ask_low"],
                v["full_minute_trades"],
                len(v["qualifying_yes_prints"]),
                v["postplay_qualifying_trades"],
                v["post_team_receipt_qualifying_trades"],
            )
            for v in out
        }
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--fetch", action="store_true")
    a = p.parse_args()
    if a.fetch:
        fetch()
    summarize()
