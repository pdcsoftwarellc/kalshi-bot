"""Verify portable trade provenance and independently recompute all one-contract cash rows."""

from collections import Counter
from decimal import Decimal

from research.edge_forward.mentions_audit_data import (
    ASOF,
    ORDERS_SHA,
    OUT,
    ROOT,
    SNAP,
    digest,
)
from research.edge_search_120.c_public import load, timestamp


def verify(rows, orders, tapes, alloc, tails, raw=False):
    order_ids = {o["id"] for o in orders}
    assert len(orders) == len(rows) == len(order_ids) == 810
    assert order_ids == {r["id"] for r in rows}
    allocation_ids = set()
    for a in alloc:
        assert a["trade_id"] not in allocation_ids
        allocation_ids.add(a["trade_id"])
    sums = Counter()
    for a in alloc:
        sums[a["id"]] += a["allocated_lots"]
    for r in rows:
        assert sums[r["id"]] == min(1, r["strict_lots"])
        t = tapes[r["ticker"]]
        assert t["status"] == "complete"
        lo = float(r["placed"]) + 2
        hi = min(timestamp(ASOF), timestamp(t["market"]["close_time"]))
        qty = 0
        hit = None
        for x in sorted(
            t["trades"], key=lambda a: (timestamp(a["created_time"]), a["trade_id"])
        ):
            assert isinstance(x["is_block_trade"], bool)
            taker = x["taker_outcome_side"] or x["taker_side"]
            assert taker in ("yes", "no")
            at = timestamp(x["created_time"])
            if x["is_block_trade"] or taker == r["side"] or at <= lo or at >= hi:
                continue
            p = Decimal(x[r["side"] + "_price_dollars"]) * 100
            if p >= r["bid_cents"]:
                continue
            qty += Decimal(x["count_fp"])
            if qty >= 1 and hit is None:
                hit = x["trade_id"]
        assert qty == r["strict_lots"] and hit == r["support_id"]
        m = t["market"]
        is_final = bool(
            m["settlement_ts"]
            and timestamp(m["settlement_ts"]) <= timestamp(ASOF)
            and m["settlement_value_dollars"] is not None
        )
        if hit and is_final:
            pay = Decimal(m["settlement_value_dollars"]) * 100
            if r["side"] == "no":
                pay = 100 - pay
            assert pay - r["bid_cents"] == r["whole_net"] and r["whole_fee_cents"] == 0
        elif not hit and hi == timestamp(m["close_time"]):
            assert r["whole_net"] == 0
        else:
            assert r["whole_net"] is None
    checks = {
        "independent_cash_and_completion_checks": len(rows),
        "distinct_allocated_prints": len(allocation_ids),
    }
    if raw:
        paper_path = SNAP / "paper/mentions.json"
        assert digest(paper_path) == ORDERS_SHA
        archive = load(paper_path)
        orig = {
            o["id"]: o
            for o in archive["orders"]
            if o["rule"] in ("mention_no", "mention_mirror")
            and o["family"] != "sports broadcasts"
            and o["ticker"].partition("-")[0] in archive["non_sports_series"]
            and o["placed"] <= timestamp(ASOF)
        }
        assert set(orig) == order_ids
        for o in orders:
            x = orig[o["id"]]
            for key in (
                "rule",
                "ticker",
                "event",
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
            ):
                assert o[key] == x.get(key)
            live = x.get("live") or {}
            if o["live"] is None:
                assert not live.get("order_id")
            else:
                assert live.get("order_id") and all(
                    live.get(k) == v for k, v in o["live"].items()
                )
        refs = load(OUT / "requests.json.gz")["sources"]
        sources = {}
        for k, ref in refs.items():
            path = ROOT / ref["file"]
            assert path.is_file() and digest(path) == ref["file_sha256"], (k, path)
            sources[k] = load(path)
        terms = load(OUT / "fees.json")
        event_ids = {o["event"] for o in orders}
        overrides = []
        for k, ref in refs.items():
            path = ref["path"]
            if path == "/events/fee_changes":
                overrides.extend(
                    r
                    for r in sources[k]["event_fee_changes"]
                    if r["event_ticker"] in event_ids
                )
            elif path == "/series/fee_changes":
                assert (
                    terms[ref["params"]["series_ticker"]]["changes"]
                    == sources[k]["series_fee_change_arr"]
                )
            elif path.startswith("/series/"):
                series = path.removeprefix("/series/")
                assert all(
                    terms[series][key] == sources[k]["series"][key]
                    for key in ("fee_type", "fee_multiplier")
                )
        assert terms["overrides"] == overrides
        raw_ids = set()
        slugs = {
            "yes_price_dollars",
            "no_price_dollars",
            "taker_side",
            "taker_outcome_side",
            "count_fp",
            "is_block_trade",
            "created_time",
            "trade_id",
            "ticker",
        }
        for t, window in tapes.items():
            allprints = {}
            end = timestamp(window["end"])
            lo = timestamp(window["start"])
            for i, k in enumerate(window["request_ids"]):
                b = sources[k]
                par = refs[k]["params"]
                assert par["ticker"] == t and refs[k]["path"] in (
                    "/markets/trades",
                    "/historical/trades",
                )
                assert par["min_ts"] <= lo or len(window["request_ids"]) > 1
                assert par["max_ts"] >= end or len(window["request_ids"]) > 1
                if b.get("cursor"):
                    nxt = refs[window["request_ids"][i + 1]]
                    assert (
                        nxt["params"]["cursor"] == b["cursor"]
                        and nxt["path"] == refs[k]["path"]
                    )
                for tr in b["trades"]:
                    assert tr["ticker"] == t
                    if lo <= timestamp(tr["created_time"]) <= end:
                        vals = {field: tr.get(field) for field in slugs}
                        tid = vals["trade_id"]
                        assert tid not in allprints or allprints[tid] == vals
                        allprints[tid] = vals
            assert allprints == {x["trade_id"]: x for x in window["trades"]}
            assert not raw_ids.intersection(allprints)
            raw_ids.update(allprints)
            snapshot_market = window["market"]
            matches = [
                m
                for k in window["market_request_ids"]
                for m in sources[k]["markets"]
                if m["ticker"] == t
            ]
            assert any(
                all(m.get(field) == value for field, value in snapshot_market.items())
                for m in matches
            )
        for k, ref in tails["sources"].items():
            f = ROOT / ref["file"]
            assert digest(f) == ref["file_sha256"]
            sources[k] = load(f)
        for w in tails["tails"].values():
            flat = {
                tr["trade_id"]: tr
                for k in w["request_ids"]
                for tr in sources[k]["trades"]
                if timestamp(w["start"])
                < timestamp(tr["created_time"])
                <= float(w["through_cursor"])
            }
            assert set(flat) == {t["trade_id"] for t in w["trades"]}
            for t in w["trades"]:
                assert all(
                    flat[t["trade_id"]].get(field) == v for field, v in t.items()
                )
        # Only deterministic input facts go into replay outputs; raw checks are an optional local validation.
        print(
            f"Verified {len(refs)} raw responses, {len(raw_ids)} distinct prints and {len(tapes)} market records."
        )
    return checks
