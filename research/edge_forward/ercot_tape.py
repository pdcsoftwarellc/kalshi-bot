"""Read-only, offline-replayable public tape audit of an already fixed set of ERCOT tickers."""

import argparse
import base64
import csv
import gzip
import hashlib
import io
import json
import math
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen, Request

from research.edge_forward.nba_store import atomic, ts, utc
from research.edge_forward.nba_rules import taker_fee

BASE = "https://external-api.kalshi.com/trade-api/v2"
SERIES = "KXTXERCOTPEAKD"
OUT = Path("research/results/edge-forward/ercot-tape")
CACHE = Path.home() / "code/kalshi-bot/data/raw/edge-forward-ercot-tape-v1"
D = Decimal


def read(p):
    return json.loads(
        gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
    )


def save(p, obj):
    j = (
        json.dumps(obj, sort_keys=True, indent=None if p.suffix == ".gz" else 2) + "\n"
    ).encode()
    atomic(p, gzip.compress(j, mtime=0) if p.suffix == ".gz" else j)


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Archive:
    def __init__(self, rows):
        self.requests = rows

    def get(self, path, params):
        k = key(path, params)
        r = self.requests[k]
        b = base64.b64decode(r["raw"])
        if (
            sha(b) != r["hash"]
            or r["path"] != path
            or r["params"] != params
            or r["http"] != 200
        ):
            raise ValueError("cached receipt mismatch")
        return json.loads(b)


class Client(Archive):
    def __init__(self, cache):
        super().__init__({})
        self.cache = cache
        cache.mkdir(exist_ok=True, parents=True)
        self.last = 0

    def get(self, path, params):
        k = key(path, params)
        target = self.cache / (k + ".json.gz")
        if path != "/historical/cutoff" and target.exists():
            self.requests[k] = read(target)
        if k not in self.requests:
            if path not in (
                "/historical/cutoff",
                "/historical/trades",
                "/markets/trades",
                "/series/" + SERIES,
                "/series/fee_changes",
                "/events/fee_changes",
            ):
                raise ValueError("outside anonymous GET scope")
            url = BASE + path + ("?" + urlencode(params) if params else "")
            for attempt in range(4):
                time.sleep(max(0, 0.66 + self.last - time.monotonic()))
                self.last = time.monotonic()
                at = time.time()
                try:
                    with urlopen(
                        Request(
                            url,
                            method="GET",
                            headers={"User-Agent": "KalshiBot-ReadOnly-Research/1"},
                        ),
                        timeout=15,
                    ) as res:
                        b = res.read()
                        h = res.headers
                        rc = res.status
                    break
                except Exception:
                    if attempt == 3:
                        raise
                    time.sleep(2**attempt)
            r = {
                "sent_utc": utc(at),
                "received_utc": utc(time.time()),
                "http": rc,
                "path": path,
                "params": params,
                "server_date": h.get("Date"),
                "hash": sha(b),
                "raw": base64.b64encode(b).decode(),
            }
            self.requests[k] = r
            save(target, r)
        return super().get(path, params)


def key(path, params):
    return sha(json.dumps([path, params], sort_keys=True).encode())


def pages(api, path, params, field):
    q = dict(params)
    seen = set()
    refs = []
    rows = []
    while True:
        data = api.get(path, q)
        refs.append(key(path, q))
        if not isinstance(data.get(field), list):
            raise ValueError("incomplete public response")
        rows.extend(data[field])
        c = data.get("cursor")
        if not c:
            return rows, refs
        if c in seen:
            raise ValueError("repeated cursor")
        seen.add(c)
        q = {**q, "cursor": c}


