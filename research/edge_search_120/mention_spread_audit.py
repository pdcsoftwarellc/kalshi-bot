"""Independently attribute original unfiltered mention NO bids and YES mirrors."""

import argparse
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from decimal import ROUND_CEILING, Decimal

import numpy as np

from research.edge_discovery.inventory import ROOT, SNAP
from research.edge_search_120.b_common import sha
from research.edge_search_120.c_public import dump, load
from research.edge_search_120.mention_spread_exit import ORIG, OUT, csv_rows, csv_write

D = Decimal
ASOF = datetime.fromisoformat("2026-12-07T23:46:17+00:00").timestamp()
Z = D("0")


def raw_orders():
    src = SNAP / "paper/mentions.json"
    obj = load(src)
    accepted = set(obj["non_sports_series"])
    pairs = defaultdict(list)
    mirrors = defaultdict(list)
    for o in obj["orders"]:
        if o["rule"] == "mention_mirror":
            mirrors[o["ticker"]].append(o)
    for o in sorted(obj["orders"], key=lambda x: (x["placed"], x["id"], x["ticker"])):
        if (
            o["rule"] != "mention_no"
            or o["family"] == "sports broadcasts"
            or o["ticker"].partition("-")[0] not in accepted
            or o["placed"] > ASOF
        ):
            continue
        group = pairs[o["event"]]
        if len(group) >= 5 or any(x["no"]["ticker"] == o["ticker"] for x in group):
            continue
        mid = o.get("yes_mid", 101 - o["price"] - o["spread"] / 2)
        if not 20 <= mid <= 80:
            continue
        match = mirrors[o["ticker"]]
        assert len(match) == 1

        def compact(z):
            live = z.get("live") or {}
            return {
                k: z.get(k)
                for k in (
                    "id",
                    "rule",
                    "side",
                    "price",
                    "event",
                    "ticker",
                    "placed",
                    "spread",
                    "filled_at",
                    "size_through",
                    "status",
                    "payout",
                    "net",
                    "polled",
                )
            } | {
                "exchange_order_acknowledged": bool(live.get("order_id")),
                "exchange_final": "pnl" in live,
                "exchange_filled": live.get("filled"),
                "exchange_fees": live.get("fees"),
                "exchange_cost": live.get("cost"),
            }

        group.append(
            {
                "mid": mid,
                "rank": len(group) + 1,
                "no": compact(o),
                "yes": compact(match[0]),
            }
        )
    return {e: g for e, g in pairs.items() if g}, sha(src)


