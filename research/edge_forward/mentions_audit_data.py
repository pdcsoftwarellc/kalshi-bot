"""Inventory the immutable mention orders and build a portable, public-GET-only audit extract."""

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime

from research.edge_search_120.c_public import ROOT, Public, dump, load, timestamp

OUT = ROOT / "research/results/edge-forward/mentions-audit"
RAW = ROOT / "data/raw/edge-forward-mentions-audit"
SNAP = ROOT / "data/raw/edge-169e1c8d/data"
ORIG = ROOT / "research/results/edge-discovery-2026-12-07"
OLD = ROOT / "research/results/edge-search-120"
SNAP_ID = "169e1c8db167fb7114aba203e3b16e5b1bebaedd8d513d512298265482c65ab0"
ASOF = "2026-12-07T23:46:17+00:00"
ORDERS_SHA = "e02912b17947bf0f94867d3fe787ca0f4334ecf859783c8f7b8827cfa55218de"


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat()


def inventory():
    if (OUT / "input_sha256.json").exists():
        raise ValueError("Immutable bundle already present. Use the offline replay.")
    src = SNAP / "paper/mentions.json"
    assert digest(src) == ORDERS_SHA
    paper = load(src)
    orders = []
    groups = defaultdict(list)
    series = set(paper["non_sports_series"])
    for o in paper["orders"]:
        if (
            o["rule"] not in {"mention_no", "mention_mirror"}
            or o["ticker"].partition("-")[0] not in series
            or o["family"] == "sports broadcasts"
            or o["placed"] > timestamp(ASOF)
        ):
            continue
        x = {
            k: o.get(k)
            for k in (
                "id",
                "rule",
                "ticker",
                "event",
                "day",
                "side",
                "price",
                "placed",
                "seen",
                "polled",
                "checked",
                "filled_at",
                "size_through",
                "status",
                "net",
                "payout",
                "spread",
                "yes_mid",
            )
        }
        if x["yes_mid"] is None:
            x["yes_mid"] = (
                101 - o["price"] - o["spread"] / 2
                if o["side"] == "no"
                else o["price"] - 1 + o["spread"] / 2
            )
        lv = o.get("live") or {}
        x["live"] = (
            {
                k: lv.get(k)
                for k in ("count", "filled", "cost", "fees", "exchange_status", "pnl")
            }
            if lv.get("order_id")
            else None
        )
        orders.append(x)
        if o["side"] == "no" and 20 <= x["yes_mid"] <= 80:
            groups[o["event"]].append(x)
    ranks = {}
    scoped = {}
    for e, arr in groups.items():
        distinct = []
        for o in sorted(arr, key=lambda y: (y["placed"], y["id"], y["ticker"])):
            if o["ticker"] not in distinct:
                distinct.append(o["ticker"])
        ranks.update({t: i for i, t in enumerate(distinct, 1)})
        scoped[e] = distinct[:5]
    old = load(ORIG / "inventory.json")["mentions"]
    assert scoped == {e: [x["ticker"] for x in z] for e, z in old.items()}
    for o in orders:
        o["cap_rank"] = ranks.get(o["ticker"])
        o["capped"] = o["cap_rank"] is not None and o["cap_rank"] <= 5
    assert len(orders) == 810 and len({o["ticker"] for o in orders}) == 405
    dates = {}
    for e in sorted({x["event"] for x in orders}):
        cohort = [x for x in orders if x["event"] == e]
        dates[e] = {
            "event_day": cohort[0]["day"],
            "series": e.partition("-")[0],
            "orders": len(cohort),
            "terms": len({o["ticker"] for o in cohort}),
            "capped_terms": len(scoped.get(e, [])),
            "saved_status": Counter(o["status"] for o in cohort),
            "first_placed": iso(min(x["placed"] for x in cohort)),
            "last_placed": iso(max(x["placed"] for x in cohort)),
        }
    dump(OUT / "orders.json.gz", sorted(orders, key=lambda x: x["id"]))
    dump(
        OUT / "inventory.json",
        {
            "snapshot": SNAP_ID,
            "asof": ASOF,
            "mentions_sha256": ORDERS_SHA,
            "orders": len(orders),
            "tickers": 405,
            "events": dates,
            "source_file": "data/paper/mentions.json",
            "prior_universe_sha256": digest(ORIG / "inventory.json"),
            "prior_capped_tickers": sum(map(len, scoped.values())),
        },
    )