def inputs(api, cp):
    cutoff = api.get("/historical/cutoff", {})
    bound = ts(cutoff["trades_created_ts"])
    s = api.get("/series/" + SERIES, {})["series"]
    c = api.get(
        "/series/fee_changes", {"series_ticker": SERIES, "show_historical": "true"}
    )["series_fee_change_arr"]
    ovs, _ = pages(api, "/events/fee_changes", {"limit": 1000}, "event_fee_changes")
    feeinfo = {
        SERIES: {
            "fee_type": s["fee_type"],
            "fee_multiplier": s["fee_multiplier"],
            "changes": c,
        },
        "overrides": [v for v in ovs if v["event_ticker"].startswith(SERIES + "-")],
    }
    result = {}
    for r in cp:
        t = r["ticker"]
        op = ts(r["open"])
        close = ts(r["close"])
        q = {"ticker": t, "limit": 1000}
        routes = (
            [("/markets/trades", q)]
            if op >= bound
            else [("/historical/trades", q)]
            if close < bound
            else [
                ("/historical/trades", {**q, "max_ts": math.ceil(bound) + 1}),
                ("/markets/trades", {**q, "min_ts": math.floor(bound) - 1}),
            ]
        )
        trades = {}
        ids = []
        repeats = 0
        for path, params in routes:
            got, refs = pages(api, path, params, "trades")
            ids.extend(refs)
            for tr in got:
                if tr["ticker"] != t:
                    raise ValueError("unexpected ticker")
                i = tr["trade_id"]
                if not i:
                    raise ValueError("missing trade identity")
                if i in trades:
                    if trades[i] != tr:
                        raise ValueError("conflicting duplicate ID")
                    repeats += 1
                trades[i] = tr
        result[t] = {
            "trades": sorted(
                trades.values(), key=lambda x: (ts(x["created_time"]), x["trade_id"])
            ),
            "requests": ids,
            "duplicate_ids": repeats,
        }
    return cutoff, feeinfo, result


def windows(t, r):
    d = ts(r["clock"])
    arrival = d + 60
    op = ts(r["open"])
    cl = ts(r["close"])
    labels = ["lifetime"]
    if op <= t < d:
        labels.append("prior")
        if t >= d - 3600:
            labels.append("prior_60m")
    elif d <= t <= arrival and t < cl:
        labels.append("latency")
    elif arrival < t < cl:
        labels.append("post")
        for sec, label in [(10, "post_10s"), (300, "post_5m"), (3600, "post_60m")]:
            if t <= arrival + sec:
                labels.append(label)
    else:
        labels.append("outside_session")
    return labels


WINDOWS = (
    "lifetime",
    "prior",
    "prior_60m",
    "latency",
    "post",
    "post_10s",
    "post_5m",
    "post_60m",
    "outside_session",
)


def trade_rows(cohort, r, dates, feeinfo):
    out = []
    for tr in r["trades"]:
        at = ts(tr["created_time"])
        price = D(tr["yes_price_dollars"]) * 100
        size = D(tr["count_fp"])
        if size <= 0 or not 0 <= price <= 100:
            raise ValueError("invalid print")
        if D(tr["yes_price_dollars"]) + D(tr["no_price_dollars"]) != 1:
            raise ValueError("unexpected two-side price semantics")
        m = {
            "event_ticker": tr["ticker"].split("-T")[0],
            "fee_waiver_expiration_time": dates.get("fee_waiver_expiration_time"),
        }
        fee = taker_fee(feeinfo, m, at, float(price))
        actual = price + D(str(fee)) if fee is not None else None
        quote_side = tr.get("taker_outcome_side") or tr.get("taker_side") or "unknown"
        out.append(
            {
                "day": cohort["day"],
                "ticker": tr["ticker"],
                "id": tr["trade_id"],
                "trade_utc": tr["created_time"],
                "offset_from_D_seconds": round(at - ts(cohort["clock"]), 6),
                "windows": windows(at, cohort),
                "aggressor": quote_side,
                "taker_outcome_side": tr.get("taker_outcome_side"),
                "taker_side": tr.get("taker_side"),
                "taker_book_side": tr.get("taker_book_side"),
                "block": tr.get("is_block_trade"),
                "contracts": str(size),
                "yes_price_cents": str(price),
                "taker_fee_on_one_yes_cents": fee,
                "hypothetical_all_in_cents": str(actual)
                if actual is not None
                else None,
                "within_cap": actual <= D(97) if actual is not None else None,
            }
        )
    return out


