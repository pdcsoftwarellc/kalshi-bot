"""Inventory the snapshot and acquire only tapes and arrival candles used by the college replay."""

import argparse
import gzip
import json
import math
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from research.current_rule_audit import metrics
from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import (
    ASOF,
    ROOT,
    SNAP,
    dt,
    dump,
    event_date,
    read,
    sha,
)
from research.edge_discovery.rules import crossed

OUT = ROOT / "research/results/next-edges-college"
PUBLIC_CACHE = ROOT / "data/raw/next-edges-college"
STDOUT = Path("/Users/hyperionpett/code/kalshi-bot/logs/trader.log")
SERIES = "KXNCAAMBGAME"


def snapshot_orders(folder):
    skips = {
        j["id"]: j["why"]
        for line in (folder / "journal.jsonl").open()
        if (j := json.loads(line))["kind"] == "live_skip"
    }
    rows = []
    for o in read(folder / "state.json")["orders"]:
        if o["rule"] != "cbb_underdog" or o["placed"] > ASOF:
            continue
        live = o.get("live") or {}
        if "order_id" in live:
            disposition = "accepted settled" if "pnl" in live else "accepted pending"
        elif "error" in live:
            disposition = (
                "balance rejected" if "insufficient_balance" in live["error"] else "submission error"
            )
        else:
            disposition = skips.get(o["id"], "no recorded submission")
        filled = live.get("filled", 0)
        rows.append(
            {
                "event": o["event"],
                "date": event_date(o["event"]),
                "ticker": o["ticker"],
                "side": o["side"],
                "id": o["id"],
                "loop": o["placed"],
                "ask": o["price"],
                "bid": o["price"] - 1,
                "signal_ask_size": o["size"],
                "disposition": disposition,
                "actual_quantity": filled,
                "actual_price": 100 * live["cost"] / filled if filled and "cost" in live else None,
                "actual_fee": 100 * live["fees"] / filled if filled and "fees" in live else None,
                "settlement_ts": o.get("settled_at"),
                "payout": 100 * o["payout"] if o.get("settled_at", ASOF + 1) <= ASOF else None,
            }
        )
    assert len({o["event"] for o in rows}) == len(rows)
    return rows


def benchmark():
    directory = SNAP / "processed/2026-12-06-promotion-review-112835"
    rows = snapshot_orders(directory)
    scored = [
        (r["event"], r["date"], r["actual_price"] + r["actual_fee"], r["payout"])
        if r["disposition"] == "accepted settled" and r["actual_quantity"]
        else (r["event"], r["date"], 0, 0)
        for r in rows
        if r["disposition"] not in ("accepted pending", "no recorded submission")
    ]
    b = metrics(scored)
    assert (b["signals"], b["fills"], round(b["lift"], 2)) == (319, 266, 1.35)
    return b


def log_times(rows, lines):
    by_id = {o["id"]: o for o in rows}
    persisted = []
    for line in lines:
        m = re.fullmatch(
            r"(\d\d):(\d\d):(\d\d) order id=(\d+) rule=cbb_underdog tier=\w+ event=([\w-]+) side=(yes|no) price=(\d+) status=open\s*",
            line,
        )
        if not m:
            continue
        h, minute, sec, id_, event, side, price = m.groups()
        r = by_id.get(int(id_))
        if not r or (event, side, int(price)) != (r["event"], r["side"], r["ask"]):
            continue
        clock = (
            datetime.fromtimestamp(r["loop"], UTC)
            .replace(hour=int(h), minute=int(minute), second=int(sec), microsecond=0)
            .timestamp()
        )
        ts = min((clock - 86400, clock, clock + 86400), key=lambda t: abs(t - r["loop"]))
        if math.floor(r["loop"]) <= ts <= min(r["loop"] + 600, ASOF - 1):
            assert "signal" not in r or r["signal"] == ts + 1
            r["signal"] = ts + 1
            persisted.append(line.rstrip())
    return persisted


