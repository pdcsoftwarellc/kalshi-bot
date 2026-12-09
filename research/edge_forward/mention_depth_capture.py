"""Watch the existing recorder queue and preserve anonymous direct books before placement."""

import argparse
import fcntl
import gzip
import hashlib
import os
import sqlite3
import time
from collections import defaultdict
from decimal import Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

from research.edge_forward.mentions_forward_public import read, stamp, ts, write

MAIN = Path("/Users/hyperionpett/code/kalshi-bot")
RAW = MAIN / "data/raw/edge-forward-mention-depth"
OUT = MAIN / "research/results/edge-forward/mention-depth"
SOURCE = MAIN / "data/paper/mentions.json"
BASE = "https://external-api.kalshi.com/trade-api/v2"
INTERVAL = 3.0
BATCH = 60


def database(raw):
    raw.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(raw / "books.sqlite", timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("pragma journal_mode=WAL")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS session(start REAL PRIMARY KEY,last REAL,pid INTEGER);
    CREATE TABLE IF NOT EXISTS poll_gap(start REAL,end REAL);
    CREATE TABLE IF NOT EXISTS queue(ticker TEXT PRIMARY KEY, event TEXT NOT NULL, first_seen REAL NOT NULL, first_due REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS request(id INTEGER PRIMARY KEY,sent REAL NOT NULL,received REAL NOT NULL,status INTEGER,server_date TEXT,age TEXT,digest TEXT,error TEXT);
    CREATE TABLE IF NOT EXISTS observation(ticker TEXT NOT NULL,request INTEGER NOT NULL,received REAL NOT NULL,quality TEXT NOT NULL,y_bid TEXT,n_bid TEXT,y_size TEXT,n_size TEXT,PRIMARY KEY(ticker,request));
    CREATE INDEX IF NOT EXISTS observation_lookup ON observation(ticker,received DESC);
    """)
    return con


def summarize(book):
    result = []
    for side in ("yes", "no"):
        entries = book["orderbook_fp"][side + "_dollars"]
        by = defaultdict(Decimal)
        for price, size in entries:
            p, n = Decimal(str(price)) * 100, Decimal(str(size))
            if not p.is_finite() or not n.is_finite() or not 0 <= p <= 100 or n < 0:
                raise ValueError("invalid book level")
            if n:
                by[p] += n
        if not by:
            return None
        best = max(by)
        result.append((best, by[best]))
    (y, ys), (n, ns) = result
    if not 0 < y < 100 - n < 100:
        return None
    return tuple(map(str, (y, n, ys, ns)))


def capture(client, con, raw, tickers):
    sent = time.time()
    body = b""
    code = 0
    headers = {}
    err = None
    books = {}
    try:
        resp = client.get(
            "/markets/orderbooks",
            params=[("tickers", t) for t in tickers],
            headers={"Cache-Control": "no-cache, max-age=0"},
        )
        received = time.time()
        body = resp.content
        code = resp.status_code
        headers = resp.headers
        if code != 200:
            err = f"HTTP {code}"
        elif received - sent > 4:
            err = "request exceeded four seconds"
        elif (
            not headers.get("Date")
            or parsedate_to_datetime(headers["Date"]).timestamp() + 1 < int(sent)
            or float(headers.get("Age", 0) or 0) > 0
        ):
            err = "stale or unknown origin timestamp"
        else:
            items = resp.json()["orderbooks"]
            for b in items:
                if b["ticker"] not in tickers or b["ticker"] in books:
                    raise ValueError("foreign or duplicate response ticker")
                books[b["ticker"]] = summarize(b)
    except (
        httpx.HTTPError,
        KeyError,
        TypeError,
        ValueError,
        ArithmeticError,
        OSError,
    ) as exc:
        received = locals().get("received", time.time())
        err = f"{type(exc).__name__}: {exc}"
    digest = hashlib.sha256(body).hexdigest() if body else None
    if digest:
        file = raw / "books" / (digest + ".json.gz")
        if not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            temp = file.with_suffix(f".{os.getpid()}.tmp")
            temp.write_bytes(gzip.compress(body, mtime=0))
            temp.replace(file)
    with con:
        key = con.execute(
            "insert into request(sent,received,status,server_date,age,digest,error) values(?,?,?,?,?,?,?)",
            (
                sent,
                received,
                code,
                headers.get("Date"),
                headers.get("Age"),
                digest,
                err,
            ),
        ).lastrowid
        for ticker in tickers:
            q = books.get(ticker)
            quality = err or (
                "omitted response ticker"
                if ticker not in books
                else "usable"
                if q
                else "one-sided or crossed book"
            )
            con.execute(
                "insert into observation values(?,?,?,?,?,?,?,?)",
                (ticker, key, received, quality, *(q or (None,) * 4)),
            )
    return {
        "receipt": key,
        "sent": sent,
        "received": received,
        "status": code,
        "error": err,
        "usable_books": sum(v is not None for v in books.values()),
        "attempted": len(tickers),
    }


def pick(con, ticker, placed, mirror_placed, yes, no):
    at = min(placed, mirror_placed) if mirror_placed is not None else placed
    q = con.execute(
        "select o.*,r.sent,r.digest,r.server_date,r.age from observation o join request r on r.id=o.request where o.ticker=? and o.received<? order by o.received desc,o.request desc limit 1",
        (ticker, at),
    ).fetchone()
    queued = con.execute(
        "select first_seen,first_due from queue where ticker=?", (ticker,)
    ).fetchone()
    result = {
        "first_queue_seen": queued[0] if queued else None,
        "first_observed_due": queued[1] if queued else None,
        "receipt": None,
        "quality": "no queue observation before placement"
        if not queued or queued[0] >= at
        else "queue observed; no completed pre-placement GET",
    }
    result["watcher_online"] = bool(
        con.execute(
            "select 1 from session where start<=? and last>=? limit 1", (at, at)
        ).fetchone()
    )
    result["watch_poll_gap"] = bool(
        con.execute(
            "select 1 from poll_gap where start<? and end>? limit 1", (at, at - 4)
        ).fetchone()
    )
    result["request_in_flight_at_placement"] = bool(
        con.execute(
            "select 1 from observation o join request r on r.id=o.request where o.ticker=? and r.sent<? and r.received>=? limit 1",
            (ticker, at, at),
        ).fetchone()
    )
    if q is None:
        return result
    result.update(dict(q))
    result.update(receipt=q["request"], lag_seconds=at - q["received"])
    if at - q["received"] > 10:
        result["quality"] = "pre-placement receipt older than ten seconds"
    elif q["quality"] == "usable":
        if yes is None or mirror_placed is None:
            result["quality"] = "recorded YES mirror missing"
        elif (
            round(float(q["y_bid"]) / 100 * 100) != yes - 1
            or round(float(q["n_bid"]) / 100 * 100) != no - 1
        ):
            result["quality"] = "price levels disagree with recorded bids"
        else:
            y, n = Decimal(q["y_bid"]), Decimal(q["n_bid"])
            result.update(
                raw_spread=float(100 - y - n),
                postable=(
                    Decimal(str(yes)) < 100 - n
                    and Decimal(str(no)) < 100 - y
                    and no + yes < 100
                ),
                depth_pass=(
                    100 - y - n >= 4
                    and Decimal(q["y_size"]) >= 10
                    and Decimal(q["n_size"]) >= 10
                ),
            )
    return result


def loop(args):
    con = database(args.raw)
    lock = (args.raw / "capture.lock").open("a+")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    freeze = read(args.out / "freeze.json")
    exclude = set(freeze["excluded_events"])
    sent = {}
    queue = {}
    last_stamp = None
    last_seen = None
    last_status = 0
    last_get = None
    error = None
    blocked = 0
    now = time.time()
    start = now
    last_poll = now
    with con:
        con.execute("insert into session values (?,?,?)", (start, start, os.getpid()))
    boundary = ts(freeze["boundary"])
    write(
        args.raw / "capture-start.json",
        {
            "started": stamp(now),
            "pid": os.getpid(),
            "poll_seconds": 0.5,
            "book_refresh_seconds": 3,
            "batch_size": BATCH,
        },
    )
    with httpx.Client(base_url=BASE, timeout=4, trust_env=False) as client:
        while True:
            now = time.time()
            if now - last_poll > 1.5:
                with con:
                    con.execute("insert into poll_gap values (?,?)", (last_poll, now))
            last_poll = now
            if (args.out / "milestone-30.json").exists():
                write(
                    args.raw / "capture-status.json",
                    {
                        "observed_at": stamp(now),
                        "health": "milestone reached",
                        "active_queue": 0,
                    },
                )
                return
            try:
                st = args.source.stat()
                if st.st_mtime_ns != last_stamp:
                    state = read(args.source)
                    allowed = set(state.get("non_sports_series", []))
                    last_seen = now
                    exclude.update(
                        r["event"] for r in state["orders"] if r["placed"] <= boundary
                    )
                    counted = defaultdict(set)
                    first = {}
                    for order in state["orders"]:
                        event = order["event"]
                        if (
                            order["rule"] != "mention_no"
                            or event in exclude
                            or order["family"] == "sports broadcasts"
                            or order["ticker"].partition("-")[0] not in allowed
                        ):
                            continue
                        mid = order.get(
                            "yes_mid", 101 - order["price"] - order["spread"] / 2
                        )
                        if 20 <= mid <= 80:
                            first[event] = min(
                                first.get(event, (float("inf"), 0)),
                                (order["placed"], order["id"]),
                            )
                            counted[event].add(order["ticker"])
                    universe = sorted(first, key=lambda e: (*first[e], e))
                    allowed_events = set(universe[:30]) if len(universe) >= 30 else None
                    queue = {
                        t: q
                        for t, q in state["queue"].items()
                        if q["event"] not in exclude
                        and t.partition("-")[0] in allowed
                        and len(counted[q["event"]]) < 5
                        and (allowed_events is None or q["event"] in allowed_events)
                    }
                    with con:
                        con.executemany(
                            "insert or ignore into queue values(?,?,?,?)",
                            [
                                (t, q["event"], now, q.get("look_at", 0))
                                for t, q in queue.items()
                            ],
                        )
                    last_stamp = st.st_mtime_ns
                due = sorted(
                    (
                        t
                        for t, q in queue.items()
                        if q.get("look_at", 0) <= now + 4
                        and now - sent.get(t, 0) >= INTERVAL
                    ),
                    key=lambda t: (sent.get(t, 0), queue[t].get("look_at", 0), t),
                )
                if due and now >= blocked:
                    batch = due[:BATCH]
                    last_get = capture(client, con, args.raw, batch)
                    sent.update({t: now for t in batch})
                    blocked = time.time() + (15 if last_get["status"] == 429 else 0.4)
                error = None
            except (OSError, KeyError, TypeError, ValueError, sqlite3.Error) as exc:
                error = f"{type(exc).__name__}: {exc}"
            if now - last_status >= 15:
                with con:
                    con.execute("update session set last=? where start=?", (now, start))
                write(
                    args.raw / "capture-status.json",
                    {
                        "health": "degraded" if error else "ok",
                        "observed_at": stamp(now),
                        "pid": os.getpid(),
                        "active_queue": len(queue),
                        "last_source_read": stamp(last_seen) if last_seen else None,
                        "source_mtime": st.st_mtime if last_stamp else None,
                        "last_get": last_get,
                        "error": error,
                    },
                )
                last_status = now
            time.sleep(0.5)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, default=RAW)
    p.add_argument("--source", type=Path, default=SOURCE)
    p.add_argument("--out", type=Path, default=OUT)
    loop(p.parse_args())


if __name__ == "__main__":
    main()
