"""Offline audit of the original archived 810 resting mention paper orders."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from statistics import median

from research.edge_forward.mentions_audit_data import ASOF, OLD, ORIG, OUT, digest
from research.edge_search_120.c_public import load

D = Decimal
ZERO, ONE, HUNDRED = D(0), D(1), D(100)


def dec(x):
    return None if x is None else D(str(x))


def epoch(value):
    """Exact UTC epoch seconds for ISO API times and archived simulator numbers."""
    if isinstance(value, str) and "T" in value:
        td = datetime.fromisoformat(value) - datetime(1970, 1, 1, tzinfo=UTC)
        return D(td.days * 86400 + td.seconds) + D(td.microseconds) / 1000000
    return dec(value)


def scalar(v):
    if isinstance(v, Decimal):
        s = format(v, "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s or "0"
    return v


def unique(raw):
    hits = {}
    for t in raw:
        tid = t.get("trade_id")
        if not tid or tid in hits and hits[tid] != t:
            raise ValueError("Missing or conflicting public trade ID")
        hits[tid] = t
    return sorted(
        hits.values(), key=lambda x: (epoch(x["created_time"]), x["trade_id"])
    )


def direction(t):
    a = t.get("taker_outcome_side") or t.get("taker_side")
    return a if a in ("yes", "no") else None


def maker_fee(fees, event, when, price):
    row = fees.get(event.partition("-")[0])
    if not row or "changes" not in row or fees.get("overrides") is None:
        return None
    past = [r for r in row["changes"] if epoch(r["scheduled_ts"]) <= when]
    if row["changes"] and not past:
        return None
    if past:
        row = max(past, key=lambda x: epoch(x["scheduled_ts"]))
    kind, mult = row.get("fee_type"), dec(row.get("fee_multiplier"))
    overrides = [
        r
        for r in fees["overrides"]
        if r.get("event_ticker") == event and epoch(r["scheduled_ts"]) <= when
    ]
    if overrides:
        r = max(overrides, key=lambda x: epoch(x["scheduled_ts"]))
        kind = r.get("fee_type_override") or kind
        if r.get("fee_multiplier_override") is not None:
            mult = dec(r["fee_multiplier_override"])
    if kind == "quadratic":
        return ZERO
    if kind != "quadratic_with_maker_fees" or mult is None:
        return None
    p = price / HUNDRED
    return (
        (p + D(".0175") * mult * p * (1 - p)).quantize(
            D(".0001"), rounding=ROUND_CEILING
        )
        - p
    ) * HUNDRED


def money_if_all(xs):
    return sum(xs, ZERO) if all(x is not None for x in xs) else None


def compare_time(saved, real):
    if saved is None and real is None:
        return "neither by cutoff"
    if saved is None:
        return "whole supported, no saved fill"
    if real is None:
        return "saved fill, no whole support"
    if abs(saved - real) <= D(".000001"):
        return "same microsecond"
    return "saved earlier" if saved < real else "whole earlier"


def prior(tape, placed):
    if tape["status"] != "complete" or epoch(tape["start"]) > placed - 3600 + D(
        ".0000005"
    ):
        return None, None, None
    vol, yes = ZERO, ZERO
    for t in tape["trades"]:
        when = epoch(t["created_time"])
        if not placed - 3600 <= when < placed or t["is_block_trade"] is True:
            continue
        size = dec(t["count_fp"])
        who = direction(t)
        if size is None or size <= 0 or t["is_block_trade"] is not False or who is None:
            return None, None, None
        vol += size
        if who == "yes":
            yes += size
    return vol, yes, vol >= 10 and 3 * yes >= 2 * vol


def assess(o, tape, fees, asof, legacy_tail=()):
    side = o["side"]
    opposite = "yes" if side == "no" else "no"
    price = dec(o["price"])
    placed = epoch(o["placed"])
    arrive = placed + 2
    mark = epoch(o.get("filled_at"))
    poll = epoch(o.get("polled"))
    seen = epoch(o.get("seen"))
    known_legacy = o["status"] in ("settled", "expired")
    row = {
        k: o[k] for k in ("id", "ticker", "event", "day", "side", "cap_rank", "capped")
    }
    row.update(
        bid_cents=price,
        placed=placed,
        arrival=arrive,
        saved_status=o["status"],
        saved_fill_ts=mark,
        last_poll=poll,
        last_cursor=seen,
        saved_total=dec(o.get("size_through")),
        saved_net=dec(o["net"])
        if o.get("net") is not None
        else ZERO
        if known_legacy
        else None,
    )
    m = tape.get("market") or {}
    close = epoch(m.get("close_time"))
    end = min(close, asof) if close is not None else None
    # Extract bounds were serialized to nearest microsecond; strict print comparisons below use full precision.
    good = (
        tape.get("status") == "complete"
        and end is not None
        and epoch(tape["start"]) <= placed + D(".0000005")
        and epoch(tape["end"]) >= end - D(".000001")
    )
    st = epoch(m.get("settlement_ts"))
    yes = dec(m.get("settlement_value_dollars"))
    payout = (
        yes * 100
        if st is not None and st <= asof and yes is not None and 0 <= yes <= 1
        else None
    )
    row.update(
        coverage=tape.get("status"),
        close=close,
        censored_end=end,
        settled_asof_ts=st if st is not None and st <= asof else None,
        yes_settlement_cents=payout,
    )
    cum = touch = wrong = block = strict_by_saved = strict_by_poll = whole_fill_amt = (
        ZERO
    )
    old_first = first = full = full_id = first_id = None
    old_through_seen = ZERO
    unknown = unknown_pre_full = unknown_by_poll = False
    alloc = []
    unknown_records = 0
    for t in unique(tape["trades"]):
        ts = epoch(t["created_time"])
        p0 = dec(t[side + "_price_dollars"])
        p = p0 * 100 if p0 is not None else None
        size = dec(t["count_fp"])
        who = direction(t)
        if not placed < ts or end is None or ts > end:
            continue
        # Replicate legacy float-to-nearest-cent any-side rule at its saved cursor.
        if (
            p is not None
            and size is not None
            and round(float(p0) * 100) < int(price)
            and seen is not None
            and ts <= seen
        ):
            old_through_seen += size
            if old_first is None:
                old_first = ts
        if not arrive < ts < end:
            continue
        if p is not None and p > price:
            continue
        if t["is_block_trade"] is True:
            if p is not None and p < price and size is not None:
                block += size
            continue
        if who == side:
            if p is not None and p < price and size is not None:
                wrong += size
            continue
        if p == price:
            if t["is_block_trade"] is False and who == opposite and size is not None:
                touch += size
            continue
        if (
            p is None
            or size is None
            or size <= 0
            or who != opposite
            or t["is_block_trade"] is not False
        ):
            unknown = True
            unknown_records += 1
            if full is None:
                unknown_pre_full = True
            if poll and ts < poll:
                unknown_by_poll = True
            continue
        if first is None:
            first = ts
            first_id = t["trade_id"]
        if mark is not None and ts <= mark + D(".0000005"):
            strict_by_saved += size
        if poll is not None and ts < poll:
            strict_by_poll += size
        if cum < 1:
            qty = min(1 - cum, size)
            alloc.append(
                {
                    "id": o["id"],
                    "trade_id": t["trade_id"],
                    "time": ts,
                    "raw_lots": size,
                    "allocated_lots": qty,
                    "side": side,
                    "trade_side": who,
                    "price_cents": p,
                }
            )
            if cum + size >= 1:
                full = ts
                full_id = t["trade_id"]
                whole_fill_amt = qty
        cum += size
    post_close_size = ZERO
    for t in unique(legacy_tail):
        ts = epoch(t["created_time"])
        if end is None or seen is None or not end < ts <= seen:
            continue
        if round(100 * float(t[side + "_price_dollars"])) < price:
            post_close_size += dec(t["count_fp"])
            if old_first is None:
                old_first = ts
    supported = (
        True if good and full is not None else False if good and not unknown else None
    )
    fee = (
        maker_fee(fees, o["event"], full, price)
        if supported and not unknown_pre_full
        else None
    )
    charged = price + fee if fee is not None else None
    settled_payout = (
        (payout if side == "yes" else HUNDRED - payout) if payout is not None else None
    )
    if supported:
        status = (
            "supported awaiting settlement"
            if settled_payout is None
            else "fee or time unverified"
            if charged is None
            else "supported and settled"
        )
        net = (
            settled_payout - charged
            if settled_payout is not None and charged is not None
            else None
        )
    elif supported is False:
        status = "expired unfilled" if close <= asof else "working at cutoff"
        net = ZERO if status == "expired unfilled" else None
    else:
        status = "missing evidence"
        net = None
    vol, y, passed = prior(tape, placed) if o["capped"] else (None, None, None)
    row.update(
        status=status,
        supported_by_cutoff=supported,
        first_strict_ts=first,
        first_strict_id=first_id,
        supported_ts=full,
        support_id=full_id,
        strict_lots=cum if good else None,
        strict_lots_by_saved_fill=strict_by_saved
        if mark is not None and good
        else None,
        opposite_at_bid_lots=touch if good else None,
        same_aggressor_through_lots=wrong if good else None,
        block_through_lots=block if good else None,
        provenance_unknown_records=unknown_records,
        earlier_time_uncertain=unknown_pre_full,
        fill_print_allocation=whole_fill_amt if full else None,
        number_allocated_prints=len(alloc),
        legacy_replayed_first=old_first,
        legacy_in_window_through_lots=old_through_seen if good else None,
        legacy_post_close_through_lots=post_close_size if good else None,
        legacy_replayed_size_at_cursor=old_through_seen + post_close_size
        if good
        else None,
        legacy_size_gap_at_cursor=old_through_seen
        + post_close_size
        - row["saved_total"]
        if good and row["saved_total"] is not None
        else None,
        timing_comparison=compare_time(mark, full) if good else "missing",
        whole_minus_saved_seconds=full - mark
        if mark is not None and full is not None
        else None,
        whole_entry_debit_cents=charged,
        whole_fee_cents=fee,
        whole_payout_cents=settled_payout if supported else ZERO if net == 0 else None,
        whole_net=net,
        change_cents=net - row["saved_net"]
        if net is not None and row["saved_net"] is not None
        else None,
        capped_prior_lots=vol,
        capped_prior_yes_lots=y,
        capped_pass=passed,
        candidate_net=net
        if side == "no" and passed
        else ZERO
        if side == "no" and passed is False
        else None,
    )
    lv = o.get("live") or {}
    live_qty = dec(lv.get("filled"))
    poll_good = bool(good and poll is not None and poll >= placed and poll <= asof)
    proxy = (
        True
        if poll_good and strict_by_poll >= 1
        else False
        if poll_good and not unknown_by_poll
        else None
    )
    row.update(
        actual_accepted=bool(lv),
        actual_status=lv.get("exchange_status"),
        actual_quantity=live_qty,
        actual_order_count=lv.get("count"),
        actual_cost_cents=dec(lv["cost"]) * 100 if lv.get("cost") is not None else None,
        actual_fees_cents=dec(lv["fees"]) * 100 if lv.get("fees") is not None else None,
        actual_pnl=lv.get("pnl"),
        strict_by_last_poll_lots=strict_by_poll if lv and poll_good else None,
        strict_one_by_last_poll=proxy if lv else None,
    )
    row["actual_cost_minus_bid_times_filled_cents"] = (
        row["actual_cost_cents"] - price * live_qty
        if row["actual_cost_cents"] is not None and live_qty is not None
        else None
    )
    return row, alloc


def csv_save(path, rows):
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        w.writerows([{k: scalar(v) for k, v in r.items()} for r in rows])


def describe(rows):
    known = [r for r in rows if r["whole_net"] is not None]
    comparable = [r for r in known if r["saved_net"] is not None]
    return {
        "orders": len(rows),
        "status": Counter(r["status"] for r in rows),
        "timing": Counter(r["timing_comparison"] for r in rows),
        "saved_known": sum(r["saved_net"] is not None for r in rows),
        "whole_known": len(known),
        "comparable": len(comparable),
        "saved_all_known_sum_cents": sum(
            (r["saved_net"] for r in rows if r["saved_net"] is not None), ZERO
        ),
        "whole_all_known_sum_cents": sum((r["whole_net"] for r in known), ZERO),
        "comparable_change_cents": sum((r["change_cents"] for r in comparable), ZERO),
        "changed_cash_orders": sum(r["change_cents"] != 0 for r in comparable),
        "originally_credited_settled_removed": sum(
            r["saved_status"] == "settled" and r["status"] == "expired unfilled"
            for r in rows
        ),
        "original_expirations_supported": sum(
            r["saved_status"] == "expired" and r["supported_by_cutoff"] is True
            for r in rows
        ),
    }


def events(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["event"]].append(r)
    evs = []
    for event, group in sorted(groups.items()):
        e = {"event": event, "day": group[0]["day"], "terms": len(group) // 2}
        for name, part in (("all", group), ("cap", [r for r in group if r["capped"]])):
            e[name + "_terms"] = len(part) // 2
            for side in ("no", "yes"):
                sr = [r for r in part if r["side"] == side]
                for src in ("saved_net", "whole_net"):
                    e[f"{name}_{side}_{src}"] = (
                        money_if_all([r[src] for r in sr]) if sr else None
                    )
                e[f"{name}_{side}_supported"] = sum(
                    r["supported_by_cutoff"] is True for r in sr
                )
            e[name + "_whole_combined"] = money_if_all(
                [e[name + "_no_whole_net"], e[name + "_yes_whole_net"]]
            )
        no = [r for r in group if r["capped"] and r["side"] == "no"]
        e["cap_candidate_net"] = (
            money_if_all([r["candidate_net"] for r in no]) if no else None
        )
        e["cap_paired_improvement"] = (
            e["cap_candidate_net"] - e["cap_no_whole_net"]
            if e["cap_no_whole_net"] is not None and e["cap_candidate_net"] is not None
            else None
        )
        evs.append(e)
    return evs


def pair_attribution(rows):
    terms = defaultdict(list)
    for r in rows:
        terms[r["ticker"]].append(r)
    groups = {}
    for legs in terms.values():
        assert sorted(r["side"] for r in legs) == ["no", "yes"]
        if any(r["whole_net"] is None for r in legs):
            continue
        flag = (
            " and ".join(sorted(r["side"] for r in legs if r["supported_by_cutoff"]))
            or "neither"
        )
        group = groups.setdefault(
            flag,
            {
                "terms": 0,
                "entry_cents": ZERO,
                "settlement_cents": ZERO,
                "net_cents": ZERO,
            },
        )
        group["terms"] += 1
        group["entry_cents"] += sum(r["whole_entry_debit_cents"] or ZERO for r in legs)
        group["settlement_cents"] += sum(r["whole_payout_cents"] or ZERO for r in legs)
        group["net_cents"] += sum(r["whole_net"] for r in legs)
    return groups


def main(verify_raw=False):
    from research.edge_forward.mentions_audit_verify import verify

    hashes = load(OUT / "input_sha256.json")
    hashes.update(load(OUT / "legacy-tail-sha256.json"))
    assert all(digest(OUT / name) == h for name, h in hashes.items())
    orders = load(OUT / "orders.json.gz")
    tapes = load(OUT / "tape.json.gz")
    fees = load(OUT / "fees.json")
    tails = load(OUT / "legacy-tails.json.gz")
    rows = []
    alloc = []
    for o in orders:
        r, a = assess(
            o,
            tapes[o["ticker"]],
            fees,
            epoch(ASOF),
            tails["tails"].get(o["ticker"], {}).get("trades", []),
        )
        rows.append(r)
        alloc.extend(a)
    evs = events(rows)
    closed = [e for e in evs if e["cap_whole_combined"] is not None]
    bycap = {o["ticker"]: o for o in rows if o["capped"] and o["side"] == "no"}
    oldterms = list(csv.DictReader((ORIG / "mention-terms.csv").open()))
    assert (
        set(bycap) == {t["ticker"] for t in oldterms}
        and len(oldterms) == len(bycap) == 142
    )
    for t in oldterms:
        r = bycap[t["ticker"]]
        assert (
            r["capped_pass"] == (t["passed"] == "True")
            and r["capped_prior_lots"] == dec(t["prior_volume"])
            and r["capped_prior_yes_lots"] == dec(t["prior_yes_volume"])
        )
    common = {e["event"]: e for e in closed}
    original = list(csv.DictReader((ORIG / "events.csv").open()))
    assert set(common) == {
        e["event"]
        for e in original
        if e["hypothesis"] == "Mentions flow"
        and e["paired_complete"] == "True"
        and e["mirror_net"]
    }
    for e in original:
        if e["hypothesis"] == "Mentions flow" and e["event"] in common:
            r = common[e["event"]]
            for a, b in (
                ("control_net", "cap_no_whole_net"),
                ("mirror_net", "cap_yes_whole_net"),
                ("candidate_net", "cap_candidate_net"),
            ):
                assert dec(e[a]) == r[b], (e["event"], a, e[a], r[b])
    by_key = {(r["ticker"], r["side"]): r for r in rows}
    old_flags = list(
        csv.DictReader((OLD / "mention_spread_audit/quantity-flags.csv").open())
    )
    for f in old_flags:
        r = by_key[f["ticker"], "no" if f["rule"] == "mention_no" else "yes"]
        assert (
            r["strict_lots"] == dec(f["opposite_aggressor_through_lots"])
            and r["supported_by_cutoff"] is False
        )
    cap_totals = {
        k: sum(e[k] for e in closed)
        for k in (
            "cap_terms",
            "cap_no_whole_net",
            "cap_yes_whole_net",
            "cap_whole_combined",
            "cap_candidate_net",
            "cap_paired_improvement",
            "cap_no_saved_net",
            "cap_yes_saved_net",
            "cap_no_supported",
            "cap_yes_supported",
        )
    }
    accepted = [r for r in rows if r["actual_accepted"]]
    precision = [
        abs(r["legacy_size_gap_at_cursor"])
        for r in rows
        if r["legacy_size_gap_at_cursor"] is not None
    ]
    source_checks = verify(rows, orders, tapes, alloc, tails, verify_raw)
    summary = {
        "asof": ASOF,
        "portfolio": describe(rows),
        "all_complete_events": sum(e["all_whole_combined"] is not None for e in evs),
        "all_completed_pair_attribution": pair_attribution(rows),
        "by_side": {
            s: describe([r for r in rows if r["side"] == s]) for s in ("yes", "no")
        },
        "cap_complete_events": len(closed),
        "cap_complete_totals": cap_totals,
        "cap_complete_events_control_by_event_verified": len(common),
        "original_flow_term_checks": len(oldterms),
        "prior_quantity_flags_verified": len(old_flags),
        "actual_accepted": len(accepted),
        "actual_cross_tab": Counter(
            f"accepted {r['actual_quantity']} lots; supported {r['strict_one_by_last_poll']}"
            for r in accepted
        ),
        "actual_cost_cents": sum(r["actual_cost_cents"] for r in accepted),
        "actual_fee_cents": sum(r["actual_fees_cents"] for r in accepted),
        "legacy_size_matches_within_1e-7_at_saved_cursor": sum(
            v <= D(".0000001") for v in precision
        ),
        "legacy_size_mismatches_over_1e-7": sum(v > D(".0000001") for v in precision),
        "legacy_post_close_increment_orders": sum(
            r["legacy_post_close_through_lots"] > 0 for r in rows
        ),
        "legacy_post_close_increment_lots": sum(
            r["legacy_post_close_through_lots"] for r in rows
        ),
        "legacy_first_timestamp_matches": sum(
            compare_time(r["saved_fill_ts"], r["legacy_replayed_first"])
            in ("same microsecond", "neither by cutoff")
            for r in rows
        ),
        "nonzero_unknown_provenance_orders": sum(
            r["provenance_unknown_records"] > 0 for r in rows
        ),
        "known_supported_fee_values_cents": sorted(
            {r["whole_fee_cents"] for r in rows if r["whole_fee_cents"] is not None}
        ),
        "supported_missing_dated_fee": sum(
            r["supported_by_cutoff"] is True and r["whole_fee_cents"] is None
            for r in rows
        ),
        "retimed_saved_earlier_median_seconds": median(
            [
                r["whole_minus_saved_seconds"]
                for r in rows
                if r["timing_comparison"] == "saved earlier"
            ]
        ),
        "source_verification": source_checks,
    }
    csv_save(OUT / "order-ledger.csv", rows)
    csv_save(OUT / "events.csv", evs)
    csv_save(OUT / "supporting-prints.csv", alloc)
    (OUT / "summary.json").write_text(
        json.dumps(summary, sort_keys=True, default=scalar, indent=2) + "\n"
    )
    print(
        json.dumps(
            {
                k: v
                for k, v in summary.items()
                if k not in ("by_side", "source_verification")
            },
            default=scalar,
            indent=2,
        )
    )
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify-raw", action="store_true")
    a = p.parse_args()
    main(a.verify_raw)
