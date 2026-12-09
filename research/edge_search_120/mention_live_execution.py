"""Read-only public tape audit of the 32 acknowledged mention orders in a dated local extract."""

import argparse
import csv
import hashlib
import re
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from research.edge_search_120.c1_backfill import iso, trades
from research.edge_search_120.c_public import ROOT, Public, dump, load, timestamp

OUT = ROOT / "research/results/edge-search-120/mention_live_execution"
RAW = ROOT / "data/raw/edge-search-120-mention-accepted"
ASOF = "2026-12-08T02:08:34.552413+00:00"
ORIGINAL = "2026-12-07T23:46:17+00:00"
ORIG_HASH = "aa27604b1b2dcca611dc97019f20ec0728ed2c345eaf53e4c88401ac1d6a2526"
D = Decimal


def log_times(path):
    # The retained UTC clock-only stdout rolls at midnight. Its last write belongs
    # to the freeze date and the acknowledgment anchors are independently checked.
    lines = path.read_text().splitlines()
    result = []
    last = datetime.fromisoformat(ASOF)
    current = last.date()
    for line in reversed(lines):
        a = re.match(r"^(\d\d:\d\d:\d\d) (.*)$", line)
        if not a:
            continue
        clock = datetime.fromisoformat(str(current) + "T" + a[1] + "+00:00")
        if clock > last + timedelta(hours=12):
            current -= timedelta(days=1)
            clock -= timedelta(days=1)
        last = clock
        result.append((clock.timestamp(), a[2]))
    return list(reversed(result))


def freeze(src):
    if (OUT / "orders.json.gz").exists():
        raise ValueError("Existing dated order extract is immutable")
    OUT.mkdir(parents=True, exist_ok=True)

    def path(name):
        return Path(str(src) + name)

    source = path("mentions.json")
    assert hashlib.sha256(source.read_bytes()).hexdigest() == ORIG_HASH
    data = load(source)
    ns = set(data["non_sports_series"])
    logs = log_times(path("mentions.log"))
    rows = []
    all_regular = []
    for order in data["orders"]:
        if (
            order["rule"] != "mention_no"
            or order["family"] == "sports broadcasts"
            or order["ticker"].partition("-")[0] not in ns
        ):
            continue
        all_regular.append(order)
        live = order.get("live") or {}
        if not (live.get("order_id") and live["count"] == 1):
            continue
        fields = (
            "ticker",
            "event",
            "day",
            "price",
            "placed",
            "polled",
            "seen",
            "checked",
            "yes_mid",
            "spread",
            "status",
            "filled_at",
        )
        row = {k: order.get(k) for k in fields}
        row["snapshot_group"] = (
            "original" if row["placed"] <= timestamp(ORIGINAL) else "subsequent"
        )
        row["live"] = {
            k: live.get(k)
            for k in ("count", "filled", "cost", "fees", "exchange_status", "pnl")
        }
        t = row["ticker"]
        ack = [s for s, msg in logs if msg.startswith("LIVE order " + t + " ")]
        assert len(ack) == 1 and abs(ack[0] - row["placed"]) < 10, (
            t,
            ack,
            row["placed"],
        )
        row["ack_second"] = ack[0]
        row["fill_log_seconds"] = [
            s for s, msg in logs if msg.startswith("LIVE fill " + t + " ")
        ]
        row["refresh_error_seconds"] = [
            s
            for s, msg in logs
            if msg.startswith("live error " + t + ":") and s >= ack[0]
        ]
        rows.append(row)
    assert len(rows) == 32 and len({r["ticker"] for r in rows}) == 32
    events = {r["event"] for r in rows}
    same = [o for o in all_regular if o["event"] in events]
    group_info = {}
    for e in sorted(events):
        scope = [o for o in same if o["event"] == e]
        group_info[e] = {
            "regular_paper_orders": len(scope),
            "in_mid_band": sum(
                20 <= o.get("yes_mid", 101 - o["price"] - o["spread"] / 2) <= 80
                for o in scope
            ),
            "accepted_one_lots": sum(
                bool((o.get("live") or {}).get("order_id")) for o in scope
            ),
            "explicit_skip_ticks": sum(
                msg.startswith("live skip " + e + "-") for _, msg in logs
            ),
            "explicit_error_ticks": sum(
                msg.startswith("live error " + e + "-") for _, msg in logs
            ),
            "unacknowledged_state_errors": sum(
                bool(o.get("live", {}).get("error"))
                and not o.get("live", {}).get("order_id")
                for o in scope
            ),
        }
    manifest = {
        "asof": ASOF,
        "source": "Local states and stdout as read. The retained projection excludes account IDs.",
        "files_sha256": {
            n: hashlib.sha256(path(n).read_bytes()).hexdigest()
            for n in ("mentions.json", "state.json", "journal.jsonl", "mentions.log")
        },
        "accepted": len(rows),
        "events": group_info,
        "source_pinned": "169e1c8d separates the first 15 from 17 later acknowledgments.",
        "journal_mentions_records": sum(
            "mention" in l.lower()
            for l in path("journal.jsonl").read_text().splitlines()
        ),
    }
    dump(OUT / "orders.json.gz", rows)
    dump(OUT / "inventory.json", manifest)