def verify_raw():
    inv = load(ORIG / "inventory.json")
    data = load(ORIG / "public-inputs.json.gz")
    assert sha(ORIG / "inventory.json") == data["inventory_sha256"]
    owned, checksum = raw_orders()
    assert {e: [o["no"]["ticker"] for o in g] for e, g in owned.items()} == {
        e: [o["ticker"] for o in g] for e, g in inv["mentions"].items()
    }
    reqs = load(ORIG / "requests.json")
    requests = defaultdict(list)
    for key, r in reqs.items():
        if r["path"] in ("/markets/trades", "/historical/trades"):
            requests[r["params"]["ticker"]].append((key, r))
    nparsed = 0
    seen = set()
    items = 0
    raw_credentials = Counter()
    for e, group in inv["mentions"].items():
        for o in group:
            t = o["ticker"]
            v = data["mentions"][e][t]
            lo = o["placed"] - 3600
            hi = min(
                ASOF, datetime.fromisoformat(v["market"]["close_time"]).timestamp()
            )
            records = {}
            cursor_steps = {}
            for key, r in requests[t]:
                source = ROOT / "data/raw/edge-public-2026-12-07" / (key + ".json")
                assert sha(source) == r["sha256"]
                raw = load(source)
                items += 1
                cursor_steps[r["params"].get("cursor", "")] = raw["cursor"] or ""
                assert r["params"]["min_ts"] <= lo and r["params"]["max_ts"] >= hi
                for x in raw["trades"]:
                    tm = datetime.fromisoformat(x["created_time"]).timestamp()
                    if not lo <= tm <= hi:
                        continue
                    assert (
                        x["ticker"] == t and x["taker_outcome_side"] == x["taker_side"]
                    )
                    assert (x["taker_book_side"], x["taker_outcome_side"]) in (
                        ("bid", "yes"),
                        ("ask", "no"),
                    )
                    assert type(x["is_block_trade"]) is bool
                    raw_credentials[
                        (x["taker_book_side"], x["taker_outcome_side"])
                    ] += 1
                    z = {
                        "id": x["trade_id"],
                        "side": x["taker_outcome_side"],
                        "ts": tm,
                        "size": x["count_fp"],
                        "no": float(100 * D(x["no_price_dollars"])),
                        "yes": float(100 * D(x["yes_price_dollars"])),
                        "block": x["is_block_trade"],
                    }
                    assert z["id"] not in records or records[z["id"]] == z
                    records[z["id"]] = z
            step = cursor_steps[""]
            chain = set()
            while step:
                assert step not in chain
                chain.add(step)
                step = cursor_steps[step]
            assert chain == set(cursor_steps) - {""}
            assert (
                sorted(records.values(), key=lambda j: (j["ts"], j["id"]))
                == v["trades"]
            )
            assert not seen.intersection(records)
            seen.update(records)
            nparsed += len(records)
    dump(
        OUT / "owned-pairs.json.gz", {"snapshot_input_sha256": checksum, "pairs": owned}
    )
    dump(
        OUT / "source-audit.json",
        {
            "source": "169e1c8d",
            "requests_checked": items,
            "distinct_tape_ids": nparsed,
            "consistent_aggressor_fields": {
                str(k): v for k, v in raw_credentials.items()
            },
            "identical_to_portable_trade_rows": True,
            "owned_snapshot_sha256": checksum,
            "original_public_inputs_sha256": sha(ORIG / "public-inputs.json.gz"),
            "original_requests_sha256": sha(ORIG / "requests.json"),
            "original_inventory_sha256": sha(ORIG / "inventory.json"),
        },
    )


def maker_fee(fees, e, when, px):
    row = fees[e.partition("-")[0]]
    history = sorted(row["changes"], key=lambda v: v["scheduled_ts"])
    before = [
        v
        for v in history
        if datetime.fromisoformat(v["scheduled_ts"]).timestamp() <= when
    ]
    if history and not before:
        raise ValueError("Missing dated fee basis")
    chosen = before[-1] if before else row
    kind, mult = chosen["fee_type"], D(str(chosen["fee_multiplier"]))
    changes = sorted(
        (
            v
            for v in fees["overrides"]
            if v["event_ticker"] == e
            and datetime.fromisoformat(v["scheduled_ts"]).timestamp() <= when
        ),
        key=lambda v: v["scheduled_ts"],
    )
    if changes:
        update = changes[-1]
        if update.get("fee_type_override"):
            kind = update["fee_type_override"]
        if update.get("fee_multiplier_override") is not None:
            mult = D(str(update["fee_multiplier_override"]))
    if kind == "quadratic":
        return Z
    assert kind == "quadratic_with_maker_fees"
    return (D(".0175") * mult * px * (100 - px) / 100).quantize(
        D(".01"), rounding=ROUND_CEILING
    )


def allocate(tape, side, at, limit, end):
    remain = D(1)
    out = []
    opp = "no" if side == "yes" else "yes"
    for t in sorted(tape, key=lambda v: (v["ts"], v["id"])):
        if (
            not at < t["ts"] < end
            or t["block"] is not False
            or t["side"] != opp
            or D(str(t[side])) >= limit
        ):
            continue
        quantity = min(remain, D(t["size"]))
        assert quantity > 0
        remain -= quantity
        out.append(
            {
                "trade_id": t["id"],
                "trade_ts": t["ts"],
                "aggressor": t["side"],
                "through_px": t[side],
                "print_qty": t["size"],
                "allocated_qty": str(quantity),
            }
        )
        if remain == 0:
            break
    return out, remain == 0


