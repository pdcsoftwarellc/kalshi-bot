"""Offline replay of preregistered soccer routing rules using the portable extracts."""

from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from datetime import date, datetime, time, timezone
from statistics import NormalDist

import numpy as np

from research.edge_discovery.rules import fee
from research.edge_search_120.a_source import (
    ASOF,
    END,
    RESULT,
    SERIES,
    SPLIT,
    load,
    stamp,
)


def event_clauses(market):
    sentences = re.split(r"(?<=[.!?])\s+|[\r\n]+", market.get("rules_secondary") or "")
    return tuple(
        " ".join(s.lower().split()).rstrip(".")
        for s in sentences
        if re.search(
            "cancel|suspend|abandon|reschedul|fair market price|forfeit", s, re.I
        )
    )


def rules_match(group, totals, score):
    if not totals or not score:
        return False
    if totals["market_type"] != "binary" or score["market_type"] != "binary":
        return False
    if totals["floor_strike"] != 0.5 or totals["strike_type"] != "greater":
        return False
    if event_clauses(totals) != event_clauses(score):
        return False
    t = totals["rules_primary"].lower()
    s = score["rules_primary"].lower()
    if group == "a_epl":
        period = "after 90 minutes plus stoppage time (does not include extra time or penalties)"
        return "over 0.5 goals" in t and "0-0 draw" in s and period in t and period in s
    return (
        "more than 0.5 goals in the 1st half" in t
        and "score at the end of the 1st half" in s
        and score["yes_sub_title"] == "Draw 1H 0-0"
    )


def dated_fee(fees, market, ts, p):
    if market.get("fee_waiver_expiration_time") and ts < stamp(
        market["fee_waiver_expiration_time"]
    ):
        return 0.0
    return fee(fees, market["event_ticker"], ts, p, False)


def valid_bar(b):
    return b is not None and None not in (b[1], b[4]) and 0 < b[1] < b[4] < 100


def active_quote(b):
    if not valid_bar(b) or round(b[4] - b[1], 6) > 10:
        return False
    return b[7] > 0 or any(
        None not in (b[i], b[i + 1]) and b[i] != b[i + 1] for i in (2, 5)
    )


def build_intents(group):
    events = load(RESULT / group / "listings.json.gz")
    raw = load(RESULT / group / "minutes.json.gz")
    quotes = {t: {b[0]: b for b in bars} for t, bars in raw.items()}
    previously = load(RESULT / "a_inventory" / "previously_seen.json.gz")["fixtures"]
    fees = load(RESULT / "a_inventory" / "cutoff_fees.json")["fees"]
    rows = []
    for game, e in sorted(events.items(), key=lambda x: (x[1]["day"], x[0])):
        day = date.fromisoformat(e["day"])
        if day > END:
            continue
        prior = sorted(
            set(previously.get(game, {}))
            & {"price_history", "analysis", "paper", "other_request"}
        )
        split = "development" if day < SPLIT or prior else "holdout"
        d, a = e["default"], e["alt"]
        row = {
            "game": game,
            "day": e["day"],
            "split": split,
            "prior": ",".join(prior),
            "eligible": False,
            "rules_compatible": rules_match(group, d, a),
            "default_ticker": d["ticker"] if d else None,
            "alt_ticker": a["ticker"] if a else None,
            "reason": None,
            "switched": False,
        }
        rows.append(row)
        if not d:
            row["reason"] = "no_default_listing"
            continue
        left = int(datetime.combine(day, time(10), tzinfo=timezone.utc).timestamp())
        right = left + 10 * 3600
        periods = quotes.get(d["ticker"], {})
        eligible = [
            b
            for ts, b in sorted(periods.items())
            if left <= ts <= right
            and stamp(d["open_time"]) <= ts - 60
            and ts < stamp(d["close_time"])
            and active_quote(b)
        ]
        if not eligible:
            row["reason"] = "no_active_default_minute"
            continue
        dbar = eligible[0]
        decision = dbar[0]
        dare = dbar[4]
        df = dated_fee(fees, d, decision + 2, dare)
        if df is None:
            row["reason"] = "unknown_default_fee"
            continue
        row.update(
            eligible=True,
            decision=decision,
            default_ask=dare,
            default_decision_fee=df,
            default_quote_ts=decision,
            default_bid=dbar[1],
            default_minute_volume=dbar[7],
            selected_ticker=d["ticker"],
            selected_side="yes",
            selected_ask=dare,
            selected_decision_fee=df,
        )
        if not a:
            row["reason"] = "no_alternate_listing"
            continue
        if not row["rules_compatible"]:
            row["reason"] = "different_listing_terms"
            continue
        if not stamp(a["open_time"]) <= decision - 60 or decision >= stamp(
            a["close_time"]
        ):
            row["reason"] = "alternate_not_open"
            continue
        abar = quotes.get(a["ticker"], {}).get(decision)
        if not active_quote(abar):
            row["reason"] = "no_active_matched_minute"
            continue
        aask = round(100 - abar[1], 6)
        af = dated_fee(fees, a, decision + 2, aask)
        row.update(
            alt_ask=aask,
            alt_bid=round(100 - abar[4], 6),
            alt_minute_volume=abar[7],
            alt_decision_fee=af,
            alt_quote_ts=decision,
        )
        if af is None:
            row["reason"] = "unknown_alternate_fee"
            continue
        row["quoted_saving"] = round(dare + df - aask - af, 6)
        if row["quoted_saving"] < 1:
            row["reason"] = "below_one_cent"
            continue
        row.update(
            switched=True,
            selected_ticker=a["ticker"],
            selected_side="no",
            selected_ask=aask,
            selected_decision_fee=af,
            reason="switch",
        )
    return rows


