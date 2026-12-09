"""Offline confusion tables for completed historical resting orders, with censored evidence separate."""

from __future__ import annotations
import csv
import statistics
from decimal import Decimal
from research.edge_discovery.rules import fee
from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.wcbb_execution_inventory import OUT, sha
from research.edge_search_120.wcbb_execution_market import EXPECTED


def indicators(data, side, limit, start, end):
    result = {
        "window_trade_count": 0,
        "opposite_aggressor_count": 0,
        "sub_one_opposite_prints": 0,
        "blocks": 0,
        "unknown_strict_fields": 0,
        "unknown_touch_fields": 0,
        "strict_trades": 0,
        "touch_trades": 0,
        "strict_volume": Decimal(0),
        "touch_volume": Decimal(0),
        "first_strict": None,
        "first_touch": None,
    }
    for ident, created, taker, block, yes, no, qty in data:
        t = stamp(created)
        if not start < t < end:
            continue
        result["window_trade_count"] += 1
        if block is True:
            result["blocks"] += 1
            continue
        if taker == side:
            continue
        opposite = "yes" if side == "no" else "no"
        is_opposite = taker == opposite
        px = no if side == "no" else yes
        price = Decimal(px) * 100 if px is not None else None
        volume = Decimal(qty) if qty is not None else None
        if volume is not None and volume < 1:
            result["sub_one_opposite_prints"] += int(is_opposite)
            continue
        result["opposite_aggressor_count"] += int(
            is_opposite and block is False and qty is not None
        )
        if price is not None and price > limit:
            continue
        uncertain = (
            not is_opposite or block is not False or price is None or volume is None
        )
        if uncertain:
            result["unknown_strict_fields"] += int(price is None or price < limit)
            result["unknown_touch_fields"] += 1
            continue
        tag = "strict" if price < limit else "touch"
        result[tag + "_trades"] += 1
        result[tag + "_volume"] += volume
        k = "first_" + tag
        result[k] = t if result[k] is None else min(result[k], t)
    for tag in ("strict", "touch"):
        result[tag + "_volume"] = float(result[tag + "_volume"])
    result["strict_prediction"] = (
        True
        if result["strict_trades"]
        else None
        if result["unknown_strict_fields"]
        else False
    )
    result["touch_or_strict_prediction"] = (
        True
        if result["strict_trades"] or result["touch_trades"]
        else None
        if result["unknown_touch_fields"]
        else False
    )
    result["full_lot_strict_volume"] = result["strict_volume"] >= 3
    return result


def matrix(g, key):
    m = {"TP": 0, "FP": 0, "FN": 0, "TN": 0, "missing": 0}
    for r in g:
        pred = r.get(key)
        if pred is None:
            m["missing"] += 1
            continue
        actual = r["filled_qty"] > 0
        cell = ("TP" if actual else "FP") if pred else ("FN" if actual else "TN")
        m[cell] += 1

    def div(n, d):
        return n / d if d else None

    m.update(
        sensitivity=div(m["TP"], m["TP"] + m["FN"]),
        specificity=div(m["TN"], m["TN"] + m["FP"]),
        ppv=div(m["TP"], m["TP"] + m["FP"]),
        npv=div(m["TN"], m["TN"] + m["FN"]),
    )
    return m