def value_cents(v, settled):
    if v is None or not settled or datetime.fromisoformat(settled).timestamp() > ASOF:
        return None
    x = 100 * D(v)
    assert 0 <= x <= 100
    return x


def leg(e, source, side, market, tape, fees):
    r = source[side]
    at = r["placed"] + 2
    limit = D(str(r["price"]))
    close = datetime.fromisoformat(market["close_time"]).timestamp()
    proof, filled = allocate(tape, side, at, limit, min(ASOF, close))
    y = value_cents(market["settlement_value_dollars"], market["settlement_ts"])
    result = {
        "bid": int(limit),
        "arrival": at,
        "filled": filled,
        "print_count": len(proof),
        "completion_trade": proof[-1]["trade_id"] if filled else None,
        "completion_ts": proof[-1]["trade_ts"] if filled else None,
        "fee": None,
        "cost": None,
        "payout": None,
        "net": None,
        "status": "resting at cutoff",
    }
    if filled:
        f = maker_fee(fees, e, proof[-1]["trade_ts"], limit)
        paid = limit + f
        payout = (y if side == "yes" else 100 - y) if y is not None else None
        result.update(
            fee=float(f),
            cost=float(paid),
            payout=float(payout) if payout is not None else None,
            net=float(payout - paid) if payout is not None else None,
            status="filled/graded" if payout is not None else "fill awaiting grade",
        )
    elif close <= ASOF:
        result.update(status="observed miss", fee=0, cost=0, payout=0, net=0)
    return result, proof