def payout(market, side):
    if (
        not market
        or not market.get("settlement_ts")
        or stamp(market["settlement_ts"]) > ASOF
    ):
        return None
    if market.get("settlement_value_dollars") is None:
        return None
    value = round(100 * float(market["settlement_value_dollars"]), 6)
    assert 0 <= value <= 100
    return value if side == "yes" else round(100 - value, 6)


def leg(market, side, intent, quote, print_rows, decision_ask, fees):
    decision = intent["decision"]
    ans = {
        "status": "",
        "fill": None,
        "price": None,
        "fee": None,
        "cost": None,
        "net": None,
        "stress": None,
        "limit": round(min(100, decision_ask + 1), 6),
        "arrival": decision + 2,
        "evidence_end": decision + 60,
        "arrival_quote_observed": bool(
            valid_bar(quote) and (quote[6] if side == "yes" else quote[2]) is not None
        ),
        "tape_observed": print_rows is not None,
        "print_count": None,
        "qualifying_size": None,
        "payout": payout(market, side),
    }
    if print_rows is None:
        ans["status"] = "unknown_tape"
        return ans
    size = 0.0
    unknown = False
    for r in print_rows:
        assert decision + 2 <= stamp(r["created_time"]) < decision + 60
        if r["is_block_trade"] is None:
            unknown = True
            continue
        if r["is_block_trade"]:
            continue
        direction = r.get("taker_outcome_side") or r.get("taker_side")
        if not direction:
            unknown = True
            continue
        if direction != side:
            continue
        if r[side + "_price_dollars"] is None or r["count_fp"] is None:
            unknown = True
            continue
        if round(float(r[side + "_price_dollars"]) * 100, 6) <= ans["limit"]:
            size += float(r["count_fp"])
    ans.update(print_count=len(print_rows), qualifying_size=round(size, 6))
    # Complete tape with no corroborating print rules out this specific joint proxy
    # even if the minute's book data is absent.
    if size < 1 and not unknown:
        ans.update(
            status="no_qualifying_print", fill=False, cost=0.0, net=0.0, stress=0.0
        )
        return ans
    if (
        quote is None
        or not valid_bar(quote)
        or (quote[6] if side == "yes" else quote[2]) is None
    ):
        ans["status"] = "unknown_arrival_quote"
        return ans
    price = quote[6] if side == "yes" else round(100 - quote[2], 6)
    ans["envelope_ask"] = price
    if price > ans["limit"] or price <= 0 or price >= 100:
        ans.update(status="outside_limit", fill=False, cost=0.0, net=0.0, stress=0.0)
        return ans
    if size < 1:
        ans["status"] = "unknown_print_fields"
        return ans
    charge = dated_fee(fees, market, decision + 2, price)
    if charge is None:
        ans.update(status="unknown_fee", fill=True, price=price)
        return ans
    ans.update(fill=True, price=price, fee=charge, cost=round(price + charge, 6))
    if ans["payout"] is None:
        ans["status"] = "unknown_settlement"
        return ans
    worsened = min(100, price + 1)
    worse_fee = dated_fee(fees, market, decision + 2, worsened)
    ans.update(
        status="tape_and_candle",
        net=round(ans["payout"] - ans["cost"], 6),
        stress=None
        if worse_fee is None
        else round(ans["payout"] - worsened - worse_fee, 6),
    )
    return ans


