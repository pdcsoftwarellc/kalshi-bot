"""Timed, unauthenticated observations of displayed ONE-contract depth. No orders."""

from __future__ import annotations

import argparse
import hashlib
import time
from datetime import datetime, timezone

import httpx

from research.edge_search_120.a_catalog import BASE, RESULT, Reader, pace
from research.edge_search_120.a_source import (
    SERIES,
    compact_bar,
    fixture_date,
    load,
    save,
    stamp,
)

DIR = RESULT / "a_calibration"
FIRST = stamp("2026-12-08T01:05:00Z")
LAST = stamp("2026-12-08T02:35:00Z")


def markets(api):
    answer = []
    for group, (series, _) in SERIES.items():
        rows = api.pages("/markets", "markets", series_ticker=series, limit=1000)
        wanted = [
            m
            for m in rows
            if m["status"] == "active"
            and m["yes_sub_title"]
            in ("Over 0.5 goals scored", "Over 0.5 1H goals scored")
        ]
        wanted.sort(
            key=lambda m: (
                fixture_date(m["event_ticker"].partition("-")[2]),
                m["ticker"],
            )
        )
        answer.extend(m["ticker"] for m in wanted[: 3 if group == "a_epl" else 1])
    return answer


def wait_until(ts):
    while ts > time.time():
        time.sleep(min(30, max(0, ts - time.time())))


def read_books(client, tickers):
    pace()
    start = time.time()
    response = client.get(
        "/markets/orderbooks", params=[("tickers", t) for t in tickers]
    )
    received = time.time()
    digest = hashlib.sha256(response.content).hexdigest()
    info = {
        "sent": start,
        "received": received,
        "http": response.status_code,
        "sha256": digest,
        "server_date": response.headers.get("date"),
        "http_age": response.headers.get("age"),
    }
    if response.status_code == 200:
        by_ticker = {m["ticker"]: m for m in response.json()["orderbooks"]}
        return {
            t: {**info, "ticker": t, "response": by_ticker.get(t, {})} for t in tickers
        }
    if response.status_code in (401, 403):
        result = {}
        for ticker in tickers:
            pace()
            sent = time.time()
            one = client.get("/markets/" + ticker + "/orderbook")
            result[ticker] = {
                "ticker": ticker,
                "sent": sent,
                "received": time.time(),
                "http": one.status_code,
                "sha256": hashlib.sha256(one.content).hexdigest(),
                "response": one.json(),
            }
        return result
    return {t: {**info, "ticker": t, "response": response.json()} for t in tickers}


def ask(book):
    if not book or book["http"] != 200:
        return None
    levels = book["response"].get("orderbook_fp", {}).get("no_dollars", [])
    left = 1.0
    cost = 0.0
    for no_bid, size in sorted(((float(p), float(q)) for p, q in levels), reverse=True):
        take = min(left, size)
        cost += take * (1 - no_bid) * 100
        left -= take
        if left <= 0.000001:
            return round(cost, 6)
    return None


def capture():
    api = Reader()
    tickers = markets(api)
    api.close()
    DIR.mkdir(parents=True, exist_ok=True)
    save(DIR / "market_universe.json", tickers)
    with httpx.Client(base_url=BASE, timeout=8) as client:
        for epoch in range(int(FIRST), int(LAST) + 1, 600):
            target = DIR / f"{epoch}.json.gz"
            if target.exists() or time.time() > epoch + 20:
                continue
            # Start sufficiently before the round minute to place each direct request on the safe side.
            wait_until(epoch - 8)
            decision = read_books(client, tickers)
            wait_until(epoch + 2)
            arrival = read_books(client, tickers)
            save(target, {"epoch": epoch, "decision": decision, "arrival": arrival})
            print(
                datetime.fromtimestamp(epoch, timezone.utc),
                [(t, ask(decision[t]), ask(arrival[t])) for t in tickers],
                flush=True,
            )


def summarize():
    api = Reader()
    cut = api.get("/historical/cutoff", refresh=True)
    rows = []
    for f in sorted(DIR.glob("[0-9]*.json.gz")):
        payload = load(f)
        if "epoch" not in payload:
            continue
        epoch = payload["epoch"]
        if time.time() < epoch + 120:
            continue
        ticks = sorted(payload["decision"])
        bars = api.get(
            "/markets/candlesticks",
            market_tickers=",".join(ticks),
            start_ts=epoch - 60,
            end_ts=epoch + 60,
            period_interval=1,
        )["markets"]
        minute = {
            g["market_ticker"]: {
                b["end_period_ts"]: compact_bar(b) for b in g["candlesticks"]
            }
            for g in bars
        }
        for t in ticks:
            # The capture is within the recent market/trade partition while these upcoming markets remain open.
            assert epoch > stamp(cut["trades_created_ts"])
            trades = {
                r["trade_id"]: r
                for r in api.pages(
                    "/markets/trades",
                    "trades",
                    ticker=t,
                    min_ts=epoch + 1,
                    max_ts=epoch + 60,
                    limit=1000,
                )
                if epoch + 2 <= stamp(r["created_time"]) < epoch + 60
            }
            d, a = payload["decision"][t], payload["arrival"][t]
            dp, ap = ask(d), ask(a)
            limit = 100 if dp is None else min(100, dp + 1)
            volume = sum(
                float(r["count_fp"])
                for r in trades.values()
                if not r["is_block_trade"]
                and (r.get("taker_outcome_side") or r.get("taker_side")) == "yes"
                and float(r["yes_price_dollars"]) * 100 <= limit + 0.00001
            )
            m = minute.get(t, {}).get(epoch + 60)
            observed = (
                m is not None
                and None not in (m[1], m[4], m[6])
                and 0 < m[1] < m[4] < 100
            )
            rows.append(
                {
                    "epoch": epoch,
                    "ticker": t,
                    "decision_lag_s": round(d["received"] - epoch, 3),
                    "arrival_lag_s": round(a["received"] - epoch, 3),
                    "decision_one_contract_ask": dp,
                    "arrival_one_contract_ask": ap,
                    "direct_supported": dp is not None
                    and ap is not None
                    and ap <= limit
                    and d["received"] <= epoch
                    and a["sent"] >= epoch + 2,
                    "arrival_candle_observed": observed,
                    "envelope_ask": m[6] if m else None,
                    "same_side_print_size": round(volume, 6),
                    "archive_joint_proxy": bool(
                        observed and m[6] <= limit and volume >= 1
                    ),
                    "n_trades": len(trades),
                }
            )
    api.close()
    save(DIR / "read_only_calibration.json", rows)
    save(DIR / "requests.json.gz", api.log)
    save(DIR / "cutoff.json", cut)
    print(
        "rows",
        len(rows),
        "displayed",
        sum(r["direct_supported"] for r in rows),
        "archive",
        sum(r["archive_joint_proxy"] for r in rows),
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["capture", "summarize"])
    if parser.parse_args().phase == "capture":
        capture()
    else:
        summarize()
