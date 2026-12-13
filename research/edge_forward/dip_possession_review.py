"""Score new paired college dip bids and football possession from the existing recorders."""
import json
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from paper.gasoline import market_details
from paper.trader import Api
from paper.trailing_football import trailing_side
from research.api_cost import ROOT, timestamp
from research.edge_discovery.rules import fee

# First prospective signal after the December 9 exploratory review began.
START = timestamp("2026-12-09T18:25:00Z")
BIDS = {"cbb_dip_deep": 65, "cbb_dip_60": 60}
DATA = ROOT / "data/paper"
RAW = ROOT / "data/raw/live-games"


def pages(api, path, field, **params):
    cursors = set()
    while True:
        response = api.get(path, **params)
        yield from response[field]
        cursor = response.get("cursor")
        if not cursor:
            return
        if cursor in cursors:
            raise ValueError(f"Repeated page for {path}")
        cursors.add(cursor)
        params["cursor"] = cursor


@lru_cache(maxsize=None)
def fee_info(api, series):
    values = api.get("/series/" + series)["series"]
    changes = list(pages(api, "/series/fee_changes", "series_fee_change_arr",
                         series_ticker=series, show_historical="true"))
    return {**values, "changes": changes}


@lru_cache(maxsize=None)
def event_fees(api, event):
    series = event.split("-")[0]
    overrides = list(pages(api, "/events/fee_changes", "event_fee_changes",
                           event_ticker=event, limit=1000))
    return {series: fee_info(api, series), "overrides": overrides}


def charge(api, event, market, at, price_cents, maker):
    waiver = market.get("fee_waiver_expiration_time")
    if waiver and at < timestamp(waiver):
        return 0.
    value = fee(event_fees(api, event), event, at, price_cents, maker)
    if value is None:
        raise ValueError(f"Fee schedule unavailable at entry for {event}")
    return value


def dip_cash(api, order):
    """Return net cents and all-in cost for this order, or None until final."""
    execution = order.get("live") or {}
    if "order_id" in execution:
        if "pnl" not in execution:
            return None
        return 100 * execution["pnl"], 100 * (execution["cost"] + execution["fees"])
    if "pending_id" in execution or order["status"] not in ("settled", "expired"):
        return None
    if order["status"] == "expired":
        return 0., 0.
    market = market_details(api, order["ticker"])
    at = order.get("filled_at") or order["placed"]
    cost = order["price"] + charge(api, order["event"], market, at, order["price"], True)
    return 100 * order["payout"] - cost, cost


def dips(api, orders):
    games = defaultdict(dict)
    for order in orders:
        bid = BIDS.get(order["rule"])
        if bid is None or order["placed"] < START:
            continue
        pair = games[order["event"]]
        if bid in pair:
            raise ValueError(f"Duplicate bid on {order['event']}")
        pair[bid] = order

    rows = []
    for event, pair in games.items():
        result = {"event": event}
        rows.append(result)
        if len(pair) != 2:
            result["status"] = "unpaired"
            continue
        high, low = pair[65], pair[60]
        if any(high[k] != low[k] for k in ("ticker", "placed", "side")):
            result["status"] = "different entry"
            continue
        high_cash, low_cash = dip_cash(api, high), dip_cash(api, low)
        if high_cash is None or low_cash is None:
            result["status"] = "pending"
            continue
        high_net, high_cost = high_cash
        low_net, low_cost = low_cash
        result.update(status="complete", high_cents=high_net, low_cents=low_net,
                      high_cost_cents=high_cost, low_cost_cents=low_cost,
                      difference_cents=round(high_net-low_net, 6))
    return rows


def signal_records(games):
    files = defaultdict(dict)
    for event, game in games.items():
        name, number = game["signal_row"].split(":")
        if Path(name).name != name:
            raise ValueError(f"Invalid recording name {name}")
        files[name][int(number)] = event
    result = {}
    for name, numbers in files.items():
        last = max(numbers)
        with (RAW / name).open("rb") as stream:
            for index, line in enumerate(stream, 1):
                if index in numbers:
                    row = json.loads(line)
                    event = numbers[index]
                    if row["event"] != event or row["ts"] != games[event]["signal_ts"]:
                        raise ValueError(f"Signal reference mismatch for {event}")
                    result[event] = row
                if index == last:
                    break
    return result


def tape_support(api, ticker, at, ask, close):
    cutoff = timestamp(api.get("/historical/cutoff")["trades_created_ts"])
    size = Decimal(0)
    ids = set()
    # A 15-second window can straddle the historical partition boundary.
    for path, start, end in (("/historical/trades", at, min(at+15, cutoff, close)),
                             ("/markets/trades", max(cutoff, at), min(at+15, close))):
        if end <= start:
            continue
        for trade in pages(api, path, "trades", limit=1000, ticker=ticker,
                           min_ts=math.floor(start)-1, max_ts=math.ceil(end)+1):
            ts = timestamp(trade["created_time"])
            if (trade["trade_id"] in ids or trade["ticker"] != ticker or trade.get("is_block_trade")
                    or not at < ts <= at+15 or ts >= close):
                continue
            ids.add(trade["trade_id"])
            side = trade.get("taker_outcome_side") or trade.get("taker_side")
            if side == "yes" and Decimal(trade["yes_price_dollars"]) <= ask:
                size += Decimal(trade["count_fp"])
    return size >= 1


