"""Offline December 9/10 mortgage policy comparison from recorded public receipts."""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from research.edge_forward.nba_rules import taker_fee

D = int(datetime(2026, 12, 9, 15, tzinfo=UTC).timestamp())
A = D + 60
EVENT = "KX30YMORTW-26DEC10"
DECISION_DAY = int(datetime(2026, 12, 9, 5, tzinfo=UTC).timestamp())
RELEASE_DAY = int(datetime(2026, 12, 10, 17, tzinfo=UTC).timestamp())
REVIEW_END = int(datetime(2026, 12, 17, 17, tzinfo=UTC).timestamp())
HUNDRED = Decimal(100)
OBSERVED_INCOMPLETE = {"only_yes_bid", "only_no_bid", "empty"}


def number(value):
    try:
        if value is None or isinstance(value, bool):
            return None
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def clock(value):
    n = number(value)
    if n is not None:
        return n
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
        return number(dt.timestamp()) if dt.utcoffset() is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def scalar(value):
    return float(value) if value is not None else None


def decimal_string(value):
    return format(value, "f") if value is not None else None


def rate(record, key):
    n = number(record.get(key))
    return n if n is not None and n >= 0 else None


def selection_state(s):
    market = s.get("market") or {}
    strike = number(s.get("strike"))
    ticker = market.get("ticker")
    if not market:
        return None, None, "missing selection"
    if "received" in s and (clock(s["received"]) is None or clock(s["received"]) >= D):
        return None, None, "selection receipt not frozen before decision"
    if (
        not isinstance(ticker, str)
        or not ticker.startswith(EVENT + "-")
        or market.get("event_ticker") != EVENT
    ):
        return None, None, "unexpected selected ticker or event"
    if (
        strike is None
        or number(market.get("floor_strike")) != strike
        or number(ticker.removeprefix(EVENT + "-T")) != strike
        or market.get("strike_type") != "greater"
    ):
        return None, None, "unknown or inconsistent strict strike"
    if (
        "Freddie Mac"
        not in (
            (market.get("rules_primary") or "") + (market.get("rules_secondary") or "")
        )
        or "first published" not in (market.get("rules_secondary") or "").lower()
    ):
        return None, None, "unverified Freddie first-publication terms"
    start, end = clock(market.get("open_time")), clock(market.get("close_time"))
    if start is None or end is None or not start <= D < end:
        return None, None, "market not verified open at decision"
    return market, strike, "verified"


def inspect_book(book, side, target, ticker):
    b = book if isinstance(book, dict) else {}
    sent, received = clock(b.get("sent")), clock(b.get("received"))
    bid = number(b.get(f"{side}_bid"))
    ask = number(b.get(f"{side}_ask"))
    bid_size = number(b.get(f"{side}_bid_size"))
    ask_size = number(b.get(f"{side}_ask_size"))
    row = {
        "sent": b.get("sent"),
        "received": b.get("received"),
        "wire_status": b.get("book_status"),
        "target_ts": target,
        "clock_valid": False,
        "status": "missing book",
        "one_lot_eligible": None,
        "bid_cents": scalar(bid),
        "ask_cents": scalar(ask),
        "bid_size": decimal_string(bid_size),
        "ask_size": decimal_string(ask_size),
    }
    if not b:
        return row
    if (
        sent is None
        or received is None
        or not target <= sent <= received <= target + 10
    ):
        row["status"] = "missing or out-of-window request clock"
        return row
    row["clock_valid"] = True
    if b.get("ticker") and b["ticker"] != ticker:
        row["status"] = "book ticker mismatch"
        return row
    status = str(b.get("book_status") or "").lower().replace("-", "_").replace(" ", "_")
    if (b.get("valid") is not True and status not in OBSERVED_INCOMPLETE) or (
        b.get("valid") is True and status not in ("", "two_sided")
    ):
        row["status"] = "unverified book response"
        return row
    if status in OBSERVED_INCOMPLETE:
        if bid is None and bid_size is None:
            bid_size = Decimal(0)
            row["bid_size"] = "0"
        if ask is None and ask_size is None:
            ask_size = Decimal(0)
            row["ask_size"] = "0"
    if ask_size is None or ask_size < 0 or (bid_size is not None and bid_size < 0):
        row["status"] = "missing or invalid displayed size"
        return row
    levels = ((bid, bid_size), (ask, ask_size))
    if any(
        (n is None and qty not in (None, 0)) or (n is not None and not 0 < n < 100)
        for n, qty in levels
    ):
        row["status"] = "inconsistent price and displayed size"
        return row
    if bid is not None and ask is not None and bid >= ask:
        row["status"] = "crossed or locked book"
        return row
    if status in OBSERVED_INCOMPLETE:
        expected_yes_bid = status == "only_yes_bid"
        expected_no_bid = status == "only_no_bid"
        expected_bid = expected_yes_bid if side == "yes" else expected_no_bid
        expected_ask = expected_no_bid if side == "yes" else expected_yes_bid
        structure_ok = (bid is not None) == expected_bid and (
            ask is not None
        ) == expected_ask
    else:
        structure_ok = True
    if not structure_ok:
        row["status"] = "inconsistent one-sided book"
        return row
    if ask is None or bid is None:
        if status not in OBSERVED_INCOMPLETE:
            row["status"] = "incomplete two-sided quote"
            return row
        row.update(
            status="observed empty ask"
            if ask is None
            else "observed ask without opposite bid",
            one_lot_eligible=False,
        )
        return row
    row.update(
        status="displayed one-lot" if ask_size >= 1 else "observed sub-one ask",
        one_lot_eligible=ask_size >= 1,
    )
    return row