def metrics(tape):
    lit = [t for t in tape if t["block"] is False]
    ok = [t for t in lit if t["within_cap"]]

    def qty(t):
        return sum((D(x["contracts"]) for x in t), D(0))

    out = {
        "all_prints": len(tape),
        "all_qty": str(qty(tape)),
        "yes_price_notional_usd": str(
            sum(
                (
                    D(t["contracts"]) * D(t["yes_price_cents"]) / 100
                    for t in tape
                    if t.get("yes_price_cents") is not None
                ),
                D(0),
            )
        ),
        "lit_sub_one_prints": sum(D(t["contracts"]) < 1 for t in lit),
        "lit_prints": len(lit),
        "lit_qty": str(qty(lit)),
        "block_prints": sum(t["block"] is True for t in tape),
        "block_qty": str(qty([t for t in tape if t["block"] is True])),
        "unclassified_block": sum(t["block"] is None for t in tape),
        "cap_prints": len(ok),
        "cap_qty": str(qty(ok)),
        "cap_whole_prints": sum(D(t["contracts"]) >= 1 for t in ok),
        "cap_sub_one_prints": sum(D(t["contracts"]) < 1 for t in ok),
        "cap_all_blocks_qty": str(qty([t for t in tape if t["within_cap"]])),
    }
    for side in ("yes", "no", "unknown"):
        by_side = [
            t
            for t in lit
            if (t["aggressor"] if t["aggressor"] in ("yes", "no") else "unknown")
            == side
        ]
        out[f"lit_{side}_prints"] = len(by_side)
        out[f"lit_{side}_qty"] = str(qty(by_side))
        g = [
            t
            for t in ok
            if (t["aggressor"] if t["aggressor"] in ("yes", "no") else "unknown")
            == side
        ]
        out.update(
            {
                f"cap_{side}_prints": len(g),
                f"cap_{side}_qty": str(qty(g)),
                f"cap_{side}_whole_prints": sum(D(t["contracts"]) >= 1 for t in g),
            }
        )
    return out


