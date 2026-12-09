"""Price preselected NBA player-points time windows offline, preserving missing evidence."""

import csv
import hashlib
import statistics
from collections import Counter
from decimal import Decimal
from research.edge_search_120.a_replay import dated_fee, valid_bar
from research.edge_search_120.a_source import load, save, stamp
from research.edge_search_120.f_history_market import PRIMARY, EXPECTED
from research.edge_search_120.f_history_source import OUT


def quote(market, fees, ts, b):
    if not b:
        return dict(
            bar_status="missing_candle",
            active=False,
            two_sided=False,
            ask=None,
            bid=None,
            fee=None,
            all_in=None,
            ask_within_cap=False,
        )
    if b[0] != ts:
        raise ValueError("candle time does not match")
    ask = b[4]
    bid = b[1]
    has_ask = ask is not None and 0 < ask < 100
    f = dated_fee(fees, market, ts, ask) if has_ask else None
    cost = round(ask + f, 4) if f is not None else None
    valid = valid_bar(b)
    active = valid and (
        b[7] > 0
        or any(None not in (b[i], b[i + 1]) and b[i] != b[i + 1] for i in (2, 5))
    )
    if active:
        status = "active_two_sided"
    elif valid:
        status = "stationary_two_sided"
    elif ask == 100:
        status = "ask_100_or_no_offer"
    elif has_ask:
        status = "ask_without_valid_bid"
    else:
        status = "no_valid_ask"
    return dict(
        bar_status=status,
        active=active,
        two_sided=valid,
        ask=ask,
        bid=bid,
        fee=f,
        all_in=cost,
        ask_within_cap=cost is not None and cost <= 97,
    )


def valid_print(t, arrival, ask):
    if ask is None:
        return False
    return bool(
        arrival < stamp(t["created_time"]) < arrival + 15
        and t.get("is_block_trade") is False
        and (t.get("taker_outcome_side") or t.get("taker_side")) == "yes"
        and Decimal(str(t["count_fp"])) >= 1
        and Decimal(str(t["yes_price_dollars"])) * 100 <= Decimal(str(ask))
    )