class Cached:
    """Reuse hash-addressed public GETs already held locally before a new read."""

    def __init__(self):
        self.api = Public(RAW)
        self.cut = self.api.cut
        self.previous = load(ORIG / "requests.json")
        self.caches = [
            ROOT / "data/raw/edge-public-2026-12-07",
            SNAP / "raw/cost-research-v1",
            ROOT / "data/raw/edge-search-mention-quantity",
            ROOT / "data/raw/edge-search-120-mention-accepted",
            ROOT / "data/raw/edge-search-120-mention-extension",
            ROOT / "data/raw/edge-search-120-original-closeout",
            ROOT / "data/raw/edge-search-120-original-closeout-final",
        ]
        self.refs = {}
        for key, row in self.api.refs.items():
            self.refs[key] = {
                **row,
                "source": "audit runtime",
                "file": str(
                    (RAW / (key + "." + row["file_sha256"] + ".json.gz")).relative_to(
                        ROOT
                    )
                ),
            }

    def get(self, path, **params):
        key = hashlib.sha256(
            json.dumps([path, params], sort_keys=True).encode()
        ).hexdigest()
        for old in self.caches:
            for suffix in (".json", ".json.gz"):
                f = old / (key + suffix)
                if not f.is_file():
                    continue
                h = digest(f)
                if old.name == "edge-public-2026-12-07" and key in self.previous:
                    assert h == self.previous[key]["sha256"]
                data = load(f)
                self.refs[key] = {
                    "path": path,
                    "params": params,
                    "file_sha256": h,
                    "file": str(f.relative_to(ROOT)),
                    "source": "existing",
                }
                return key, data
        data = self.api.get(path, **params)
        self.refs[key] = {
            **self.api.refs[key],
            "source": "audit cache or new public GET",
            "file": str((RAW / (key + ".json.gz")).relative_to(ROOT)),
        }
        return key, data

    def pages(self, path, kind, **params):
        seen = set()
        ids = []
        vals = []
        while True:
            key, body = self.get(path, **params)
            ids.append(key)
            vals.extend(body[kind])
            cursor = body.get("cursor")
            if not cursor:
                return ids, vals
            if cursor in seen:
                raise ValueError("Repeated public cursor")
            seen.add(cursor)
            params["cursor"] = cursor


def acquire():
    if (OUT / "input_sha256.json").exists():
        raise ValueError("Immutable bundle already present. Use the offline replay.")
    orders = load(OUT / "orders.json.gz")
    api = Cached()
    by_event = defaultdict(list)
    for o in orders:
        by_event[o["event"]].append(o)
    market = {}
    missing = {}
    lists = {}
    for e, group in sorted(by_event.items()):
        cutoff = timestamp(api.cut["market_settled_ts"])
        first = min(o["placed"] for o in group)
        routes = (
            ("/markets",) if first >= cutoff else ("/historical/markets", "/markets")
        )
        for route in routes:
            keys, arr = api.pages(route, "markets", event_ticker=e, limit=1000)
            for m in arr:
                assert m["event_ticker"] == e
                old = bool(
                    m.get("settlement_ts") and timestamp(m["settlement_ts"]) < cutoff
                )
                if old != (route == "/historical/markets"):
                    continue
                market[m["ticker"]] = {
                    k: m.get(k)
                    for k in (
                        "ticker",
                        "event_ticker",
                        "open_time",
                        "close_time",
                        "settlement_ts",
                        "settlement_value_dollars",
                    )
                }
                lists[m["ticker"]] = keys
        missing[e] = [o["ticker"] for o in group if o["ticker"] not in market]
    fee_data = {}
    for s in sorted({o["event"].partition("-")[0] for o in orders}):
        _, b = api.get("/series/" + s)
        _, c = api.get("/series/fee_changes", series_ticker=s, show_historical="true")
        fee_data[s] = {
            "fee_type": b["series"]["fee_type"],
            "fee_multiplier": b["series"]["fee_multiplier"],
            "changes": c["series_fee_change_arr"],
        }
    _, overrides = api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
    fee_data["overrides"] = [x for x in overrides if x["event_ticker"] in by_event]
    dump(OUT / "fees.json", fee_data)
    original_n = 0
    new_n = 0
    tape = {}
    public = load(ORIG / "public-inputs.json.gz")["mentions"]
    eligible = {t for e, z in public.items() for t in z}
    for o in orders:
        t = o["ticker"]
        if t in tape:
            continue
        same = [r for r in orders if r["ticker"] == t]
        if t not in market:
            tape[t] = {
                "market": None,
                "status": "missing_market",
                "request_ids": [],
                "trades": [],
                "start": None,
                "end": None,
            }
            continue
        m = market[t]
        lo = min(r["placed"] for r in same) - (3600 if t in eligible else 0)
        stop = min(timestamp(ASOF), timestamp(m["close_time"]))
        cutoff = timestamp(api.cut["trades_created_ts"])
        hits = {}
        refs = []
        for rt, start, end in [
            ("/historical/trades", lo, min(cutoff, stop)),
            ("/markets/trades", max(cutoff, lo), stop),
        ]:
            if end <= start:
                continue
            ids, arr = api.pages(
                rt,
                "trades",
                ticker=t,
                min_ts=math.floor(start) - 1,
                max_ts=math.ceil(end) + 1,
                limit=1000,
            )
            refs.extend(ids)
            for trade in arr:
                assert trade["ticker"] == t
                ts = timestamp(trade["created_time"])
                if not lo <= ts <= stop:
                    continue
                vals = {
                    k: trade.get(k)
                    for k in (
                        "ticker",
                        "created_time",
                        "trade_id",
                        "count_fp",
                        "yes_price_dollars",
                        "no_price_dollars",
                        "taker_outcome_side",
                        "taker_side",
                        "is_block_trade",
                    )
                }
                key = vals["trade_id"]
                if not key:
                    raise ValueError("Missing trade ID")
                if key in hits and vals != hits[key]:
                    raise ValueError("Conflicting trade ID")
                hits[key] = vals
        tape[t] = {
            "market": m,
            "start": iso(lo),
            "end": iso(stop),
            "status": "complete",
            "request_ids": refs,
            "market_request_ids": lists[t],
            "trades": sorted(
                hits.values(), key=lambda x: (x["created_time"], x["trade_id"])
            ),
        }
        original_n += all(api.refs[k]["source"] == "existing" for k in refs)
        new_n += not all(api.refs[k]["source"] == "existing" for k in refs)
        if len(tape) % 50 == 0:
            print(
                f"Terms {len(tape)}. Existing complete windows {original_n}. Additional {new_n}.",
                flush=True,
            )
    dump(OUT / "tape.json.gz", tape)
    dump(OUT / "requests.json.gz", {"cutoff": api.cut, "sources": api.refs})
    dump(
        OUT / "coverage.json",
        {
            "asof": ASOF,
            "events": len(by_event),
            "tickers": len(tape),
            "existing_complete_windows": original_n,
            "additional_windows": new_n,
            "markets_missing": {e: z for e, z in missing.items() if z},
            "requests_by_source": Counter(r["source"] for r in api.refs.values()),
            "status_by_ticker": Counter(r["status"] for r in tape.values()),
            "raw_deduped_trade_rows": sum(len(z["trades"]) for z in tape.values()),
        },
    )
    files = [
        "orders.json.gz",
        "inventory.json",
        "fees.json",
        "tape.json.gz",
        "requests.json.gz",
        "coverage.json",
    ]
    dump(OUT / "input_sha256.json", {name: digest(OUT / name) for name in files})
    api.api.client.close()