def prepare():
    p = load(ORIG / "public-inputs.json.gz")
    owned = load(OUT / "owned-pairs.json.gz")["pairs"]
    fees = p["fees"]
    original = {r["ticker"]: r for r in csv_rows(ORIG / "mention-terms.csv")}
    original_events = {
        r["event"]: r
        for r in csv_rows(ORIG / "events.csv")
        if r["hypothesis"] == "Mentions flow"
    }
    events = []
    terms = []
    proofs = []
    all_consumed = set()
    for e, orders in sorted(owned.items()):
        factors = []
        orig = original_events[e]
        for o in orders:
            nt = o["no"]
            yt = o["yes"]
            ticker = nt["ticker"]
            v = p["mentions"][e][ticker]
            m = v["market"]
            old = original[ticker]
            assert (
                nt["side"] == "no"
                and yt["side"] == "yes"
                and nt["ticker"] == yt["ticker"]
                and nt["event"] == yt["event"] == e
            )
            assert (
                nt["price"] + yt["price"] == 102 - nt["spread"]
                and nt["spread"] == yt["spread"]
            )
            assert (
                (yt["price"] - 1 + 101 - nt["price"]) / 2
                == o["mid"]
                == float(old["mid"])
            )
            assert 20 <= o["mid"] <= 80 and o["rank"] == int(old["placement_rank"])
            assert (
                float(old["placed"]) == nt["placed"]
                and float(old["mirror_placed"]) == yt["placed"]
            )
            row = {
                "event": e,
                "ticker": ticker,
                "date": orig["date"],
                "split": orig["split"],
                "rank": o["rank"],
                "signal_spread": nt["spread"],
                "quoted_gross_gap": 100 - nt["price"] - yt["price"],
                "yes_settlement_cents": float(y)
                if (y := value_cents(m["settlement_value_dollars"], m["settlement_ts"]))
                is not None
                else None,
                "market_closed_at": m["close_time"],
                "settled_at": m["settlement_ts"],
                "no_order_id": nt["id"],
                "yes_order_id": yt["id"],
                "no_placed": nt["placed"],
                "yes_placed": yt["placed"],
                "no_live": nt["exchange_order_acknowledged"],
                "yes_live": yt["exchange_order_acknowledged"],
                "no_live_filled": nt["exchange_filled"],
                "no_live_fees": nt["exchange_fees"],
                "no_live_cost": nt["exchange_cost"],
                "no_live_final": nt["exchange_final"],
                "recorded_no_status": nt["status"],
                "recorded_yes_status": yt["status"],
                "recorded_no_paper_net": nt["net"],
                "recorded_yes_paper_net": yt["net"],
            }
            for side, role in (("no", "control"), ("yes", "mirror")):
                outcome, used = leg(e, o, side, m, v["trades"], fees)
                row.update({side + "_" + k: val for k, val in outcome.items()})
                early = o[side].get("filled_at")
                row[side + "_recorded_paper_fill_utc_epoch"] = early
                if early is not None and outcome["completion_ts"] is not None:
                    row[side + "_strict_minus_recorded_fill_seconds"] = (
                        outcome["completion_ts"] - early
                    )
                    if early < outcome["completion_ts"]:
                        raw_at_paper = [
                            t
                            for t in v["trades"]
                            if t["ts"] == early
                            and t["block"] is False
                            and t["side"] != side
                            and t[side] < o[side]["price"]
                        ]
                        row[side + "_paper_time_has_opposite_through"] = bool(
                            raw_at_paper
                        )
                benchmark = old[side + "_print_id"] or None
                assert outcome["completion_trade"] == benchmark and outcome[
                    "arrival"
                ] == float(old[side + "_arrival"])
                for key in ("cost", "payout", "net"):
                    published = old[role + "_" + key]
                    assert outcome[key] == (float(published) if published else None)
                if side == "no" and nt["exchange_order_acknowledged"]:
                    _, last = allocate(
                        v["trades"],
                        "no",
                        nt["placed"] + 2,
                        D(str(nt["price"])),
                        min(
                            nt["polled"],
                            ASOF,
                            datetime.fromisoformat(m["close_time"]).timestamp(),
                        ),
                    )
                    row["no_proxy_by_real_check"] = last
                    assert last == (old["actual_proxy_by_check"] == "True")
                for part in used:
                    assert part["trade_id"] not in all_consumed
                    all_consumed.add(part["trade_id"])
                    proofs.append(
                        {
                            "event": e,
                            "ticker": ticker,
                            "resting_side": side,
                            "arrival": outcome["arrival"],
                            "resting_bid": outcome["bid"],
                            "completion_of_one_lot": outcome["completion_trade"]
                            == part["trade_id"],
                            **part,
                        }
                    )
            complete = row["no_net"] is not None and row["yes_net"] is not None
            if complete:
                kind = {
                    (True, True): "both",
                    (True, False): "NO only",
                    (False, True): "YES only",
                    (False, False): "neither",
                }[(row["no_filled"], row["yes_filled"])]
                row.update(
                    category=kind,
                    combined_net=row["no_net"] + row["yes_net"],
                    gross_cost=row["no_cost"] + row["yes_cost"],
                    gross_payout=row["no_payout"] + row["yes_payout"],
                )
                if kind == "both":
                    assert (
                        row["gross_payout"] == 100
                        and abs(
                            row["combined_net"]
                            - (row["quoted_gross_gap"] - row["no_fee"] - row["yes_fee"])
                        )
                        < 0.0000001
                    )
                    row["second_fill_lag_seconds"] = abs(
                        row["no_completion_ts"] - row["yes_completion_ts"]
                    )
                else:
                    row["second_fill_lag_seconds"] = None
            else:
                row.update(
                    category="unresolved",
                    combined_net=None,
                    gross_cost=None,
                    gross_payout=None,
                )
            factors.append(row)
        complete = all(r["category"] != "unresolved" for r in factors)
        assert complete == bool(orig["control_net"] and orig["mirror_net"])
        for r in factors:
            r["event_complete"] = complete
        terms.extend(factors)
        event = {
            "event": e,
            "date": orig["date"],
            "split": orig["split"],
            "terms": len(factors),
            "complete": complete,
        }
        if complete:
            for name in (
                "no_cost",
                "yes_cost",
                "no_payout",
                "yes_payout",
                "no_net",
                "yes_net",
                "gross_cost",
                "gross_payout",
                "combined_net",
            ):
                event[name] = sum(r[name] for r in factors)
            for kind, key in (
                ("both", "paired"),
                ("NO only", "no_only"),
                ("YES only", "yes_only"),
                ("neither", "neither"),
            ):
                these = [r for r in factors if r["category"] == kind]
                event[key + "_terms"] = len(these)
                event[key + "_net"] = sum(r["combined_net"] for r in these)
            assert event["no_net"] == float(orig["control_net"]) and event[
                "yes_net"
            ] == float(orig["mirror_net"])
        events.append(event)
    return events, terms, proofs