def price(r, s, quality, fees):
    m = s["market"]
    bars = {b[0]: b for b in s["bars"]}
    out = {
        k: r[k]
        for k in (
            "date",
            "event",
            "espn_game",
            "ticker",
            "scorer",
            "scorer_id",
            "strike",
            "threshold",
            "game_clock",
            "period",
            "play_id",
            "wall",
            "pts_before",
            "pts_after",
            "pts_at_arrival",
            "decision",
            "arrival",
            "scoring_uncertainty",
            "buffer_held",
            "registered_markets",
            "exact_matched_markets",
            "scored_athlete_box_delta",
            "schedule_delta_seconds",
            "clock_reversals_before_cross",
            "roundup_lag_seconds",
        )
    }
    out.update(quality)
    a = quote(m, fees, r["arrival"], bars.get(r["arrival"]))
    d = quote(m, fees, r["decision"], bars.get(r["decision"]))
    for label, values in (("decision", d), ("arrival", a)):
        out.update({label + "_" + k: v for k, v in values.items()})
    closed = stamp(m["close_time"])
    if r["open_at_arrival"] != (stamp(m["open_time"]) <= r["arrival"] < closed):
        raise ValueError("inconsistent listed close time")
    strict_clean = (
        not r["scoring_uncertainty"]
        and not quality["prefix_credit_after_decision_count"]
        and not quality["prefix_scoring_missing_wall"]
    )
    payout = (
        float(Decimal(m["settlement_value_dollars"]) * 100)
        if m["settlement_value_dollars"] is not None and m.get("settlement_ts")
        else None
    )
    price_condition = bool(
        a["ask_within_cap"] and d["ask_within_cap"] and a["ask"] <= d["ask"]
    )
    open_arrival = r["open_at_arrival"]
    quotes = (
        price_condition
        and open_arrival
        and r["buffer_held"]
        and a["active"]
        and d["active"]
    )
    quote_only = (
        price_condition
        and open_arrival
        and r["buffer_held"]
        and a["two_sided"]
        and d["two_sided"]
    )
    ask_only = price_condition and open_arrival and r["buffer_held"]
    complete = s["candles_complete"] and s["tape_complete"]
    eligible_t = [t for t in s["tape"] if valid_print(t, r["arrival"], a["ask"])]
    tape_ok = bool(eligible_t) and s["tape_complete"]
    priced = bool(quotes and tape_ok and payout is not None)
    fill = bool(priced and strict_clean)
    if not open_arrival:
        status = (
            "closed_by_play"
            if closed <= r["wall_ts"]
            else "closed_by_decision"
            if closed <= r["decision"]
            else "closed_during_latency"
        )
    elif not r["buffer_held"]:
        status = "buffer_lost"
    elif not s["candles_complete"] or not bars.get(r["decision"]):
        status = "missing_decision_candle"
    elif not bars.get(r["arrival"]):
        status = "missing_arrival_candle"
    elif not all(q["ask_within_cap"] for q in (a, d)):
        status = (
            "observed_cap_rejection"
            if any(
                q["all_in"] is not None and q["all_in"] > 97 or q["ask"] == 100
                for q in (a, d)
            )
            else "missing_executable_ask_or_fee"
        )
    elif not price_condition:
        status = "arrival_price_increased"
    elif not quote_only:
        status = "one_sided_or_invalid_quote"
    elif not quotes:
        status = "stationary_quote"
    elif not s["tape_complete"]:
        status = "missing_trade_tape"
    elif not tape_ok:
        status = "observed_no_qualifying_print"
    elif payout is None:
        status = "missing_settlement"
    elif not strict_clean:
        status = "uncertain_play_attribution"
    else:
        status = "strict_proxy_fill"
    net = round(payout - a["all_in"], 6) if priced else 0.0
    worse = (
        round(payout - a["ask"] - 1 - dated_fee(fees, m, r["arrival"], a["ask"] + 1), 6)
        if priced
        else 0.0
    )
    out.update(
        close_time=m["close_time"],
        settlement_ts=m["settlement_ts"],
        settlement_yes_cents=payout,
        clean_scorer_path=strict_clean,
        market_open_at_arrival=open_arrival,
        tape_complete=s["tape_complete"],
        candles_complete=s["candles_complete"],
        observed_tape_trades=len(s["tape"]),
        qualifying_print_count=len(eligible_t),
        receipt_proxy_missing=True,
        archival_depth_missing=True,
        two_valid_asks_within_cap=ask_only,
        two_sided_quote_only_within_cap=quote_only,
        active_quotes_within_cap=quotes,
        with_price_and_tape_ignoring_scorer_flags=priced,
        strict_fill=fill,
        strict_evidence_status=status,
        proxy_net_cents=net if fill else 0.0,
        proxy_worse_execution_cents=worse if fill else 0.0,
        hypothetical_ask_only_net_cents=round(payout - a["all_in"], 6)
        if ask_only and payout is not None
        else None,
        dated_fee_charged_cents=a["fee"] if fill else 0.0,
        cost_cents=a["all_in"] if fill else 0.0,
    )
    if not complete:
        out["incomplete_request"] = True
    return out


def tally(rows, field):
    return dict(sorted(Counter(str(r[field]) for r in rows).items()))