def collect_schedule(rows):
    events = {r["event"]: r for r in rows if "signal" in r}
    beats = sorted(
        j["ts"]
        for p in (SNAP / "raw/live-games-heartbeat").glob("*.jsonl")
        for line in p.open()
        if "open_events" in (j := json.loads(line)) and j["ts"] <= ASOF
    )
    for p in sorted((SNAP / "raw/live-games").glob("*.jsonl")):
        for line in p.open("rb"):
            if b'"KXNCAAMBGAME-' not in line:
                continue
            j = json.loads(line)
            r = events.get(j["event"])
            if not r or j["ts"] > r["signal"] or not j.get("start"):
                continue
            if j["ts"] > r.get("schedule_seen", 0):
                r.update(tip=dt(j["start"]), schedule_seen=j["ts"])
                for key, q in [
                    (j["ticker"], j["quote"]),
                    ((j.get("other") or {}).get("ticker"), (j.get("other") or {}).get("quote", {})),
                ]:
                    if key == r["ticker"]:
                        r["listing_ts"] = j.get("quote_ts")
                        name = "yes_ask_dollars" if r["side"] == "yes" else "yes_bid_dollars"
                        if q.get(name) is not None:
                            v = float(q[name]) * 100
                            r["listing_ask"] = round(v if r["side"] == "yes" else 100 - v, 6)
    for r in events.values():
        i = bisect_right(beats, r["signal"]) - 1
        r["heartbeat_age_s"] = r["signal"] - beats[i] if i >= 0 else None


def arrival_bar_end(row):
    return (math.floor((row["signal"] + 2) / 60) + 1) * 60


def inventory():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = snapshot_orders(SNAP / "paper")
    # Pin ONLY pre-snapshot matched stdout rows. Reuse them on subsequent offline runs.
    pins = OUT / "stdout-order-lines.txt"
    with (pins if pins.exists() else STDOUT).open() as f:
        matched = log_times(rows, f)
    if not pins.exists():
        pins.write_text("\n".join(matched) + "\n")
    collect_schedule(rows)
    eligible = [
        r
        for r in rows
        if r["disposition"] == "accepted settled"
        and "tip" in r
        and "signal" in r
        and r["tip"] > r["signal"] + 2
    ]
    targets = {r["ticker"]: arrival_bar_end(r) for r in eligible}
    owned = SNAP / "raw/cost-research-v1"
    cache_info = Counter()
    candles = {}
    tape_files = defaultdict(list)
    for p in sorted(owned.glob("*.json")):
        cache_info["files"] += 1
        b = p.read_bytes()
        if b"KXNCAAMBGAME-" not in b:
            continue
        obj = json.loads(b)
        if not isinstance(obj, dict):
            continue
        groups = obj.get("markets", [obj])
        for m in groups:
            ticker = m.get("market_ticker") or m.get("ticker")
            if ticker in targets:
                for bar in m.get("candlesticks", []):
                    if bar["end_period_ts"] == targets[ticker]:
                        # A hash alone cannot distinguish a 60-minute candle from a minute candle.
                        # Backfill uses an explicit one-minute request for the exact target interval.
                        candles.setdefault(ticker, []).append(p.stem)
        for ticker in {t["ticker"] for t in obj.get("trades", [])} & targets.keys():
            tape_files[ticker].append(p.stem)
    cache_info.update(identified_tape_tickers=len(tape_files), identified_candle_end_tickers=len(candles))
    folders = [SNAP / "paper", SNAP / "processed/2026-12-06-promotion-review-112835"]
    inputs = {
        str((d / n).relative_to(SNAP)): sha(d / n) for d in folders for n in ("state.json", "journal.jsonl")
    }
    prior = read(ROOT / "research/results/edge-discovery-2026-12-07/inventory.json")
    for k, expected in prior["inputs"].items():
        if k.startswith("raw/live-games"):
            assert sha(SNAP / k) == expected
            inputs[k] = expected
    others = [
        o
        for o in read(SNAP / "paper/state.json")["orders"]
        if o["ticker"].startswith(SERIES + "-")
        and o["kind"] == "rest"
        and o.get("live", {}).get("filled", 0) > 0
        and "pnl" in o["live"]
    ]
    resting_fee_check = Counter(
        (o["price"], round(100 * o["live"]["fees"] / o["live"]["filled"], 4), o["status"]) for o in others
    )
    dates = {}
    for d in sorted({r["date"] for r in rows} | {"2026-12-07"}):
        g = [r for r in rows if r["date"] == d]
        dates[d] = {
            "signals": len(g),
            "accepted": sum(r["disposition"] == "accepted settled" for r in g),
            "matched_clocks": sum("signal" in r for r in g),
            "asof_tip": sum("tip" in r for r in g),
        }
    dump(
        OUT / "inventory.json",
        {
            "snapshot": prior["snapshot"],
            "asof": prior["asof_utc"],
            "inputs": inputs,
            "benchmark": benchmark(),
            "resting_fee_check": [
                {"price": p, "fee_cents": f, "paper_status": status, "actual_filled_orders": n}
                for (p, f, status), n in sorted(resting_fee_check.items())
            ],
            "protocol_sha256": sha(ROOT / "research/next_edges/college-protocol.md"),
            "stdout_extract_sha256": sha(pins),
            "cache_inventory": cache_info,
            "cached_tape_files": tape_files,
            "cached_arrival_candle_ends": candles,
            "dates": dates,
            "series": SERIES,
            "rows": rows,
        },
    )
    print("pre-backfill coverage", len(rows), len(matched), len(eligible), cache_info, flush=True)