def grading(freddie, settled, market, strike, settle_receipt):
    receive = clock(freddie.get("received"))
    value = rate(freddie, "rate")
    if (
        receive is None
        or not RELEASE_DAY <= receive <= REVIEW_END
        or value is None
        or freddie.get("release_date", "2026-12-10") != "2026-12-10"
    ):
        value = None
        quality = "missing or unverified release receipt"
    else:
        quality = "received first print"
    official = (value > strike) if value is not None and strike is not None else None
    actual = None
    issues = []
    expiration = None
    settlement_state = "pending settlement"
    if settled:
        if (
            not market
            or settled.get("ticker") != market["ticker"]
            or (
                settled.get("event_ticker") is not None
                and settled["event_ticker"] != EVENT
            )
        ):
            settlement_state = "settlement ticker mismatch"
        elif (
            settled.get("floor_strike") is not None
            and number(settled["floor_strike"]) != strike
        ):
            settlement_state = "settlement strike mismatch"
        elif settled.get("status") not in {"finalized", "settled"}:
            settlement_state = "market not finalized"
        elif "received" in settle_receipt and (
            clock(settle_receipt["received"]) is None
            or clock(settle_receipt["received"]) > REVIEW_END
        ):
            settlement_state = "settlement receipt outside observation window"
        elif settled.get("settlement_ts") and (
            clock(settled["settlement_ts"]) is None
            or clock(settled["settlement_ts"]) > REVIEW_END
            or (
                "received" in settle_receipt
                and clock(settled["settlement_ts"])
                > clock(settle_receipt["received"]) + 1
            )
        ):
            settlement_state = "unverified settlement clock"
        else:
            dollars = number(settled.get("settlement_value_dollars"))
            if dollars is None or not 0 <= dollars <= 1:
                settlement_state = "missing actual payout"
            else:
                actual = dollars * 100
                settlement_state = "actual finalized payout"
                expiration = number(settled.get("expiration_value"))
                if expiration is not None and value is not None and expiration != value:
                    issues.append(
                        "exchange expiration value differs from Freddie first print"
                    )
                if official is not None and actual != (HUNDRED if official else 0):
                    issues.append(
                        "actual exchange payout differs from Freddie strict-strike grade"
                    )
                side = settled.get("result")
                if side in ("yes", "no") and actual != (
                    HUNDRED if side == "yes" else 0
                ):
                    issues.append("exchange result label and payout disagree")
    return (
        value,
        actual,
        {
            "freddie_rate_percent": decimal_string(value),
            "freddie_received": freddie.get("received"),
            "freddie_status": quality,
            "official_yes": official,
            "actual_yes_payout_cents": scalar(actual),
            "settlement_status": settlement_state,
            "exchange_expiration_percent": decimal_string(expiration),
            "matches_freddie_strict_grade": (actual == (HUNDRED if official else 0))
            if actual is not None and official is not None
            else None,
            "discrepancies": issues,
        },
    )


