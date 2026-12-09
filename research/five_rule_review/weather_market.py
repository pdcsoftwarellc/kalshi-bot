"""Collect public decision-minute quotes and two-to-sixty-second tapes for October."""

import json
import time
from decimal import Decimal
from subprocess import CalledProcessError

from research.api_cost import timestamp
from research.game_edges import execution
from research.nba_thresholds import cash
from research.public_signal_replay import cents

from .common import RAW, ROOT, get, write

HOST = "https://api.elections.kalshi.com/trade-api/v2"


def market(r, cutoff):
    ticker = r["ticker"]
    at = r["at"] + 4 * 3600
    # The next-morning settlement can straddle a tier boundary.
    hist = "/historical/markets/" + ticker
    recent = "/markets/" + ticker
    for path in [hist, recent] if at < cutoff else [recent, hist]:
        try:
            m = get(HOST + path)["market"]
            break
        except CalledProcessError:
            if path == ([hist, recent] if at < cutoff else [recent, hist])[-1]:
                raise
    if not timestamp(m["open_time"]) < at < timestamp(m["close_time"]):
        return {"ticker": ticker, "skip": "closed at noon"}
    assert m["ticker"] == ticker
    prefix = hist if path == hist else "/series/KXHIGHNY" + recent
    bars = get(
        HOST + prefix + "/candlesticks", start_ts=at - 60, end_ts=at, period_interval=1
    )["candlesticks"]
    exact = [c for c in bars if c["end_period_ts"] == at]
    result = {
        "ticker": ticker,
        "day": r["day"],
        "low": r["low"],
        "high": r["high"],
        "no_payout": 100 - 100 * float(m["settlement_value_dollars"]),
    }
    if len(exact) != 1:
        return dict(**result, skip="no exact noon candle")
    bid, ask = [cents(exact[0], f) for f in ("yes_bid", "yes_ask")]
    result.update(bid=bid, ask=ask)
    if bid is None or ask is None or not 0 < bid < ask < 100 or ask - bid > 5.000001:
        return dict(**result, skip="quote gate")
    tpath = (
        "/historical/trades"
        if at < timestamp(CUT["trades_created_ts"])
        else "/markets/trades"
    )
    tapes = []
    cursor = ""
    while True:
        j = get(
            HOST + tpath,
            ticker=ticker,
            min_ts=at,
            max_ts=at + 60,
            limit=1000,
            **({"cursor": cursor} if cursor else {}),
        )
        tapes += j["trades"]
        cursor = j.get("cursor")
        if not cursor:
            break
    tape = sorted(
        (
            t
            for t in {t["trade_id"]: t for t in tapes}.values()
            if at + 2 <= timestamp(t["created_time"]) < at + 60
            and not t.get("is_block_trade")
            and Decimal(t["count_fp"]) >= 1
        ),
        key=lambda t: t["created_time"],
    )
    cap = round(100 - bid, 4)
    cost = cash(cap, True, grid=1)
    proof = execution("no", cap, tape, ticker)["through"]
    return dict(
        **result,
        cap=cap,
        cost=cost,
        prints=len(tape),
        fill=proof,
        net=result["no_payout"] - cost if proof else 0,
    )


CUT = json.loads((RAW / "kalshi-cutoff.json").read_text())
if __name__ == "__main__":
    parents = json.loads(
        (ROOT / "research/results/2026-12-02-forecast-band.json").read_text()
    )["rows"]
    data = []
    for r in parents:
        if r["day"] < "2026-10-01" or "ticker" not in r:
            continue
        row = market(r, timestamp(CUT["market_settled_ts"]))
        data.append(row)
        time.sleep(0.15)
    write("weather-market.json", data)
    print("priced", sum("cost" in r for r in data), "of", len(data))