def score(events, terms):
    completed = [r for r in terms if r["event_complete"]]
    ev = [r for r in events if r["complete"]]
    by = defaultdict(list)
    for r in ev:
        by[r["date"]].append(r)
    daily = []
    for d, rows in sorted(by.items()):
        row = {"date": d, "events": len(rows)}
        for k in (
            "terms",
            "paired_terms",
            "no_only_terms",
            "yes_only_terms",
            "neither_terms",
            "no_cost",
            "yes_cost",
            "no_net",
            "yes_net",
            "paired_net",
            "no_only_net",
            "yes_only_net",
            "neither_net",
            "gross_cost",
            "gross_payout",
            "combined_net",
        ):
            row[k] = sum(x[k] for x in rows)
        daily.append(row)
    keys = (
        "events",
        "combined_net",
        "gross_cost",
        "no_net",
        "yes_net",
        "paired_net",
        "no_only_net",
        "yes_only_net",
    )
    m = np.array([[r[k] for k in keys] for r in daily], dtype=float)
    draws = (
        m[np.random.default_rng(1207).integers(len(m), size=(5000, len(m)))]
        .sum(axis=1)
        .T
    )
    estimates = {
        "mean_combined_cents": draws[1] / draws[0],
        "return_pct": 100 * draws[1] / draws[2],
        "unfiltered_no_arm_cents_per_event": draws[3] / draws[0],
        "increment_of_adding_yes": draws[4] / draws[0],
        "both_filled_contribution_cents_per_event": draws[5] / draws[0],
        "unpaired_inventory_contribution_cents_per_event": (draws[6] + draws[7])
        / draws[0],
    }
    intervals = {
        k: {
            "descriptive95": np.percentile(v, [2.5, 97.5]).tolist(),
            "original97_5": np.percentile(v, [1.25, 98.75]).tolist(),
        }
        for k, v in estimates.items()
    }
    c = {}
    for k in ("both", "NO only", "YES only", "neither"):
        rows = [r for r in completed if r["category"] == k]
        c[k] = {
            "terms": len(rows),
            "positive": sum(r["combined_net"] > 0 for r in rows),
            "flat": sum(r["combined_net"] == 0 for r in rows),
            "negative": sum(r["combined_net"] < 0 for r in rows),
            **{
                j: sum(r[j] for r in rows)
                for j in (
                    "no_cost",
                    "yes_cost",
                    "no_net",
                    "yes_net",
                    "gross_cost",
                    "gross_payout",
                    "combined_net",
                )
            },
        }
    twins = [r for r in completed if r["category"] == "both"]
    rests = [r for r in terms if r["no_live"]]
    largest = max(ev, key=lambda r: r["combined_net"])
    num = len(ev)
    net = sum(r["combined_net"] for r in ev)
    cost = sum(r["gross_cost"] for r in ev)
    fills = sum(r["no_filled"] + r["yes_filled"] for r in completed)
    stats = {
        "all_terms": len(terms),
        "all_events": len(events),
        "complete_terms": len(completed),
        "complete_events": num,
        "dates": len(by),
        "fractional_settlement_values": sum(
            0 < r["yes_settlement_cents"] < 100 for r in completed
        ),
        "grouped": c,
        "fills": fills,
        "net_cents": net,
        "gross_deployed": cost,
        "mean_event_cents": net / num,
        "return_pct": 100 * net / cost,
        "intervals": intervals,
        "one_cent_worse_on_each_fill": (net - fills) / num,
        "remove_best_event_mean": (net - largest["combined_net"]) / (num - 1),
        "best": largest["event"],
        "worst": min(ev, key=lambda r: r["combined_net"])["event"],
        "event_sign": {
            "gain": sum(r["combined_net"] > 0 for r in ev),
            "loss": sum(r["combined_net"] < 0 for r in ev),
            "flat": sum(r["combined_net"] == 0 for r in ev),
        },
        "paired_gap_cents": dict(Counter(r["quoted_gross_gap"] for r in twins)),
        "positive_or_zero_gap_all_terms": dict(
            Counter(
                "positive"
                if r["quoted_gross_gap"] > 0
                else "zero"
                if r["quoted_gross_gap"] == 0
                else "negative"
                for r in completed
            )
        ),
        "paired_lag_seconds_min_median_max": [
            v([r["second_fill_lag_seconds"] for r in twins])
            for v in (min, statistics.median, max)
        ],
        "no_filled_first_on_both": sum(
            r["no_completion_ts"] < r["yes_completion_ts"] for r in twins
        ),
        "legs_requiring_multiple_distinct_prints": sum(
            r[side + "_print_count"] > 1
            for r in completed
            for side in ("yes", "no")
            if r[side + "_filled"]
        ),
        "both_with_distinct_fill_ids": sum(
            r["no_completion_trade"] != r["yes_completion_trade"] for r in twins
        ),
        "distinct_prints_supporting_completed_one_lot_legs": sum(
            r[s + "_print_count"]
            for r in completed
            for s in ("yes", "no")
            if r[s + "_filled"]
        ),
        "retained_partial_prints_on_unfilled_complete_cohort": sum(
            r[s + "_print_count"]
            for r in completed
            for s in ("yes", "no")
            if not r[s + "_filled"]
        ),
        "legacy_no_net": sum(r["recorded_no_paper_net"] or 0 for r in completed),
        "legacy_yes_net": sum(r["recorded_yes_paper_net"] or 0 for r in completed),
        "exact_legacy_yes_matches": sum(
            (r["recorded_yes_paper_net"] or 0) == r["yes_net"] for r in completed
        ),
        "recorded_paper_fill_precedes_strict_clock": sum(
            (r.get(s + "_strict_minus_recorded_fill_seconds") or 0) > 0
            for r in completed
            for s in ("yes", "no")
        ),
        "of_earlier_paper_with_matching_opposite_through": sum(
            r.get(s + "_paper_time_has_opposite_through") is True
            for r in completed
            for s in ("yes", "no")
        ),
        "completed_with_real_no": sum(r["no_live"] for r in completed),
        "all_with_real_yes": sum(r["yes_live"] for r in terms),
        "partial_no_reconciliation": dict(
            Counter(
                f"actual {r['no_live_filled']:g}, proxy {int(r['no_proxy_by_real_check'])}"
                for r in rests
            )
        ),
        "hypothesis_test": False,
    }
    old = load(ORIG / "metrics.json")["mirror_check"]
    assert (
        len(completed),
        num,
        len(twins),
        sum(r["no_filled"] for r in completed),
        sum(r["yes_filled"] for r in completed),
    ) == (
        old["terms"],
        old["events"],
        old["both_filled"],
        old["strict_no_fills"],
        old["strict_yes_fills"],
    )
    assert (
        sum(r["no_net"] for r in completed) == old["strict_no_net"]
        and sum(r["yes_net"] for r in completed) == old["strict_yes_net"]
    )
    return stats, daily


def run():
    events, terms, proofs = prepare()
    stats, daily = score(events, terms)
    csv_write(OUT / "terms.csv", terms)
    csv_write(OUT / "events.csv", events)
    csv_write(OUT / "supporting-print-allocations.csv", proofs)
    csv_write(OUT / "dates.csv", daily)
    dump(OUT / "attribution.json", stats)
    print(
        "full-book cents",
        stats["net_cents"],
        "per event",
        stats["mean_event_cents"],
        stats["intervals"]["mean_combined_cents"],
    )


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--verify-source-files", action="store_true")
    if a.parse_args().verify_source_files:
        verify_raw()
    run()