def stats(rows):
    n = len(rows)
    p = [r["proxy_net_cents"] for r in rows]
    total = round(sum(p), 6)
    cost = sum(r["cost_cents"] for r in rows)
    return {
        "intents": n,
        "dates": len({r["date"] for r in rows}),
        "day_counts": tally(rows, "date"),
        "month_supported": {
            mo: sum(r["strict_fill"] for r in rows if r["date"].startswith(mo))
            for mo in sorted({r["date"][:7] for r in rows})
        },
        "open_at_arrival": sum(r["market_open_at_arrival"] for r in rows),
        "clean_scorer_paths": sum(r["clean_scorer_path"] for r in rows),
        "scoring_row_scoreboard_defects": sum(
            r["prefix_scoring_scoreboard_mismatch_count"] > 0 for r in rows
        ),
        "scoring_selected_play_defects": sum(
            r["chosen_scoring_scoreboard_mismatch"] for r in rows
        ),
        "selected_final_box_discrepancies": sum(
            r["scored_athlete_box_delta"] != 0 for r in rows
        ),
        "selected_box_discrepancy_rows": [
            r["event"] for r in rows if r["scored_athlete_box_delta"]
        ],
        "play_to_close_seconds_min_median_max": [
            min(r["seconds_from_play_to_close"] for r in rows),
            statistics.median(r["seconds_from_play_to_close"] for r in rows),
            max(r["seconds_from_play_to_close"] for r in rows),
        ],
        "distribution": tally(rows, "strict_evidence_status"),
        "settlement_values": tally(rows, "settlement_yes_cents"),
        "fee_charged_cents": sum(r["dated_fee_charged_cents"] for r in rows),
        "decision_bar_status": tally(rows, "decision_bar_status"),
        "arrival_bar_status": tally(rows, "arrival_bar_status"),
        "signal_arrival_bars_observed": sum(
            r["decision_bar_status"] != "missing_candle"
            and r["arrival_bar_status"] != "missing_candle"
            for r in rows
        ),
        "market_open_and_both_bars": sum(
            r["market_open_at_arrival"]
            and r["decision_bar_status"] != "missing_candle"
            and r["arrival_bar_status"] != "missing_candle"
            for r in rows
        ),
        "open_raw_signals_by_bar": tally(
            [r for r in rows if r["market_open_at_arrival"]], "decision_bar_status"
        ),
        "open_raw_arrivals_by_bar": tally(
            [r for r in rows if r["market_open_at_arrival"]], "arrival_bar_status"
        ),
        "any_15s_print_games": sum(r["observed_tape_trades"] > 0 for r in rows),
        "strict_fill": sum(r["strict_fill"] for r in rows),
        "relaxed_scorer_tape_pass": sum(
            r["with_price_and_tape_ignoring_scorer_flags"] for r in rows
        ),
        "strict_two_active_capped_quotes_before_tape": sum(
            r["active_quotes_within_cap"] for r in rows
        ),
        "two_sided_capped_quote_only": sum(
            r["two_sided_quote_only_within_cap"] for r in rows
        ),
        "ask_only_capped_quote_only": sum(r["two_valid_asks_within_cap"] for r in rows),
        "total_proxy_net_cents": total,
        "strict_proxy_net_cents_per_first_intent": total / n,
        "strict_net_if_all_strict_fills_one_cent_worse": sum(
            r["proxy_worse_execution_cents"] for r in rows
        )
        / n,
        "strict_net_dropping_best_intent": (total - max(p)) / (n - 1),
        "supported_cost_cents": cost,
        "supported_roi": total / cost if cost else None,
        "decision_age_from_score_seconds_min_median_max": [
            min(r["roundup_lag_seconds"] for r in rows),
            statistics.median(r["roundup_lag_seconds"] for r in rows),
            max(r["roundup_lag_seconds"] for r in rows),
        ],
        "verified_l2_games": 0,
        "timestamped_live_scorer_receipts": 0,
    }


def build(prefix, expected):
    source = OUT / (prefix + "opportunities.json.gz")
    actual = hashlib.sha256(source.read_bytes()).hexdigest()
    if actual != expected:
        raise ValueError("opportunity extract hash mismatch")
    intents = load(source)
    inputs = load(OUT / (prefix + "market_inputs.json.gz"))
    quality = load(OUT / (prefix + "quality.json.gz"))
    if actual != inputs["selection_sha256"]:
        raise ValueError("prices joined to unexpected universe")
    priced = [
        price(r, inputs["data"][r["event"]], quality[r["event"]], inputs["fees"])
        for r in intents
    ]
    save(OUT / (prefix + "ledger.json.gz"), priced)
    with (OUT / (prefix + "ledger.csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(priced[0]))
        w.writeheader()
        w.writerows(priced)
    result = stats(priced)
    save(OUT / (prefix + "summary.json"), result)
    print(prefix or "open at play", result)


if __name__ == "__main__":
    build("primary_", PRIMARY)
    build("", EXPECTED)