def fetch(directory):
    inv = read(OUT / "inventory.json")
    api = Public(directory / "requests")
    s = api.get("/series/" + SERIES)["series"]
    fees = {
        SERIES: {
            "fee_type": s["fee_type"],
            "fee_multiplier": s["fee_multiplier"],
            "changes": api.get("/series/fee_changes", series_ticker=SERIES, show_historical="true")[
                "series_fee_change_arr"
            ],
        },
        "overrides": [
            r
            for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
            if r["series_ticker"] == SERIES
        ],
    }

    def job(r):
        if r["disposition"] != "accepted settled" or "signal" not in r or "tip" not in r:
            return r["event"], None
        timestamp = r["signal"] + 2
        expiry = min(r["signal"] + 60, r["tip"])
        trades = api.trades(r["ticker"], timestamp, expiry) if timestamp < expiry else []
        fill = crossed(trades, r["side"], r["bid"], timestamp, expiry)
        bar = None
        if fill and timestamp % 60 and r["settlement_ts"]:
            archive = r["settlement_ts"] < dt(api.cut["market_settled_ts"])
            prefix = "/historical/markets/" if archive else "/series/" + SERIES + "/markets/"
            end = arrival_bar_end(r)
            bars = api.get(
                prefix + r["ticker"] + "/candlesticks", start_ts=end - 60, end_ts=end, period_interval=1
            )["candlesticks"]
            candidate = [b for b in bars if b["end_period_ts"] == end]
            assert len(candidate) <= 1
            bar = candidate[0] if candidate else None
        return r["event"], {"trades": trades, "bar": bar}

    with ThreadPoolExecutor(3) as pool:
        obs = dict(pool.map(job, inv["rows"]))
    api.client.close()
    bundle = {"inventory_sha256": sha(OUT / "inventory.json"), "cutoff": api.cut, "fees": fees, "data": obs}
    target = directory / "public-inputs.json.gz"
    target.write_bytes(
        gzip.compress(json.dumps(bundle, sort_keys=True, separators=(",", ":")).encode(), mtime=0)
    )
    dump(directory / "requests.json", api.requests)
    print("requests", len(api.requests), "portable bundle", target, sha(target))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inventory", "backfill"])
    parser.add_argument("--directory", type=Path, default=PUBLIC_CACHE)
    args = parser.parse_args()
    if args.action == "inventory":
        inventory()
    else:
        fetch(args.directory)