def acquire():
    if (OUT / "tape.json.gz").exists():
        raise ValueError("Existing dated public response extract is immutable")
    api = Public(RAW)
    by = {}
    for o in load(OUT / "orders.json.gz"):
        end = min(timestamp(ASOF), o["polled"])
        by[o["ticker"]] = {
            "start": o["placed"] - 3600,
            "end": end,
            "trades": trades(api, o["ticker"], o["placed"] - 3600 - 0.001, end),
        }
    dump(OUT / "tape.json.gz", by)
    dump(OUT / "requests.json.gz", {"cutoffs": api.cut, "receipts": api.refs})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "stage", choices=["freeze", "acquire", "score", "audit_sources"]
    )
    parser.add_argument("--source-prefix", type=Path)
    args = parser.parse_args()
    if args.stage == "freeze":
        freeze(args.source_prefix)
    elif args.stage == "acquire":
        acquire()
    elif args.stage == "score":
        score()
    else:
        audit_sources(args.source_prefix)


def audit_sources(prefix):
    updated = Path(str(prefix) + "mentions.json")
    assert hashlib.sha256(updated.read_bytes()).hexdigest() == ORIG_HASH
    original = ROOT / "data/raw/edge-169e1c8d/data/paper/mentions.json"
    old = load(original)
    current = load(updated)
    confirmed = load(OUT / "orders.json.gz")
    events = {r["event"] for r in confirmed}

    def relevant(data):
        return [
            o
            for o in data["orders"]
            if o["event"] in events
            and o["rule"] == "mention_no"
            and o["family"] != "sports broadcasts"
            and o["ticker"].partition("-")[0] in data["non_sports_series"]
        ]

    def ack(orders):
        return {o["ticker"]: o for o in orders if (o.get("live") or {}).get("order_id")}

    def mid(o):
        return o.get("yes_mid", 101 - o["price"] - o["spread"] / 2)

    now = relevant(current)
    prior = ack(relevant(old))
    after = ack(now)
    assert set(prior) == {
        r["ticker"] for r in confirmed if r["snapshot_group"] == "original"
    }
    assert set(after) == {r["ticker"] for r in confirmed}
    for t, o in prior.items():
        assert o["live"]["order_id"] == after[t]["live"]["order_id"]
        assert o["placed"] == after[t]["placed"] and o["price"] == after[t]["price"]
    excess = 0
    excluded = 0
    ranks = {}
    for e in sorted(events):
        listed = sorted(
            (o for o in now if o["event"] == e),
            key=lambda o: (o["placed"], o["id"], o["ticker"]),
        )
        valid = [o for o in listed if 20 <= mid(o) <= 80]
        assert len({o["ticker"] for o in valid}) == len(valid)
        assert {o["ticker"] for o in valid[:5]} == {
            t for t, o in after.items() if o["event"] == e
        }
        ranks.update({o["ticker"]: i + 1 for i, o in enumerate(valid[:5])})
        excluded += len(listed) - len(valid)
        excess += max(0, len(valid) - 5)

    def quantities(items):
        rows = list(items)
        return {
            "quantity": round(sum(o["live"]["filled"] for o in rows), 6),
            "cost_cents": round(sum(o["live"]["cost"] * 100 for o in rows), 6),
            "fee_cents": round(sum(o["live"]["fees"] * 100 for o in rows), 6),
        }

    dump(
        OUT / "source_reconciliation.json",
        {
            "original_extract_sha256": hashlib.sha256(
                original.read_bytes()
            ).hexdigest(),
            "same_original_account_orders": len(prior),
            "same_original_tickers_placement_price": len(prior),
            "prior_15_before": quantities(prior.values()),
            "prior_15_now": quantities(after[t] for t in prior),
            "current_outside_band": excluded,
            "current_beyond_first_five": excess,
            "accepted_rank": ranks,
        },
    )


