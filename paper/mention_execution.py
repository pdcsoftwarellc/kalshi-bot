"""Public-tape evidence for one resting contract in regular non-sports mentions."""

import math
from datetime import datetime
from decimal import ROUND_CEILING, Decimal

MODEL = "opposite-through-one-contract-v1"
LATENCY_SECONDS = 2


def timestamp(value):
    when = datetime.fromisoformat(value)
    if when.tzinfo is None:
        raise ValueError("public timestamp has no UTC offset")
    return when.timestamp()


def pages(api, path, field, **params):
    cursors = set()
    while True:
        page = api.get(path, **params)
        yield from page[field]
        cursor = page.get("cursor")
        if not cursor:
            break
        if cursor in cursors:
            raise ValueError(f"repeated cursor on {path}")
        cursors.add(cursor)
        params["cursor"] = cursor


def trade_window(api, ticker, start, end, cutoff):
    """Fetch both time tiers as needed. A partial or cyclic page chain cannot prove a miss."""
    trades = {}
    for path, lo, hi in (
        ("/historical/trades", start, min(end, cutoff)),
        ("/markets/trades", max(start, cutoff), end),
    ):
        if lo >= hi:
            continue
        for trade in pages(
            api,
            path,
            "trades",
            ticker=ticker,
            min_ts=math.floor(lo) - 1,
            max_ts=math.ceil(hi) + 1,
            limit=1000,
        ):
            when = timestamp(trade["created_time"])
            if not start < when < end:
                continue
            if trade["ticker"] != ticker or not trade.get("trade_id"):
                raise ValueError("missing or mismatched trade identity")
            key = trade["trade_id"]
            if key in trades and trades[key] != trade:
                raise ValueError(f"conflicting public trade {key}")
            trades[key] = trade
    return sorted(
        trades.values(), key=lambda t: (timestamp(t["created_time"]), t["trade_id"])
    )


def supported_lot(trades, side, bid_cents, placed, end):
    """Return qualifying quantity and the first full-lot print in a deduplicated, sorted tape."""
    opposite = {"no": "yes", "yes": "no"}[side]
    limit = Decimal(str(bid_cents)) / 100
    through = Decimal(0)
    filled_at = trade_id = None
    for trade in trades:
        when = timestamp(trade["created_time"])
        if (
            not placed + LATENCY_SECONDS < when < end
            or trade.get("is_block_trade") is True
        ):
            continue
        price = Decimal(trade[f"{side}_price_dollars"])
        if not price.is_finite() or not 0 <= price <= 1:
            raise ValueError("invalid public trade price")
        if price >= limit:
            continue
        taker = trade.get("taker_outcome_side") or trade.get("taker_side")
        if trade.get("is_block_trade") is not False or taker not in ("yes", "no"):
            raise ValueError(
                "qualifying-price print has unknown block or aggressor status"
            )
        if trade.get("taker_side") not in (None, taker) or trade.get(
            "taker_book_side"
        ) not in (None, {"yes": "bid", "no": "ask"}[taker]):
            raise ValueError("qualifying-price print has conflicting aggressor fields")
        if taker != opposite:
            continue
        size = Decimal(trade["count_fp"])
        if not size.is_finite() or size <= 0:
            raise ValueError("qualifying-price print has invalid quantity")
        through += size
        if filled_at is None and through >= 1:
            filled_at, trade_id = when, trade["trade_id"]
    return through, filled_at, trade_id


def fee_terms(api, event):
    series = event.partition("-")[0]
    current = api.get("/series/" + series)["series"]
    changes = list(
        pages(
            api,
            "/series/fee_changes",
            "series_fee_change_arr",
            series_ticker=series,
            show_historical="true",
        )
    )
    overrides = [
        row
        for row in pages(
            api,
            "/events/fee_changes",
            "event_fee_changes",
            event_ticker=event,
            limit=1000,
        )
        if row["event_ticker"] == event
    ]
    return current, changes, overrides


def maker_fee_cents(terms, when, bid_cents):
    current, changes, overrides = terms
    past = [r for r in changes if timestamp(r["scheduled_ts"]) <= when]
    if changes and not past:
        raise ValueError("no verified series fee at the fill time")
    latest = max(past, key=lambda r: timestamp(r["scheduled_ts"])) if past else current
    fee_type, multiplier = latest["fee_type"], latest["fee_multiplier"]
    past = [r for r in overrides if timestamp(r["scheduled_ts"]) <= when]
    if past:
        row = max(past, key=lambda r: timestamp(r["scheduled_ts"]))
        fee_type = row.get("fee_type_override") or fee_type
        if row.get("fee_multiplier_override") is not None:
            multiplier = row["fee_multiplier_override"]
    if fee_type == "quadratic":
        return 0.0
    if fee_type != "quadratic_with_maker_fees":
        raise ValueError(f"unsupported maker fee type {fee_type}")
    p = Decimal(str(bid_cents)) / 100
    fee = Decimal(".0175") * Decimal(str(multiplier)) * p * (1 - p)
    return float(
        ((p + fee).quantize(Decimal(".0001"), rounding=ROUND_CEILING) - p) * 100
    )