def run():
    if sha(OUT / "orders.json.gz") != EXPECTED:
        raise ValueError("order sample changed")
    rows = load(OUT / "orders.json.gz")
    inp = load(OUT / "public_inputs.json.gz")
    data = inp["data"]
    fees = inp["fees"]
    if inp["selection_sha256"] != EXPECTED:
        raise ValueError("sample does not match tape file")
    output = []
    for r in rows:
        base = {
            k: r[k]
            for k in (
                "id",
                "date",
                "event",
                "ticker",
                "side",
                "limit",
                "ask_when_placed",
                "acknowledged",
                "disposition",
                "loop",
                "ack_row_time",
                "local_order_time",
                "early_cancel_flag",
                "early_cancel_row_time",
                "requested_qty",
                "filled_qty",
                "acked_fill_qty",
                "queue_first",
                "queue_last",
                "cost_dollars",
                "fee_dollars",
                "filled_price_cents",
                "filled_fee_cents",
                "payout_cents",
                "actual_pnl_dollars",
            )
        }
        base["actual_one_contract_net_cents"] = (
            round(
                r["payout_cents"] - r["filled_price_cents"] - r["filled_fee_cents"], 6
            )
            if r["filled_qty"]
            else 0.0
        )
        if not r["acknowledged"]:
            base.update(evidence_status="exchange_rejected", source_complete=None)
            output.append(base)
            continue
        s = data[r["ticker"]]
        end = s["upper_bound_end"]
        base["source_complete"] = s["tape_complete"]
        late_cancel = r["early_cancel_flag"] and r["early_cancel_row_time"] is None
        base.update(
            market_close_utc=s["market"]["close_time"],
            expiry=end,
            tape_unique_trades=len(s["tape"]),
            early_cancellation_time_unknown=late_cancel,
            first_live_fill_poll=min(
                r.get("local_actual_fill_poll_times", []), default=None
            ),
            evidence_status="verified_ack_window"
            if r["ack_row_time"] is not None
            else "missing_ack_time",
        )
        if late_cancel:
            base["evidence_status"] = "early_cancellation_time_missing"
        for tag, start in (
            ("loop", r["loop"] + 2),
            ("ack", r["ack_row_time"] + 3 if r["ack_row_time"] is not None else None),
        ):
            if start is None or late_cancel or not s["tape_complete"]:
                continue
            if start < s["earliest_mapped_arrival"] or start >= end:
                raise ValueError("unobserved window")
            proxy = indicators(s["tape"], r["side"], r["limit"], start, end)
            base.update({tag + "_" + k: v for k, v in proxy.items()})
            base[tag + "_arrival"] = start
            base[tag + "_lag_loop_seconds"] = round(start - r["loop"], 6)
            if proxy["first_strict"] is not None:
                base[tag + "_seconds_to_first_strict"] = round(
                    proxy["first_strict"] - start, 6
                )
            poll = base["first_live_fill_poll"]
            if poll is not None:
                same_lot = [
                    stamp(z[1])
                    for z in s["tape"]
                    if start < stamp(z[1]) < poll + 1
                    and z[2] == ("yes" if r["side"] == "no" else "no")
                    and z[3] is False
                    and z[5 if r["side"] == "no" else 4] is not None
                    and Decimal(z[5 if r["side"] == "no" else 4]) * 100
                    == Decimal(r["limit"])
                    and Decimal(z[6]) == Decimal(str(r["filled_qty"]))
                ]
                base[tag + "_same_size_price_prints_before_fill_poll"] = len(same_lot)
                base[tag + "_last_same_size_price_print_before_fill_poll"] = max(
                    same_lot, default=None
                )
                base[tag + "_strict_earlier_than_first_fill_poll"] = (
                    proxy["first_strict"] is not None
                    and proxy["first_strict"] < poll + 1
                )
                both = [
                    v
                    for v in (proxy["first_strict"], proxy["first_touch"])
                    if v is not None
                ]
                base[tag + "_strict_or_touch_earlier_than_first_fill_poll"] = (
                    bool(both) and min(both) < poll + 1
                )
                base[tag + "_first_strict_relative_to_fill_poll_s"] = (
                    round(proxy["first_strict"] - poll, 6)
                    if proxy["first_strict"] is not None
                    else None
                )
        market = s["market"]
        waived = market.get("fee_waiver_expiration_time")
        base["scheduled_maker_fee_cents"] = (
            0
            if waived and r["loop"] < stamp(waived)
            else fee(fees, r["event"], r["loop"], r["limit"], True)
        )
        output.append(base)
    columns = list(dict.fromkeys(k for r in output for k in r))
    with (OUT / "event_ledger.csv").open("w", newline="") as out:
        w = csv.DictWriter(out, fieldnames=columns)
        w.writeheader()
        w.writerows(output)
    save(OUT / "event_ledger.json.gz", output)
    accepted = [r for r in output if r["acknowledged"]]
    timed = [r for r in accepted if r["ack_row_time"] is not None]
    early = [r for r in accepted if r["ack_row_time"] is None]
    metrics = {}
    for label, group, tag in (
        ("primary_ack", timed, "ack"),
        ("missing_ack_loop_sensitivity", early, "loop"),
        ("all_accepted_loop_sensitivity", accepted, "loop"),
        ("timed_same_orders_loop_sensitivity", timed, "loop"),
    ):
        metrics[label] = {
            "orders": len(group),
            "actual_positive": sum(r["filled_qty"] > 0 for r in group),
            "through": matrix(group, tag + "_strict_prediction"),
            "through_or_touch": matrix(group, tag + "_touch_or_strict_prediction"),
            "three_contracts_through": matrix(group, tag + "_full_lot_strict_volume"),
            "through_before_or_during_first_actual_fill_poll": sum(
                r.get(tag + "_strict_earlier_than_first_fill_poll", False)
                for r in group
            ),
            "through_or_touch_before_or_during_first_actual_fill_poll": sum(
                r.get(tag + "_strict_or_touch_earlier_than_first_fill_poll", False)
                for r in group
            ),
            "available_actual_fill_polls": sum(
                r.get("first_live_fill_poll") is not None for r in group
            ),
            "opposite_aggressor_observed": sum(
                r.get(tag + "_opposite_aggressor_count", 0) for r in group
            ),
            "ambiguous_tape_fields": sum(
                r.get(tag + "_unknown_touch_fields", 0) for r in group
            ),
            "block_prints": sum(r.get(tag + "_blocks", 0) for r in group),
        }
    metrics["cohort"] = {
        "signal_count": len(output),
        "acknowledged_count": len(accepted),
        "actual_total_filled_contracts": sum(r["filled_qty"] for r in accepted),
        "actual_filled_order_count": sum(r["filled_qty"] > 0 for r in accepted),
        "actual_cost_dollars": round(sum(r["cost_dollars"] for r in accepted), 6),
        "actual_fees_dollars": round(sum(r["fee_dollars"] for r in accepted), 6),
        "actual_net_dollars": round(sum(r["actual_pnl_dollars"] for r in accepted), 6),
        "actual_net_one_contract_basis_cents": round(
            sum(r["actual_one_contract_net_cents"] for r in output), 6
        ),
        "actual_signal_dates": len({r["date"] for r in output}),
        "accepted_dates": len({r["date"] for r in accepted}),
        "primary_dates": len({r["date"] for r in timed}),
        "actual_fill_at_ack": sum(r["acked_fill_qty"] > 0 for r in accepted),
        "explicit_early_cancel_flags": sum(r["early_cancel_flag"] for r in accepted),
        "public_unique_trades": sum(len(x["tape"]) for x in data.values()),
        "trade_windows_with_public_tape": sum(
            s["tape_complete"] for s in data.values()
        ),
        "queue_initial_zero": sum(r["queue_first"] == 0 for r in accepted),
        "queue_initial_positive": sum((r["queue_first"] or 0) > 0 for r in accepted),
    }
    tf = [r for r in timed if r["filled_qty"]]
    wave = [
        r["ack_seconds_to_first_strict"]
        for r in tf
        if r.get("ack_seconds_to_first_strict") is not None
    ]
    lag = [r["ack_lag_loop_seconds"] for r in timed]
    metrics["timing"] = {
        "first_strict_seconds_after_ack_arrival_min_median_max": [
            min(wave),
            statistics.median(wave),
            max(wave),
        ],
        "first_strict_within_first_minute": sum(s < 60 for s in wave),
        "modeled_arrival_minus_loop_seconds_min_median_max": [
            min(lag),
            statistics.median(lag),
            max(lag),
        ],
        "first_strict_after_actual_fill_poll_seconds": sorted(
            r["ack_first_strict_relative_to_fill_poll_s"]
            for r in tf
            if r["ack_first_strict_relative_to_fill_poll_s"] >= 1
        ),
        "timed_fills_with_matching_public_lot_at_limit_before_poll": sum(
            r["ack_same_size_price_prints_before_fill_poll"] > 0 for r in tf
        ),
    }
    save(OUT / "summary.json", metrics)
    print(metrics)


if __name__ == "__main__":
    run()