def score_rows(group):
    fees = load(RESULT / "a_inventory" / "cutoff_fees.json")["fees"]
    prints = load(RESULT / group / "trade_windows.json.gz")
    raw = load(RESULT / group / "minutes.json.gz")
    quotes = {t: {b[0]: b for b in bars} for t, bars in raw.items()}
    events = load(RESULT / group / "listings.json.gz")
    rows = build_intents(group)
    for row in rows:
        e = events[row["game"]]
        ds = payout(e["default"], "yes")
        al = payout(e["alt"], "no")
        row.update(
            default_payout=ds,
            alt_payout=al,
            settlement_difference=None
            if (ds is None or al is None)
            else round(al - ds, 6),
        )
        if not row["eligible"]:
            continue
        t = row["decision"] + 60
        market = e["default"]
        default = leg(
            market,
            "yes",
            row,
            quotes.get(market["ticker"], {}).get(t),
            prints.get(market["ticker"]),
            row["default_ask"],
            fees,
        )
        selected = default
        if row["switched"]:
            market = e["alt"]
            selected = leg(
                market,
                "no",
                row,
                quotes.get(market["ticker"], {}).get(t),
                prints.get(market["ticker"]),
                row["selected_ask"],
                fees,
            )
        for tag, side in (("default", default), ("candidate", selected)):
            row.update({tag + "_" + k: v for k, v in side.items()})
        row["paired"] = (
            None
            if None in (selected["net"], default["net"])
            else round(selected["net"] - default["net"], 6)
        )
        row["worse_paired"] = (
            None
            if None in (selected["stress"], default["net"])
            else round(selected["stress"] - default["net"], 6)
        )
        row["worse_candidate"] = (
            selected["stress"] if row["switched"] else selected["net"]
        )
        if not row["switched"]:
            row["paired"] = 0.0
            row["worse_paired"] = 0.0
    return rows


def interval(rows, column):
    known = [r for r in rows if r.get(column) is not None]
    days = sorted({r["day"] for r in known})
    if len(days) < 2:
        return None
    sizes = np.array([sum(r["day"] == d for r in known) for d in days])
    sums = np.array([sum(r[column] for r in known if r["day"] == d) for d in days])
    picks = np.random.default_rng(1208).integers(0, len(days), (50000, len(days)))
    distribution = sums[picks].sum(1) / sizes[picks].sum(1)
    return np.quantile(distribution, [0.003125, 0.996875]).round(6).tolist()


def power(rows):
    known = [r for r in rows if r.get("paired") is not None]
    n = len(known)
    days = sorted({r["day"] for r in known})
    if len(days) < 2:
        return None
    avg = sum(r["paired"] for r in known) / n
    residual = np.array(
        [sum(r["paired"] - avg for r in known if r["day"] == day) for day in days]
    )
    variance = (residual**2).sum() * len(days) / (len(days) - 1) / n
    if variance <= 0:
        return {
            "estimate": None,
            "reason": "no observed paired dispersion; power not identifiable",
        }
    target = math.ceil(
        variance
        * (NormalDist().inv_cdf(1 - 0.05 / 16) + NormalDist().inv_cdf(0.8)) ** 2
    )
    return {
        "estimate": target,
        "minimum_with_floor": max(30, target),
        "development_games": n,
        "development_dates": len(days),
        "clustered_sd": round(float(variance**0.5), 6),
    }


