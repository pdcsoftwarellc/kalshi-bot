"""Compare frozen crypto decisions to contemporaneous displayed depth on three later clocks."""

import argparse
import csv
import time
from datetime import UTC, datetime

from research.edge_discovery.rules import fee
from research.edge_search_120 import c1_backfill, c2_backfill
from research.edge_search_120.c_public import ROOT, Public, dump, load, timestamp
from research.edge_search_120.depth_calibration import read_top
from research.edge_search_120.depth_calibration_replay import clipped_tape
from research.edge_search_120.live_depth import OUT, STARTS

DEADLINE = timestamp("2026-12-08T02:47:29Z")


def metadata(kind, cap):
    roles = (
        {"btc": "KXBTC15M", "eth": "KXETH15M"}
        if kind == "C2"
        else {"quarter": "KXBTC15M", "lower": "lower", "higher": "upper"}
    )
    return {
        "close": cap["expiry"],
        **{
            role: {"ticker": cap["labels"][name], "event_ticker": cap["labels"][name].rsplit("-", 1)[0]}
            for role, name in roles.items()
        },
    }


def acquire():
    api = Public(ROOT / "data/raw/edge-search-120-live-meta")
    fees = c1_backfill.fees(api, ["KXBTC15M", "KXETH15M", "KXBTCD"])
    pin = {}
    for kind, end in STARTS:
        ct = int(timestamp(end))
        key = kind + "-" + datetime.fromtimestamp(ct, UTC).strftime("%H%M")
        path = OUT / (key + "-capture.json.gz")
        if not path.exists() or time.time() <= ct:
            continue
        cap = load(path)
        if not cap.get("tape"):
            continue
        at = ct - (360 if kind == "C2" else 300)
        arr = at + 60
        markets = []
        for t in sorted(cap["labels"].values()):
            m = api.get("/markets/" + t, refresh=True)["market"]
            markets.append({k: m.get(k) for k in ("ticker", "settlement_ts", "settlement_value_dollars")})
        bars = c1_backfill.candles(api, markets, at - 60 if kind == "C2" else at, arr)
        pin[key] = {"bars": bars, "markets": markets}
    dump(
        OUT / "annotations.json.gz",
        {"data": pin, "fees": fees, "requests": api.refs, "asof": min(time.time(), DEADLINE)},
    )


def score():
    annotation = load(OUT / "annotations.json.gz")
    rows = []
    for key, chunk in sorted(annotation["data"].items()):
        cap = load(OUT / (key + "-capture.json.gz"))
        kind = cap["kind"]
        meta = metadata(kind, cap)
        r = {"observation": key, "close": cap["expiry"]}
        rows.append(r)
        if kind == "C1":
            archive, why = c1_backfill.select(meta, chunk["bars"], annotation["fees"])
        else:
            archive, why = c2_backfill.select(meta, chunk["bars"])
        r["archive_decision_status"] = why
        bbo = {}
        lags = []
        for name, ob in cap["observations"].items():
            if name == "arrival":
                continue
            at = ob["planned"]
            for tick, book in ob["books"].items():
                if not book.get("body"):
                    continue
                lags.append(book["received"] - at)
                top = read_top(book)
                official = chunk["bars"].get(tick, {}).get(str(at), {})
                bbo.setdefault(tick, {})[str(at)] = {
                    "end": at,
                    "bid": top["yes_bid"],
                    "ask": top["yes_ask"],
                    "active": bool(official.get("active")),
                }
        if kind == "C1":
            direct, why2 = c1_backfill.select(meta, bbo, annotation["fees"])
        else:
            direct, why2 = c2_backfill.select(meta, bbo)
        r["direct_decision_status"] = why2
        r["max_lag_seconds"] = max(lags, default=None)

        def triggered(direction, selection):
            if not selection:
                return None
            return selection["advantage"] >= 3 if direction == "C1" else selection["trigger"]

        r["direct_trigger"] = triggered(kind, direct)
        r["archive_trigger"] = triggered(kind, archive)
        if not archive:
            continue
        t, side = archive["ticker"], archive["side"]
        r.update(ticker=t, side=side, cap=archive["cap"])
        if kind == "C2":
            r.update(btc_change=archive["btc_change"], eth_change=archive["eth_change"])
        else:
            r.update(advantage=archive["advantage"])
        ob = cap["observations"]["arrival"]
        book = ob["books"].get(t)
        if not book or not book.get("body"):
            continue
        lag = book["received"] - ob["planned"]
        q = read_top(book)
        ask = q[side + "_ask"]
        size = q[side + "_ask_size"]
        r.update(arrival_lag=lag, arrival_ask=ask, size=size)
        if ask is None or size is None or max(lags + [lag]) > 2:
            continue
        displayed = bool(ask <= archive["cap"] and size >= 1)
        window = clipped_tape(cap["tape"].get(t, []), ob["planned"])
        supported = ask <= archive["cap"] and any(
            s == side and blk is False and n >= 1 and (y if side == "yes" else no) <= ask + 1e-8
            for s, y, no, n, blk in window
        )
        r.update(displayed=displayed, corroborated=supported)
        r["control_direct_cost"] = (
            ask + fee(annotation["fees"], meta[archive["role"]]["event_ticker"], ob["planned"], ask, False)
            if displayed
            else 0.0
        )
        m = next(m for m in chunk["markets"] if m["ticker"] == t)
        if (
            m.get("settlement_value_dollars") is None
            or not m["settlement_ts"]
            or timestamp(m["settlement_ts"]) > annotation["asof"]
        ):
            continue
        p = float(m["settlement_value_dollars"]) * 100
        r["control_display_net"] = (
            (p if side == "yes" else 100 - p) - r["control_direct_cost"] if displayed else 0.0
        )
        r["candidate_display_net"] = r["control_display_net"] if r["archive_trigger"] else 0.0
    if rows:
        with (OUT / "observations.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=sorted({k for r in rows for k in r}))
            w.writeheader()
            w.writerows(rows)
    print(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--acquire", action="store_true")
    a = p.parse_args()
    if a.acquire:
        acquire()
    score()