def legacy_tails():
    """The legacy poll could increment its counter after close; isolate those diagnostics."""
    if (OUT / "legacy-tail-sha256.json").exists():
        raise ValueError("Immutable legacy tail already exists.")
    orders = load(OUT / "orders.json.gz")
    tapes = load(OUT / "tape.json.gz")
    earlier = load(OUT / "requests.json.gz")["sources"]
    api = Cached()
    tails = {}
    for ticker in sorted(tapes):
        w = tapes[ticker]
        lo = timestamp(w["end"])
        seen = max((o["seen"] for o in orders if o["ticker"] == ticker), default=lo)
        if seen <= lo:
            continue
        # The main study ended exactly at published close. No tail enters its fill estimate.
        upper = min(seen, timestamp(ASOF))
        recs = {}
        reuse = [k for k in w["request_ids"] if earlier[k]["params"]["max_ts"] > upper]
        if reuse:
            arr = [t for k in reuse for t in load(ROOT / earlier[k]["file"])["trades"]]
            ids = reuse
        else:
            cutoff = timestamp(api.cut["trades_created_ts"])
            ids = []
            arr = []
            for rt, start, end in [
                ("/historical/trades", lo, min(upper, cutoff)),
                ("/markets/trades", max(lo, cutoff), upper),
            ]:
                if start >= end:
                    continue
                ks, items = api.pages(
                    rt,
                    "trades",
                    ticker=ticker,
                    min_ts=math.floor(start) - 1,
                    max_ts=math.ceil(end) + 1,
                    limit=1000,
                )
                ids.extend(ks)
                arr.extend(items)
        for t in arr:
            if not lo < timestamp(t["created_time"]) <= upper:
                continue
            assert t["ticker"] == ticker
            v = {
                k: t.get(k)
                for k in (
                    "ticker",
                    "created_time",
                    "trade_id",
                    "count_fp",
                    "yes_price_dollars",
                    "no_price_dollars",
                    "taker_outcome_side",
                    "taker_side",
                    "is_block_trade",
                )
            }
            assert v["trade_id"] and (
                v["trade_id"] not in recs or recs[v["trade_id"]] == v
            )
            recs[v["trade_id"]] = v
        tails[ticker] = {
            "start": iso(lo),
            "through_cursor": seen,
            "request_ids": ids,
            "trades": sorted(
                recs.values(), key=lambda t: (t["created_time"], t["trade_id"])
            ),
        }
    dump(
        OUT / "legacy-tails.json.gz",
        {
            "cutoff": api.cut,
            "tails": tails,
            "sources": {
                **{
                    k: earlier[k]
                    for w in tails.values()
                    for k in w["request_ids"]
                    if k in earlier
                },
                **api.refs,
            },
        },
    )
    dump(
        OUT / "legacy-tail-sha256.json",
        {"legacy-tails.json.gz": digest(OUT / "legacy-tails.json.gz")},
    )
    api.api.client.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["inventory", "acquire", "both", "legacy-tails"])
    a = p.parse_args()
    if a.stage == "legacy-tails":
        legacy_tails()
    if a.stage in ("inventory", "both"):
        inventory()
    if a.stage in ("acquire", "both"):
        acquire()