def summary(allrows, split):
    rows = [r for r in allrows if r["split"] == split and r["eligible"]]

    def mean(column, ss=rows):
        v = [r[column] for r in ss if r.get(column) is not None]
        return round(sum(v) / len(v), 6) if v else None

    def bounds(col):
        n = len(rows)
        if not n:
            return None
        lo = hi = 0.0
        for r in rows:
            if r.get(col) is not None:
                lo += r[col]
                hi += r[col]
                continue

            def risk(side):
                side_net = r.get(side + "_net")
                if side_net is not None:
                    return side_net, side_net
                payout = r.get(side + "_payout")
                return (
                    (-(r[side + "_limit"] + 2.0), 100.0)
                    if payout is None
                    else (min(0.0, payout - r[side + "_limit"] - 2.0), max(0.0, payout))
                )

            cl, ch = risk("candidate")
            if col == "candidate_net":
                lo += cl
                hi += ch
            else:
                bl, bh = risk("default")
                lo += cl - bh
                hi += ch - bl
        return [round(lo / n, 6), round(hi / n, 6)]

    best = sorted(
        (r for r in rows if r.get("paired") is not None),
        key=lambda r: (-r["paired"], r["game"]),
    )
    trimmed = [r for r in rows if best and r["game"] != best[0]["game"]]
    best_absolute = sorted(
        (r for r in rows if r.get("candidate_net") is not None),
        key=lambda r: (-r["candidate_net"], r["game"]),
    )
    abs_trimmed = [
        r for r in rows if best_absolute and r["game"] != best_absolute[0]["game"]
    ]
    net = sum(r["candidate_net"] for r in rows if r.get("candidate_net") is not None)
    cost = sum(r["candidate_cost"] for r in rows if r.get("candidate_net") is not None)
    per_month = {}
    for month in sorted({r["day"][:7] for r in rows}):
        sub = [r for r in rows if r["day"][:7] == month]
        per_month[month] = {
            "eligible": len(sub),
            "strict_candidate_fills": sum(r["candidate_fill"] is True for r in sub),
            "supported_switched": sum(
                r["switched"] and r["candidate_fill"] is True for r in sub
            ),
        }
    return {
        "universe": sum(r["split"] == split for r in allrows),
        "eligible": len(rows),
        "paired_known": sum(r.get("paired") is not None for r in rows),
        "days": len({r["day"] for r in rows}),
        "pairable_terms": sum(r["rules_compatible"] for r in rows),
        "same_fresh_minute": sum(r.get("alt_ask") is not None for r in rows),
        "switches": sum(r["switched"] for r in rows),
        "switched_candidate_fill": sum(
            r["switched"] and r["candidate_fill"] is True for r in rows
        ),
        "candidate_fills": sum(r["candidate_fill"] is True for r in rows),
        "default_fills": sum(r["default_fill"] is True for r in rows),
        "switched_dispositions": dict(
            Counter(
                str((r["candidate_fill"], r["default_fill"]))
                for r in rows
                if r["switched"]
            )
        ),
        "candidate_net": mean("candidate_net"),
        "candidate_net_bounds": bounds("candidate_net"),
        "control_net": mean("default_net"),
        "paired": mean("paired"),
        "paired_bounds": bounds("paired"),
        "paired_ci": interval(rows, "paired"),
        "candidate_ci": interval(rows, "candidate_net"),
        "worse_paired": mean("worse_paired"),
        "all_candidate_fills_one_cent_worse": mean("candidate_stress"),
        "without_best_absolute_candidate": mean("candidate_net", abs_trimmed),
        "absolute_best_game": best_absolute[0]["game"] if best_absolute else None,
        "worse_candidate": mean("worse_candidate"),
        "without_best_paired": mean("paired", trimmed),
        "without_best_candidate": mean("candidate_net", trimmed),
        "best": best[0]["game"] if best else None,
        "fee_inclusive_cost": round(cost, 6),
        "fee_inclusive_return": round(net / cost, 6) if cost else None,
        "by_month": per_month,
        "statuses": dict(Counter(r["candidate_status"] for r in rows)),
        "reason": dict(Counter(r["reason"] for r in allrows if r["split"] == split)),
        "settlement_disagreements": sum(
            r["settlement_difference"] not in (None, 0)
            for r in allrows
            if r["split"] == split
        ),
        "observed_fractional_pairs": sum(
            r["default_payout"] is not None
            and r["alt_payout"] is not None
            and (r["default_payout"] not in (0, 100) or r["alt_payout"] not in (0, 100))
            for r in allrows
            if r["split"] == split
        ),
        "one_adverse_grading_penalty_per_intent_if_one_new_switch": round(
            100 / len(rows), 6
        )
        if rows
        else None,
        "direct_order_overlap": 0,
        "arrival_quote_observed": sum(
            r["candidate_arrival_quote_observed"] for r in rows
        ),
        "tape_windows_observed": sum(r["candidate_tape_observed"] for r in rows),
        "unknown_payout": sum(
            r["settlement_difference"] is None for r in allrows if r["split"] == split
        ),
    }


def main():
    for group in SERIES:
        rows = score_rows(group)
        columns = sorted({k for r in rows for k in r})
        with (RESULT / group / "event_ledger.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=columns)
            w.writeheader()
            w.writerows(rows)
        payload = {split: summary(rows, split) for split in ("development", "holdout")}
        payload["power"] = power(
            [r for r in rows if r["split"] == "development" and r["eligible"]]
        )
        (RESULT / group / "score.json").write_text(json.dumps(payload, indent=2) + "\n")
        print(group, payload["holdout"], "power", payload["power"])


if __name__ == "__main__":
    main()
