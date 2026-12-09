"""Compare C2's official quote/print proxy with timestamped displayed ETH size."""

import argparse
import hashlib
from collections import Counter
from datetime import UTC, datetime

import httpx
import numpy as np
import pyarrow.parquet as pq

from research.edge_discovery.rules import quote
from research.edge_search_120.c1_backfill import candles, compact, iso, markets, trades
from research.edge_search_120.c2_backfill import select
from research.edge_search_120.c_public import ROOT, Public, dump, load, timestamp

OUT = ROOT / "research/results/edge-search-120/c_calibration"
CACHE = ROOT / "data/raw/edge-search-120-c/depth_calibration"
REPO = "KalshiEye/kalshi-order-book-sample"
REV = "1547cd11c706cf932af1620d53b584a8d9cb19eb"
FILE = (
    "kalshieye-data/bbo/date=2026-10-25/series=KXETH15M/bbo-KXETH15M-2026-10-25.parquet"
)
DATE = int(timestamp("2026-10-25T00:00:00+00:00"))


def observations(asset="eth"):
    CACHE.mkdir(exist_ok=True, parents=True)
    if asset not in ("btc", "eth"):
        raise ValueError("The pinned book sample covers BTC and ETH")
    file = CACHE / f"{asset}_oct25_bbo.parquet"
    source_path = FILE.replace("KXETH15M", f"KX{asset.upper()}15M")
    url = f"https://huggingface.co/datasets/{REPO}/resolve/{REV}/{source_path}"
    if not file.exists():
        with httpx.stream("GET", url, follow_redirects=True, timeout=90) as resp:
            resp.raise_for_status()
            with file.with_suffix(".part").open("wb") as f:
                for chunk in resp.iter_bytes():
                    f.write(chunk)
        file.with_suffix(".part").replace(file)
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    info = httpx.get(
        f"https://huggingface.co/api/datasets/{REPO}/revision/{REV}",
        params={"blobs": "true"},
        timeout=20,
    ).json()
    metadata = next(x for x in info["siblings"] if x["rfilename"] == source_path)
    assert metadata["lfs"]["sha256"] == digest
    df = (
        pq.ParquetFile(file)
        .read(
            columns=[
                "ticker",
                "ts_recv",
                "ts_venue",
                "yes_bid",
                "yes_bid_size",
                "yes_ask",
                "yes_ask_size",
            ]
        )
        .to_pandas()
    )
    return {t: g.sort_values("ts_recv") for t, g in df.groupby("ticker", sort=False)}, {
        "source": url,
        "sha256": digest,
        "revision": REV,
        "license": "CC BY-NC 4.0",
        "publisher": "Kalshi Eye",
        "public_bytes": file.stat().st_size,
    }


def acquire():
    OUT.mkdir(exist_ok=True, parents=True)
    api = Public()
    books, provenance = observations()
    listed = {
        s: {
            int(timestamp(m["close_time"])): compact(m)
            for m in markets(api, s, DATE, DATE + 86399)
        }
        for s in ["KXBTC15M", "KXETH15M"]
    }
    rows = []
    for hour in range(24):
        close = DATE + hour * 3600 + 1800
        at = close - 360
        arr = at + 60
        btc = listed["KXBTC15M"].get(close)
        eth = listed["KXETH15M"].get(close)
        row = {"close": close, "decision": at, "arrival": arr, "btc": btc, "eth": eth}
        if not (btc and eth):
            rows.append(row)
            continue
        q = candles(api, [btc, eth], at - 60, arr)
        prints = trades(api, eth["ticker"], arr, arr + 15)
        tape = books.get(eth["ticker"])
        direct = None
        if tape is not None:
            done = tape[tape.ts_recv <= datetime.fromtimestamp(arr, UTC)]
            if not done.empty:
                d = done.iloc[-1]
                direct = {
                    k: None if not np.isfinite(d[k]) else float(d[k])
                    for k in ("yes_bid", "yes_bid_size", "yes_ask", "yes_ask_size")
                }
                direct.update(
                    ts_recv=d.ts_recv.isoformat(), ts_venue=d.ts_venue.isoformat()
                )
        rows.append({**row, "candles": q, "prints": prints, "direct": direct})
    dump(OUT / "source_windows.json.gz", rows)
    dump(OUT / "requests.json.gz", api.refs)
    dump(OUT / "source.json", provenance)