def price_fee(info, market, price):
    try:
        fee = number(taker_fee(info, market, A, price))
        return fee if fee is not None and fee >= 0 else None
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None


def arm(value, actual_rate, yes_payout, market, strike, fees, state, source_status):
    side = (
        ("yes" if value > strike else "no")
        if value is not None and strike is not None
        else None
    )
    error = (
        (value - actual_rate) * 100
        if value is not None and actual_rate is not None
        else None
    )
    payout = (
        (yes_payout if side == "yes" else 100 - yes_payout)
        if side and yes_payout is not None
        else None
    )
    r = {
        "source_status": source_status,
        "forecast_percent": decimal_string(value),
        "error_bp": scalar(error),
        "correct_vs_freddie": ((side == "yes") == (actual_rate > strike))
        if side and actual_rate is not None
        else None,
        "side": side,
        "decision_quote": None,
        "arrival_quote": None,
        "execution_status": "missing forecast or selected strike",
        "net_status": "missing forecast or selected strike",
        "supported_one_lot": None,
        "entry_price_cents": None,
        "taker_fee_cents": None,
        "required_funding_cents": None,
        "actual_contract_payout_cents": scalar(payout),
        "modeled_position_payout_cents": None,
        "net_cents": None,
        "worse_entry_price_cents": None,
        "worse_taker_fee_cents": None,
        "worse_required_funding_cents": None,
        "worse_net_cents": None,
        "worse_status": "unknown",
    }
    if side is None:
        return r
    dec = inspect_book(state.get("decision_book"), side, D, market["ticker"])
    arr = inspect_book(state.get("arrival_book"), side, A, market["ticker"])
    r.update(decision_quote=dec, arrival_quote=arr)
    dq, aq = dec["one_lot_eligible"], arr["one_lot_eligible"]
    if dq is False or aq is False:
        blockers = ", ".join(
            f"{s} {q['status']}"
            for s, q in (("decision", dec), ("arrival", arr))
            if q["one_lot_eligible"] is False
        )
        r.update(
            execution_status="observed non-entry, " + blockers,
            supported_one_lot=False,
            net_status="observed non-entry",
            taker_fee_cents=0,
            required_funding_cents=0,
            modeled_position_payout_cents=0,
            net_cents=0,
            worse_taker_fee_cents=0,
            worse_required_funding_cents=0,
            worse_net_cents=0,
            worse_status="observed non-entry",
        )
        return r
    if dq is None or aq is None:
        r["execution_status"] = r["net_status"] = "missing decision or arrival evidence"
        return r
    price = number(state["arrival_book"][f"{side}_ask"])
    f = price_fee(fees, market, price)
    cost = price + f if f is not None else None
    net = payout - cost if payout is not None and cost is not None else None
    r.update(
        execution_status="displayed one-lot",
        supported_one_lot=True,
        net_status="missing dated taker fee"
        if f is None
        else "awaiting verified exchange settlement"
        if payout is None
        else "graded with actual exchange payout",
        entry_price_cents=scalar(price),
        taker_fee_cents=scalar(f),
        required_funding_cents=scalar(cost),
        modeled_position_payout_cents=scalar(payout),
        net_cents=scalar(net),
    )
    if price + 1 >= 100:
        r.update(
            worse_status="stressed ask reaches 100c, no legal purchase",
            worse_net_cents=0,
            worse_taker_fee_cents=0,
            worse_required_funding_cents=0,
        )
        return r
    worse = price + 1
    wf = price_fee(fees, market, worse)
    wc = worse + wf if wf is not None else None
    r.update(
        worse_status="one cent higher arrival ask",
        worse_entry_price_cents=scalar(worse),
        worse_taker_fee_cents=scalar(wf),
        worse_required_funding_cents=scalar(wc),
        worse_net_cents=scalar(payout - wc)
        if wc is not None and payout is not None
        else None,
    )
    return r


def delta(a, b):
    return scalar(number(a) - number(b)) if a is not None and b is not None else None