def csvfile(p, rows):
    s = io.StringIO()
    w = csv.DictWriter(s, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    atomic(p, s.getvalue().encode())


def score(out, archive, cohortfile):
    pack = read(archive)
    pin = read(cohortfile)
    if sha(cohortfile.read_bytes()) != pack["cohort_sha"]:
        raise ValueError("cohort changed")
    if (
        sha((Path(__file__).with_name("ercot_tape_protocol.md")).read_bytes())
        != pack["registration"]
    ):
        raise ValueError("protocol changed")
    api = Archive(pack["requests"])
    cut, feeinfo, raw = inputs(api, pin["rows"])
    all_tape = []
    daily = []
    events = []
    seen_ids = set()
    for sig in pin["rows"]:
        t = sig["ticker"]
        body = raw[t]
        trades = trade_rows(sig, body, pack["market"][t], feeinfo)
        for tr in trades:
            if tr["id"] in seen_ids:
                raise ValueError("duplicate exchange ID across tickers")
            seen_ids.add(tr["id"])
        all_tape += trades
        allq = sum((D(k["contracts"]) for k in trades), D(0))
        diff = allq - D(sig["market_volume_fp"])
        events.append(
            {
                **sig,
                "retrieved_prints": len(trades),
                "tape_total_contracts": str(allq),
                "tape_minus_market_contracts": str(diff),
                "deduplicated": body["duplicate_ids"],
                "pages": len(body["requests"]),
                "receipt_keys": body["requests"],
            }
        )
        for w in WINDOWS:
            daily.append(
                {
                    "day": sig["day"],
                    "ticker": t,
                    "window": w,
                    **metrics([k for k in trades if w in k["windows"]]),
                }
            )
    agg = {}
    for w in WINDOWS:
        days = [r for r in daily if r["window"] == w]
        allwin = [k for k in all_tape if w in k["windows"]]
        m = metrics(allwin)
        m.update(
            n_days=len(days),
            silent_days=sum(r["all_prints"] == 0 for r in days),
            any_trade_days=sum(r["all_prints"] > 0 for r in days),
            days_any_cap=sum(r["cap_prints"] > 0 for r in days),
            days_one_whole_cap=sum(r["cap_whole_prints"] > 0 for r in days),
            days_aggregate_one_cap=sum(D(r["cap_qty"]) >= 1 for r in days),
            days_only_sub_one_cap=sum(
                r["cap_prints"] > 0 and r["cap_whole_prints"] == 0 for r in days
            ),
            yes_aggressor_cap_days=sum(r["cap_yes_prints"] > 0 for r in days),
            no_aggressor_cap_days=sum(r["cap_no_prints"] > 0 for r in days),
            cap_dates=[r["day"] for r in days if r["cap_prints"]],
        )
        agg[w] = m
    summary = {
        "trade_cutoff": cut["trades_created_ts"],
        "snapshot_of_public_acquisition_utc": pack["saved_utc"],
        "tickers": len(events),
        "fee_schedule": feeinfo,
        "requests": len(api.requests),
        "pages": sum(r["pages"] for r in events),
        "duplicate_trade_ids": sum(r["deduplicated"] for r in events),
        "lifetime_market_volume": str(
            sum((D(r["market_volume_fp"]) for r in events), D(0))
        ),
        "volume_discrepancy_days": [
            r for r in events if D(r["tape_minus_market_contracts"]) != 0
        ],
        "windows": agg,
        "direct_books_at_historical_clock": 0,
        "location_of_book_inventory": "owned-inventory.json",
        "nonfractional_prints": sum(
            D(r["contracts"]) == D(r["contracts"]).to_integral_value() for r in all_tape
        ),
        "fractional_prints": sum(
            D(r["contracts"]) != D(r["contracts"]).to_integral_value() for r in all_tape
        ),
    }
    save(out / "summary.json", summary)
    save(out / "reconciliation.json", events)
    csvfile(out / "windows-by-day.csv", daily)
    csvfile(
        out / "trade-ledger.csv",
        [{**r, "windows": "|".join(r["windows"])} for r in all_tape],
    )
    return summary


def main():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("cmd", choices=["capture", "replay"])
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--cache", type=Path, default=CACHE)
    a = p.parse_args()
    a.out.mkdir(exist_ok=True, parents=True)
    archive = a.out / "public-tape.json.gz"
    cohort = a.out / "fixed-cohort.json"
    rows = read(cohort)["rows"]
    if a.cmd == "capture" and not archive.exists():
        pinned = (
            Path.home()
            / "code/kalshi-bot/research/results/edge-forward/ercot-settlements/inputs"
        )
        raw_market = next(
            r for r in (read(f) for f in pinned.glob("*.gz")) if "markets" in r
        )
        join = {m["ticker"]: m for m in raw_market["markets"]}
        mk = {}
        for r in rows:
            m = join[r["ticker"]]
            assert (
                r["market_volume_fp"] == m["volume_fp"]
                and r["close"] == m["close_time"]
                and r["open"] == m["open_time"]
            )
            mk[r["ticker"]] = {
                k: m.get(k)
                for k in (
                    "volume_fp",
                    "fee_waiver_expiration_time",
                    "open_time",
                    "close_time",
                )
            }
        api = Client(a.cache)
        inputs(api, rows)
        save(
            archive,
            {
                "saved_utc": utc(time.time()),
                "registration": sha(
                    Path(__file__).with_name("ercot_tape_protocol.md").read_bytes()
                ),
                "cohort_sha": sha(cohort.read_bytes()),
                "requests": api.requests,
                "market": mk,
            },
        )
    z = score(a.out, archive, cohort)
    print(
        json.dumps(
            {
                k: z[k]
                for k in (
                    "tickers",
                    "requests",
                    "pages",
                    "trade_cutoff",
                    "lifetime_market_volume",
                    "duplicate_trade_ids",
                    "volume_discrepancy_days",
                )
            },
            indent=2,
        )
    )
    for w in (
        "lifetime",
        "prior",
        "latency",
        "post",
        "post_10s",
        "post_5m",
        "post_60m",
    ):
        print(
            w,
            {
                k: z["windows"][w][k]
                for k in (
                    "all_prints",
                    "all_qty",
                    "silent_days",
                    "cap_prints",
                    "cap_qty",
                    "days_any_cap",
                    "days_one_whole_cap",
                    "days_aggregate_one_cap",
                )
            },
        )


if __name__ == "__main__":
    main()