def score():
    orders = load(OUT / "orders.json.gz")
    tape = load(OUT / "tape.json.gz")
    rows = []
    for order in orders:
        t = order["ticker"]
        record = tape[t]
        placed = order["placed"]
        arrival = placed + 2
        end = order["polled"]
        assert record["start"] == placed - 3600 and record["end"] == end <= timestamp(
            ASOF
        )
        assert placed - 1 <= order["ack_second"] < arrival - 1
        pts = record["trades"]
        bid = D(str(order["price"]))
        assert len(pts) == len({p["id"] for p in pts})
        prior = [p for p in pts if placed - 3600 <= p["ts"] < placed]
        post = [p for p in pts if arrival < p["ts"] <= end]

        def size(group):
            return sum((D(str(p["size"])) for p in group), D(0))

        pvol = size([p for p in prior if p["block"] is False])
        yesvol = size([p for p in prior if p["block"] is False and p["side"] == "yes"])
        prior_unknown = any(
            p["block"] is None
            or (p["block"] is False and p["side"] not in ("yes", "no"))
            for p in prior
        )
        post_unknown = any(
            (
                p["block"] is None
                or (p["block"] is False and p["side"] not in ("yes", "no"))
            )
            and D(str(p["no"])) <= bid
            for p in post
        )
        flow = None if prior_unknown else pvol >= 10 and 3 * yesvol >= 2 * pvol
        opposite = [p for p in post if p["block"] is False and p["side"] == "yes"]
        strict = [p for p in opposite if D(str(p["no"])) < bid]
        equal = [p for p in opposite if D(str(p["no"])) == bid]
        marginal = [p for p in opposite if D(str(p["no"])) <= bid]

        def first_unit(group):
            cum = D(0)
            for p in group:
                cum += D(str(p["size"]))
                if cum >= 1:
                    return p
            return None

        cross = first_unit(strict)
        touched = first_unit(marginal)
        exact = first_unit(equal)
        first_log = min(order["fill_log_seconds"], default=None)
        last_log = max(order["fill_log_seconds"], default=None)
        prelog = [p for p in strict if last_log is not None and p["ts"] <= last_log]
        firstlog = [p for p in strict if first_log is not None and p["ts"] <= first_log]
        early = [
            p
            for p in pts
            if placed < p["ts"] <= arrival
            and p["block"] is False
            and p["side"] == "yes"
            and D(str(p["no"])) <= bid
        ]
        guaranteed_after_ack = [p for p in early if p["ts"] >= order["ack_second"] + 1]
        touch_prelog = [
            p for p in marginal if last_log is not None and p["ts"] <= last_log
        ]
        live = order["live"]
        filled = D(str(live["filled"]))
        cost = 100 * D(str(live["cost"]))
        fee = 100 * D(str(live["fees"]))
        terminal = live["exchange_status"] == "executed" and filled == 1
        fresh_error = [x for x in order["refresh_error_seconds"] if x >= end - 1]
        if terminal:
            read_state = "executed_from_recorded_success"
        elif fresh_error:
            read_state = "working_last_refresh_error"
        else:
            read_state = "working_success_timestamp_unrecorded"
        row = {
            "ticker": t,
            "event": order["event"],
            "event_day": order["day"],
            "group": order["snapshot_group"],
            "no_limit_cents": float(bid),
            "quoted_yes_mid": order["yes_mid"],
            "quoted_spread": order["spread"],
            "placed_utc": iso(placed),
            "ack_second_utc": iso(order["ack_second"]),
            "arrival_utc": iso(arrival),
            "poll_start_utc": iso(end),
            "minutes_from_poll_start_to_snapshot": round(
                (timestamp(ASOF) - end) / 60, 4
            ),
            "seen_public_trade_cursor_utc": iso(order["seen"]),
            "last_market_settlement_check_utc": iso(order["checked"])
            if order["checked"]
            else None,
            "broker_refresh_receipt_utc": None,
            "account_read_status": read_state,
            "exchange_order_status": live["exchange_status"],
            "actual_quantity": float(filled),
            "actual_full": terminal,
            "partial_working": 0 < filled < 1,
            "actual_cost_cents": float(cost),
            "actual_fees_cents": float(fee),
            "cost_minus_limit_times_quantity": float(cost - bid * filled),
            "settled_account_pnl_cents": float(D(str(live["pnl"])) * 100)
            if live["pnl"] is not None
            else None,
            "stored_paper_status": order["status"],
            "paper_fill_utc": iso(order["filled_at"]) if order["filled_at"] else None,
            "fill_log_updates": len(order["fill_log_seconds"]),
            "first_fill_log_second_utc": iso(first_log)
            if first_log is not None
            else None,
            "last_fill_log_second_utc": iso(last_log) if last_log is not None else None,
            "past_refresh_errors": len(order["refresh_error_seconds"]),
            "last_poll_error_recorded": bool(fresh_error),
            "prior_nonblock_contracts": float(pvol),
            "prior_yes_initiated_contracts": float(yesvol),
            "prior_tape_unknown": prior_unknown,
            "passed_frozen_filter": flow,
            "post_public_prints": len(post),
            "post_unknown_qualifying_attributes": post_unknown,
            "strict_contracts": float(size(strict)),
            "equal_price_only_contracts": float(size(equal)),
            "touch_or_through_contracts": float(size(marginal)),
            "touch_or_through_quantity_during_assumed_latency": float(size(early)),
            "touch_quantity_after_ack_upper_bound_during_latency": float(
                size(guaranteed_after_ack)
            ),
            "first_early_touch_utc": iso(early[0]["ts"]) if early else None,
            "first_early_touch_seconds_after_placement": round(
                early[0]["ts"] - placed, 6
            )
            if early
            else None,
            "touch_or_through_unit_by_last_fill_log": first_unit(touch_prelog)
            is not None
            if last_log is not None
            else None,
            "strict_full_support": True if cross else None if post_unknown else False,
            "equal_only_full_support": True
            if exact
            else None
            if post_unknown
            else False,
            "touch_or_through_full_support": True
            if touched
            else None
            if post_unknown
            else False,
            "first_strict_unit_trade_utc": iso(cross["ts"]) if cross else None,
            "first_strict_unit_trade_id": cross and cross["id"],
            "first_touch_or_through_unit_utc": iso(touched["ts"]) if touched else None,
            "strict_contracts_by_first_fill_log": float(size(firstlog))
            if first_log is not None
            else None,
            "strict_contracts_by_last_fill_log": float(size(prelog))
            if last_log is not None
            else None,
            "strict_unit_before_last_visible_fill_log": first_unit(prelog) is not None
            if last_log is not None
            else None,
            "strict_unit_may_follow_terminal_fill": bool(
                terminal
                and cross
                and last_log is not None
                and cross["ts"] > last_log + 1
            ),
        }
        rows.append(row)
    with (OUT / "orders.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    def group(g):
        cnt = lambda col: sum(r[col] is True for r in g)
        return {
            "orders": len(g),
            "events": len({r["event"] for r in g}),
            "actual_full_orders": cnt("actual_full"),
            "actual_positive_orders": sum(r["actual_quantity"] > 0 for r in g),
            "actual_partial_working": cnt("partial_working"),
            "exchange_status": Counter(r["exchange_order_status"] for r in g),
            "actual_quantity": round(sum(r["actual_quantity"] for r in g), 4),
            "actual_cost_cents": round(sum(r["actual_cost_cents"] for r in g), 4),
            "actual_fee_cents": round(sum(r["actual_fees_cents"] for r in g), 4),
            "settled_account_pnl_known": sum(
                r["settled_account_pnl_cents"] is not None for r in g
            ),
            "recorded_partial_or_full_fill_log_orders": sum(
                r["fill_log_updates"] > 0 for r in g
            ),
            "fill_log_updates": sum(r["fill_log_updates"] for r in g),
            "passed_frozen_filter": cnt("passed_frozen_filter"),
            "missing_flow": sum(r["passed_frozen_filter"] is None for r in g),
            "strict_full_support": cnt("strict_full_support"),
            "equal_only_full_support": cnt("equal_only_full_support"),
            "touch_or_through_full_support": cnt("touch_or_through_full_support"),
            "tape_missing": sum(r["strict_full_support"] is None for r in g),
            "strict_vs_recorded_full": Counter(
                f"strict_{int(r['strict_full_support'])}_full_{int(r['actual_full'])}"
                for r in g
                if r["strict_full_support"] is not None
            ),
            "touch_or_through_vs_recorded_full": Counter(
                f"touch_{int(r['touch_or_through_full_support'])}_full_{int(r['actual_full'])}"
                for r in g
                if r["touch_or_through_full_support"] is not None
            ),
            "full_orders_strict_by_last_visible_fill_log": sum(
                r["actual_full"]
                and r["strict_unit_before_last_visible_fill_log"] is True
                for r in g
            ),
            "strict_unit_may_follow_terminal_fill": cnt(
                "strict_unit_may_follow_terminal_fill"
            ),
            "cap_cost_disagreements": sum(
                abs(r["cost_minus_limit_times_quantity"]) > 0.00001 for r in g
            ),
            "working_with_final_error": cnt("last_poll_error_recorded"),
            "paper_status": Counter(r["stored_paper_status"] for r in g),
        }

    groups = {
        tag: group([r for r in rows if r["group"] == tag])
        for tag in ("original", "subsequent")
    }
    groups.update(
        all=group(rows),
        passed=group([r for r in rows if r["passed_frozen_filter"] is True]),
        failed=group([r for r in rows if r["passed_frozen_filter"] is False]),
    )
    windows = [r["minutes_from_poll_start_to_snapshot"] for r in rows]
    dump(
        OUT / "summary.json",
        {
            "asof": ASOF,
            "counts": groups,
            "poll_lag_minutes_min_max": [min(windows), max(windows)],
            "inputs": {
                n: hashlib.sha256((OUT / n).read_bytes()).hexdigest()
                for n in (
                    "inventory.json",
                    "orders.json.gz",
                    "tape.json.gz",
                    "requests.json.gz",
                )
            },
        },
    )
    print(groups["all"], groups["passed"])


if __name__ == "__main__":
    main()