def football(api, ledger):
    games = {e:g for e,g in ledger["games"].items() if g.get("signal_ts", 0) >= START
             and timestamp(g["scheduled_start"]) >= START}
    signals = signal_records(games)
    rows = []
    for event, game in games.items():
        result = {"event": event}
        rows.append(result)
        leg = game["legs"]["trailer"]
        result["quote_status"] = leg["status"]
        if leg["status"] not in ("settled", "late", "unusable", "missing quote",
                                 "market missing", "void outside trading hours"):
            result["status"] = "pending"
            continue
        if leg["status"] != "settled":
            result["status"] = "quote miss"
            continue
        raw = signals[event]
        trailer = trailing_side(raw["state"])
        ball = (raw["state"].get("situation") or {}).get("possession_team_id")
        matches = [m for m in pages(api, "/milestones", "milestones", related_event_ticker=event, limit=100)
                   if m["type"] == "football_game" and event in (m.get("primary_event_tickers") or [])
                   and m["details"].get("main_game_event_ticker") == event]
        if len(matches) != 1 or trailer != leg["team"]:
            result["status"] = "unresolved identity"
            continue
        team_ids = {s: matches[0]["details"].get(s+"_team_id") for s in ("home", "away")}
        market = market_details(api, leg["ticker"])
        if (None in team_ids.values() or len(set(team_ids.values())) != 2 or ball not in team_ids.values()
                or market.get("custom_strike", {}).get("football_team") != team_ids[trailer]
                or timestamp(market["created_time"]) > game["signal_ts"]):
            result["status"] = "unresolved identity"
            continue
        ask = Decimal(leg["price"])
        price = float(100*ask)
        at = leg["quote_ts"]
        if not (game["signal_ts"] < at <= game["signal_ts"]+30
                and timestamp(market["open_time"]) <= at < timestamp(market["close_time"])):
            raise ValueError(f"Quote outside entry window for {event}")
        cost = price + charge(api, event, market, at, price, False)
        net = 100*float(leg["payout"]) - cost
        has_ball = ball == team_ids[trailer]
        supported = tape_support(api, leg["ticker"], at, ask, timestamp(market["close_time"]))
        result.update(status="complete", trailer_has_ball=has_ball, supported=supported,
                      original_cost_cents=cost, filtered_cost_cents=cost if has_ball else 0,
                      tape_original_cost_cents=cost if supported else 0,
                      tape_filtered_cost_cents=cost if supported and has_ball else 0,
                      tape_original_cents=round(net if supported else 0, 6),
                      tape_filtered_cents=round(net if supported and has_ball else 0, 6),
                      original_cents=round(net, 6), filtered_cents=round(net if has_ball else 0, 6),
                      difference_cents=round(0 if has_ball else -net, 6),
                      tape_difference_cents=round(-net if supported and not has_ball else 0, 6))
    return rows


def summarize(rows):
    complete = [row for row in rows if row["status"] == "complete"]
    fields = sorted({k for r in complete for k in r if k.endswith("_cents")})
    totals = {k: round(sum(r[k] for r in complete), 6) for k in fields}
    count = len(complete) + sum(r["status"] == "quote miss" for r in rows)
    arms = {}
    for field in fields:
        if not field.endswith("_cost_cents"):
            continue
        arm = field.removesuffix("_cost_cents")
        spent = totals[field]
        arms[arm] = {"fills": sum(r[field] > 0 for r in complete),
                     "roi_pct": round(100 * totals[arm+"_cents"] / spent, 4) if spent else None}
    changes = {}
    for candidate, baseline, delta in (("high", "low", "difference_cents"),
                                       ("filtered", "original", "difference_cents"),
                                       ("tape_filtered", "tape_original", "tape_difference_cents")):
        if candidate in arms:
            changes[candidate] = {
                "difference_cents_per_eligible_game": round(totals[delta] / count, 6),
                "games_with_a_different_fill": sum(
                    (r[candidate+"_cost_cents"] > 0) != (r[baseline+"_cost_cents"] > 0)
                    for r in complete
                ),
            }
    return {"games": len(rows), "status": dict(Counter(r["status"] for r in rows)),
            "scored_opportunities": count, "totals_cents": totals, "arms": arms,
            "paired_comparisons": changes, "rows": rows}


if __name__ == "__main__":
    api = Api()
    try:
        results = {"starts_utc": datetime.fromtimestamp(START, UTC).isoformat(),
                   "dips": summarize(dips(api, json.loads((DATA/"state.json").read_bytes())["orders"])),
                   "football": summarize(football(api, json.loads((DATA/"trailing-football.json").read_bytes())))}
        print(json.dumps(results, indent=2))
    finally:
        api.client.close()