def evaluate(state):
    """Grade this one week from public recorder facts. The function does not read files or clocks."""
    selection = state.get("selection") or {}
    market, strike, sel_status = selection_state(selection)
    prior = rate(state, "prior_rate")
    mba = state.get("mba") or {}
    current = rate(mba, "current")
    previous = rate(mba, "previous")
    received = clock(mba.get("received"))
    supported = (
        received is not None
        and DECISION_DAY <= received <= D
        and current is not None
        and previous is not None
        and mba.get("release_date", "2026-12-09") == "2026-12-09"
    )
    c_forecast = prior + current - previous if supported and prior is not None else None
    actual, yes, grade = grading(
        state.get("freddie") or {},
        state.get("settled_market") or {},
        market,
        strike,
        state.get("settlement_receipt") or {},
    )
    stages = state.get("stages") or {}
    if (
        not state.get("freddie")
        and (stages.get("freddie") or {}).get("status") == "missing"
    ):
        grade["freddie_status"] = "release receipt missing at final checkpoint"
    if (
        not state.get("settled_market")
        and (stages.get("settled_market") or {}).get("status") == "missing"
    ):
        grade["settlement_status"] = "settlement receipt missing at final checkpoint"
    candidate = arm(
        c_forecast,
        actual,
        yes,
        market,
        strike,
        selection.get("fee_info") or {},
        state,
        "MBA received by decision" if supported else "missing or late MBA input",
    )
    control = arm(
        prior,
        actual,
        yes,
        market,
        strike,
        selection.get("fee_info") or {},
        state,
        "unchanged prior" if prior is not None else "missing prior",
    )
    ce, be = candidate["error_bp"], control["error_bp"]
    return {
        "week": "2026-12-10",
        "decision_ts": D,
        "arrival_ts": A,
        "ticker": market["ticker"] if market else None,
        "strike_percent": decimal_string(strike),
        "selection_status": sel_status,
        "prior_rate_percent": decimal_string(prior),
        "mba_received": mba.get("received"),
        "mba_available_by_decision": supported,
        "mba_current_percent": decimal_string(current),
        "mba_previous_percent": decimal_string(previous),
        "grade": grade,
        "candidate": candidate,
        "control": control,
        "absolute_error_improvement_bp": delta(abs(be), abs(ce))
        if ce is not None and be is not None
        else None,
        "paired_net_improvement_cents": delta(
            candidate["net_cents"], control["net_cents"]
        ),
        "paired_worse_improvement_cents": delta(
            candidate["worse_net_cents"], control["worse_net_cents"]
        ),
        "stressed_candidate_minus_control_cents": delta(
            candidate["worse_net_cents"], control["net_cents"]
        ),
    }


def render(review):
    def fmt(v, unit=""):
        return (
            f"{v:g}{unit}"
            if isinstance(v, (int, float))
            else str(v) + unit
            if v is not None
            else "pending"
        )

    grade = review["grade"]
    official = (
        fmt(grade["freddie_rate_percent"], "%")
        if grade["freddie_rate_percent"] is not None
        else grade["freddie_status"]
    )
    exchange = (
        fmt(grade["actual_yes_payout_cents"], "¢")
        if grade["actual_yes_payout_cents"] is not None
        else grade["settlement_status"]
    )
    lines = [
        f"December 10 mortgage review • {review['ticker'] or review['selection_status']}",
        f"Freddie first print {official}. Actual YES payout {exchange}.",
    ]
    for label in ("candidate", "control"):
        r = review[label]
        if r["side"] is None:
            detail = (
                r["source_status"]
                if r["forecast_percent"] is None
                else review["selection_status"]
            )
            lines.append(
                f"{label.title()} forecast {fmt(r['forecast_percent'], '%')}. Side unavailable ({detail})."
            )
            continue
        dec, arr = r["decision_quote"], r["arrival_quote"]
        lines.append(
            f"{label.title()} forecast {fmt(r['forecast_percent'], '%')}, {r['side'].upper()}. "
            f"Decision {dec['status']}, arrival {arr['status']}. "
            f"Arrival ask {fmt(arr['ask_cents'], '¢')}, required funding {fmt(r['required_funding_cents'], '¢')}. "
            f"Modeled net {fmt(r['net_cents'], '¢')}, one cent worse {fmt(r['worse_net_cents'], '¢')}."
        )
    lines.append(
        f"Paired improvement {fmt(review['paired_net_improvement_cents'], '¢')}."
    )
    lines.extend(review["grade"]["discrepancies"])
    return "\n\n".join(lines)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("state", type=Path)
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    result = evaluate(json.loads(a.state.read_text()))
    print(json.dumps(result, sort_keys=True, indent=2) if a.json else render(result))
