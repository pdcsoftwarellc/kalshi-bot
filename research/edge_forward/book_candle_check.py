"""Compare frozen direct-book observations with preceding and containing public candles."""

import argparse
import gzip
import hashlib
import json
import os
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

MAIN = Path.home() / "code/kalshi-bot"
RESULTS = MAIN / "research/results/edge-forward"
DEFAULT = RESULTS / "book-candle-check"
BASE = "https://external-api.kalshi.com/trade-api/v2"
D = Decimal


def encode(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def digest(body):
    return hashlib.sha256(body).hexdigest()


def archive(path, body):
    if path.exists():
        if path.read_bytes() != body:
            raise ValueError(f"Different content at pinned path {path}")
        return
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_bytes(body)
    temp.replace(path)


def get_raw(root, sha):
    path = root / (sha + ".gz")
    if not path.is_file():
        path = next(root.rglob(sha + ".json.gz"))
    raw = gzip.decompress(path.read_bytes())
    if digest(raw) != sha:
        raise ValueError(f"Invalid source content hash {sha}")
    return raw


def stored_receipts(out):
    raw = MAIN / "data/raw"
    refs = []

    def add(
        label, group, sent, received, body, tickers, source, server_date=None, age=None
    ):
        sha = digest(body)
        archive(out / "inputs" / (sha + ".gz"), gzip.compress(body, mtime=0))
        refs.append(
            {
                "label": label,
                "group": group,
                "sent": sent,
                "received": received,
                "body_sha256": sha,
                "tickers": sorted(tickers),
                "source": source,
                "server_date": server_date,
                "age": age,
            }
        )

    for folder, group, ids in (
        ("edge-forward-nba-v1", "NBA startup", [6]),
        ("edge-forward-ercot-v1", "Dec 8 ERCOT startup", [10, 11]),
    ):
        root = raw / folder
        with sqlite3.connect(
            f"file:{root / 'observations.sqlite'}?mode=ro", uri=True
        ) as con:
            for key in ids:
                path, params, sent, received, sha, status, origin, age = con.execute(
                    "select path,params,sent,received,body_hash,status,server_date,age from requests where id=?",
                    (key,),
                ).fetchone()
                if status != 200:
                    raise ValueError("Missing pinned successful direct response")
                tickers = (
                    [v for k, v in json.loads(params) if k == "tickers"]
                    if folder.endswith("nba-v1")
                    else [path.split("/")[-2]]
                )
                add(
                    f"{group} {key}",
                    group,
                    sent,
                    received,
                    get_raw(root / "responses", sha),
                    tickers,
                    folder,
                    origin,
                    age,
                )
    for fn, group in (
        ("capture-verification.json", "Mentions initial check"),
        ("capture-verification-postable.json", "Mentions second check"),
    ):
        evidence = json.loads((RESULTS / "mention-depth" / fn).read_bytes())
        root = Path(evidence["source_path"])
        with sqlite3.connect(f"file:{root / 'books.sqlite'}?mode=ro", uri=True) as con:
            key = evidence["request_id"]
            sent, received, sha, status, origin, age = con.execute(
                "select sent,received,digest,status,server_date,age from request where id=?",
                (key,),
            ).fetchone()
            names = [
                r[0]
                for r in con.execute(
                    "select ticker from observation where request=?", (key,)
                )
            ]
            if (
                sha != evidence["raw_response_sha256"]
                or status != 200
                or len(names) != evidence["tickers_requested"]
            ):
                raise ValueError("Unexpected mention verification receipt")
            add(
                group,
                group,
                sent,
                received,
                get_raw(root / "books", sha),
                names,
                fn,
                origin,
                age,
            )
    bundle = RESULTS / "ercot/dec7-inputs.json.gz"
    prior = json.loads(gzip.decompress(bundle.read_bytes()))
    for number, book in enumerate(prior["prior_books"], 1):
        if book["http"] != 200:
            raise ValueError("Missing historical ERCOT response")
        add(
            f"Dec 7 ERCOT {number}",
            "Dec 7 ERCOT",
            book["sent"],
            book["received"],
            encode(book["body"]),
            [prior["prior_selection"]["chosen"]],
            f"{bundle.name}@{digest(bundle.read_bytes())}, selected normalized book",
        )
    return refs


def fetch(out, path, params):
    url = BASE + path + ("?" + urlencode(params) if params else "")
    dest = out / "requests" / (digest(url.encode()) + ".json")
    if dest.exists():
        ref = json.loads(dest.read_bytes())
    else:
        for attempt in range(4):
            sent = time.time()
            try:
                with urlopen(
                    Request(
                        url,
                        headers={
                            "User-Agent": "kalshi-read-only-research/1",
                            "Accept": "application/json",
                        },
                    ),
                    timeout=12,
                ) as res:
                    body = res.read()
                    received = time.time()
                    ref = {
                        "url": url,
                        "params": params,
                        "sent": sent,
                        "received": received,
                        "server_date": res.headers.get("Date"),
                        "sha256": digest(body),
                    }
                    if res.status != 200:
                        raise ValueError(f"Unexpected HTTP {res.status}")
                break
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(2**attempt)
        archive(out / "inputs" / (ref["sha256"] + ".gz"), gzip.compress(body, mtime=0))
        archive(dest, encode(ref))
        time.sleep(0.8)
    return ref


def acquire(out):
    mpath = out / "manifest.json"
    if mpath.exists():
        return json.loads(mpath.read_bytes())
    refs = stored_receipts(out)
    cut = fetch(out, "/historical/cutoff", {})
    cutoff = json.loads(get_raw(out / "inputs", cut["sha256"]))["market_settled_ts"]
    windows = defaultdict(set)
    for book in refs:
        end0 = int(book["received"]) // 60 * 60
        if end0 <= datetime.fromisoformat(cutoff).timestamp():
            # The fixed December cohort was open when these books were observed.
            # A later acquisition would need explicitly verified settlement partition metadata.
            raise ValueError(
                "Book minute predates current cutoff. Use pinned responses for this dated audit."
            )
        windows[end0].update(book["tickers"])
    bars = []
    for end0, tickers in sorted(windows.items()):
        # Request only the two exact ending bars per ticker and ignore any extra inclusive endpoint.
        query = {
            "market_tickers": ",".join(sorted(tickers)),
            "period_interval": 1,
            "start_ts": end0 - 60,
            "end_ts": end0 + 60,
        }
        bars.append(dict(end0=end0, **fetch(out, "/markets/candlesticks", query)))
    result = {
        "protocol_sha256": digest((out / "protocol.md").read_bytes()),
        "direct_books": refs,
        "cutoff": cut,
        "market_settled_ts": cutoff,
        "candles": bars,
    }
    archive(mpath, encode(result))
    return result


def levels(book, key):
    if key not in book or not isinstance(book[key], list):
        return None
    quantities = defaultdict(Decimal)
    for p, q in book[key]:
        price, size = D(str(p)) * 100, D(str(q))
        if (
            not price.is_finite()
            or not size.is_finite()
            or not 0 <= price <= 100
            or size < 0
        ):
            raise ValueError("Invalid direct price or size")
        if size:
            quantities[price] += size
    if not quantities:
        return (None, D(0))
    top = max(quantities)
    return top, quantities[top]


def cents(candle, side, component):
    cell = candle.get(side) or {}
    if cell.get(component + "_dollars") is not None:
        value = D(str(cell[component + "_dollars"])) * 100
    elif cell.get(component) is not None:
        value = D(str(cell[component]))
    else:
        return None
    if not 0 <= value <= 100 or not value.is_finite():
        raise ValueError("Invalid candle price")
    return value


def classify(candle, bid, ask):
    if candle is None:
        return {"candle_present": False}
    cb, ca = (cents(candle, side, "close") for side in ("yes_bid", "yes_ask"))

    def inside(side, price):
        lo, hi = cents(candle, side, "low"), cents(candle, side, "high")
        return lo <= price <= hi if None not in (lo, hi, price) else None

    return {
        "candle_present": True,
        "volume": candle.get("volume_fp", candle.get("volume")),
        "bid_cents": cb,
        "ask_cents": ca,
        "valid_two_sided": 0 < cb < ca < 100 if None not in (cb, ca) else None,
        "valid_yes_ask": 0 < ca < 100 if ca is not None else None,
        "both_prices_exact": cb == bid and ca == ask
        if None not in (cb, ca, bid, ask)
        else None,
        "ask_minus_direct_cents": ca - ask if None not in (ca, ask) else None,
        "bid_minus_direct_cents": cb - bid if None not in (cb, bid) else None,
        "bid_inside_ohlc": inside("yes_bid", bid),
        "ask_inside_ohlc": inside("yes_ask", ask),
        "candle_spread_cents": ca - cb if None not in (ca, cb) else None,
    }


def replay(out):
    manifest = json.loads((out / "manifest.json").read_bytes())
    if digest((out / "protocol.md").read_bytes()) != manifest["protocol_sha256"]:
        raise ValueError("Protocol changed")
    cutoff = json.loads(get_raw(out / "inputs", manifest["cutoff"]["sha256"]))[
        "market_settled_ts"
    ]
    if cutoff != manifest["market_settled_ts"]:
        raise ValueError("Cutoff mismatch")
    candles = {}
    for req in manifest["candles"]:
        page = json.loads(get_raw(out / "inputs", req["sha256"]))
        end0 = req["end0"]
        wanted = set(req["params"]["market_tickers"].split(","))
        if page.get("cursor"):
            raise ValueError("Additional page would be required")
        for market in page["markets"]:
            ticker = market["market_ticker"]
            if ticker not in wanted:
                raise ValueError("Unexpected market")
            for bar in market["candlesticks"]:
                if bar["end_period_ts"] not in (end0, end0 + 60):
                    continue
                key = end0, ticker, bar["end_period_ts"]
                if key in candles and candles[key] != bar:
                    raise ValueError("Conflicting duplicate candle")
                candles[key] = bar
    rows = []
    for ref in manifest["direct_books"]:
        raw = json.loads(get_raw(out / "inputs", ref["body_sha256"]))
        if "orderbooks" in raw:
            found = {b["ticker"]: b for b in raw["orderbooks"]}
            if len(found) != len(raw["orderbooks"]) or (
                set(found) - set(ref["tickers"])
            ):
                raise ValueError("Unexpected/duplicate book ticker")
        else:
            (ticker,) = ref["tickers"]
            found = {ticker: raw}
        prior = int(ref["received"]) // 60 * 60
        for ticker in ref["tickers"]:
            ob = found.get(ticker, {}).get("orderbook_fp", {})
            y, n = levels(ob, "yes_dollars"), levels(ob, "no_dollars")
            valid = y is not None and n is not None
            bid = y[0] if y else None
            ask = 100 - n[0] if n and n[0] is not None else None
            usable = (
                valid
                and (bid is None or 0 < bid < 100)
                and (ask is None or 0 < ask < 100)
                and (bid is None or ask is None or bid < ask)
            )
            row = {
                "group": ref["group"],
                "receipt": ref["label"],
                "ticker": ticker,
                "received_utc": datetime.fromtimestamp(
                    ref["received"], UTC
                ).isoformat(),
                "seconds_after_previous_close": round(ref["received"] - prior, 3),
                "direct_parsable": usable,
                "bid_cents": bid,
                "ask_cents": ask,
                "bid_size": y[1] if y else None,
                "ask_size": n[1] if n else None,
                "direct_spread_cents": ask - bid if None not in (bid, ask) else None,
                "direct_one_lot": (ask is not None and n[1] >= 1) if usable else None,
                "previous": classify(candles.get((prior, ticker, prior)), bid, ask),
                "containing": classify(
                    candles.get((prior, ticker, prior + 60)), bid, ask
                ),
            }
            rows.append(row)
    return rows


def summarize(rows, moment):
    n = Counter()
    for r in rows:
        n["observations"] += 1
        known = r["direct_one_lot"] is not None
        n["known_direct"] += known
        n["direct_yes_one_lot"] += r["direct_one_lot"] is True
        b = r[moment]
        if not b["candle_present"]:
            n["missing_candle"] += 1
            continue
        n["candles"] += 1
        n["valid_two_sided_candles"] += b["valid_two_sided"] is True
        if known and b["valid_yes_ask"] is not None:
            n["ask_availability_compared"] += 1
            n["candle_quoted_direct_one_lot"] += (
                b["valid_yes_ask"] and r["direct_one_lot"]
            )
            n["candle_quoted_direct_under_one"] += (
                b["valid_yes_ask"] and not r["direct_one_lot"]
            )
            n["candle_no_valid_ask_direct_one_lot"] += (
                not b["valid_yes_ask"] and r["direct_one_lot"]
            )
            n["candle_no_valid_ask_direct_under_one"] += (
                not b["valid_yes_ask"] and not r["direct_one_lot"]
            )
        if b["both_prices_exact"] is not None and r["direct_parsable"]:
            n["both_prices_observed"] += 1
            n["both_prices_exact"] += b["both_prices_exact"]
        for side in ("bid", "ask"):
            gap = b[side + "_minus_direct_cents"]
            if gap is not None and r["direct_parsable"]:
                n[side + "_observed"] += 1
                for limit in (1, 3):
                    n[f"{side}_difference_ge_{limit}c"] += abs(gap) >= limit
            within = b[side + "_inside_ohlc"]
            if within is not None and r["direct_parsable"]:
                n[side + "_range_observed"] += 1
                n[side + "_inside_ohlc"] += within
    return dict(n)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["capture", "replay"])
    p.add_argument("--out", type=Path, default=DEFAULT)
    p.add_argument(
        "--write",
        action="store_true",
        help="Write or verify deterministic derived ledger and summary",
    )
    args = p.parse_args()
    if args.mode == "capture":
        acquire(args.out)
    rows = replay(args.out)
    results = {
        g: {
            stage: summarize([r for r in rows if r["group"] == g], stage)
            for stage in ("previous", "containing")
        }
        for g in sorted({r["group"] for r in rows})
    }
    if args.write:
        archive(
            args.out / "ledger.json",
            json.dumps(rows, default=str, sort_keys=True, indent=2).encode() + b"\n",
        )
        archive(args.out / "summary.json", encode(results))
    print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