def score():
    cases = []
    for row in load(OUT / "source_windows.json.gz"):
        c = row["close"]
        at = row["decision"]
        arr = row["arrival"]
        if not (row.get("btc") and row.get("eth")):
            continue
        eth = row["eth"]
        t = eth["ticker"]
        q = row["candles"]
        sel, _ = select(row, q)
        decision = quote(q.get(t, {}).get(str(at)), at)
        arrival = quote(q.get(t, {}).get(str(arr)), arr)
        for side in ["yes", "no"]:
            r = {
                "close": iso(c),
                "ticker": t,
                "side": side,
                "selected_control": bool(sel and sel["side"] == side),
                "selected_trigger": bool(
                    sel and sel["side"] == side and sel["trigger"]
                ),
            }
            if not decision:
                cases.append({**r, "status": "no_decision_quote"})
                continue
            cap = decision[1] if side == "yes" else 100 - decision[0]
            r["cap"] = cap
            direct = row.get("direct")
            if not direct:
                cases.append({**r, "status": "no_recorded_book"})
                continue
            age = arr - timestamp(direct["ts_recv"])
            r["receipt_age_s"] = age
            assert age >= 0
            if age > 2:
                cases.append({**r, "status": "recorded_book_older_than_2s"})
                continue
            bid, ask = direct["yes_bid"], direct["yes_ask"]
            if None in (bid, ask) or not 0 < bid < ask < 1:
                cases.append({**r, "status": "no_interior_recorded_book"})
                continue
            px = round(100 * (ask if side == "yes" else 1 - bid), 5)
            size = direct["yes_ask_size"] if side == "yes" else direct["yes_bid_size"]
            if size is None:
                cases.append({**r, "status": "missing_size"})
                continue
            r.update(
                direct_ask=px, direct_size=size, direct_in_cap=px <= cap and size >= 1
            )
            if not arrival:
                cases.append({**r, "status": "no_archive_arrival_quote"})
                continue
            ax = arrival[1] if side == "yes" else 100 - arrival[0]
            has_print = any(
                x["block"] is False
                and x["side"] == side
                and float(x["size"]) >= 1
                and x[side] <= ax
                for x in row["prints"]
            )
            r.update(
                status="assessed",
                archive_ask=ax,
                archive_in_cap=ax <= cap,
                eligible_print=has_print,
                archive_proxy=ax <= cap and has_print,
                direct_within_archive_price=px <= min(ax, cap) and size >= 1,
            )
            cases.append(r)
    stats = {}
    for label, group in [
        ("all_directions", cases),
        ("frozen_control", [r for r in cases if r["selected_control"]]),
        ("frozen_trigger", [r for r in cases if r["selected_trigger"]]),
    ]:
        ok = [r for r in group if r["status"] == "assessed"]
        board = Counter()
        for r in ok:
            board[
                f"direct_{int(r['direct_in_cap'])}_tape_{int(r['archive_proxy'])}"
            ] += 1
        stats[label] = {
            "opportunities": len(group),
            "statuses": Counter(r["status"] for r in group),
            "cross_table": board,
            "tape_suggests_available_but_actual_ask_above_price_or_depth_too_small": sum(
                r["archive_proxy"] and not r["direct_within_archive_price"] for r in ok
            ),
        }
    dump(OUT / "crosscheck.json", stats)
    dump(OUT / "event_sides.json.gz", cases)
    print(stats)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["acquire", "score", "both"])
    a = p.parse_args()
    if a.action in ("acquire", "both"):
        acquire()
    if a.action in ("score", "both"):
        score()
