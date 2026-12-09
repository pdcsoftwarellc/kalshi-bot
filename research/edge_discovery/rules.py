"""One-contract execution, dated fees and the two frozen decision rules."""

import re
from collections import defaultdict
from decimal import ROUND_CEILING, Decimal

from research.edge_discovery.inventory import dt
from research.fuel_offer_discovery import neighbor_estimate


def fee(fees, event, when, price, maker):
    series = event.partition("-")[0]
    s = fees[series]
    changes = sorted(s["changes"], key=lambda r: r["scheduled_ts"])
    past = [r for r in changes if dt(r["scheduled_ts"]) <= when]
    if changes and not past:
        return None
    row = past[-1] if past else s
    kind, mult = row["fee_type"], row["fee_multiplier"]
    overrides = [r for r in fees["overrides"] if r["event_ticker"] == event and dt(r["scheduled_ts"]) <= when]
    if overrides:
        latest = max(overrides, key=lambda r: dt(r["scheduled_ts"]))
        kind = latest.get("fee_type_override") or kind
        if latest.get("fee_multiplier_override") is not None:
            mult = latest["fee_multiplier_override"]
    if kind not in ("quadratic", "quadratic_with_maker_fees"):
        return None
    if maker and kind == "quadratic":
        return 0.0
    p = Decimal(str(price)) / 100
    rate = Decimal(".0175" if maker else ".07") * Decimal(str(mult))
    return float(((p + rate * p * (1 - p)).quantize(Decimal(".0001"), rounding=ROUND_CEILING) - p) * 100)


def quote(bar, end):
    if not bar or bar["end"] != end or not bar["active"]:
        return None
    b, a = bar["bid"], bar["ask"]
    return (b, a) if b is not None and a is not None and 0 < b < a < 100 else None


def descriptor(m):
    # Keep even unusable listed strikes in the ladder so they break adjacency.
    suffix = m["ticker"].rsplit("-", 1)[-1]
    if not suffix.isdigit():
        return None
    strike = int(suffix)
    identity = (m.get("custom_strike") or {}).get("basketball_player") or m["ticker"].rsplit("-", 1)[0]
    primary = m.get("rules_primary") or ""
    text, n = re.subn(r"(?<!\d)" + str(strike) + r"\+ points\b", "{strike}+ points", primary)
    valid = (
        n == 1
        and m.get("market_type") == "binary"
        and m.get("strike_type") == "greater"
        and m.get("floor_strike") == strike - 0.5
        and m.get("rules_secondary")
    )
    rule = (text, m.get("rules_secondary"), m.get("strike_type")) if valid else None
    return identity, strike, rule


def selection(event, at, markets, bars, fees):
    by_player = defaultdict(list)
    for m in markets:
        d = descriptor(m)
        if d:
            player, k, rule = d
            by_player[player].append((k, m["ticker"], rule, quote(bars.get(m["ticker"]), at)))
    choices = []
    audit = {
        "rule_consistent_triples": 0,
        "three_fresh_books": 0,
        "comparable_triples": 0,
        "best_discount_cents": None,
    }
    for group in by_player.values():
        ladder = sorted(group, key=lambda x: (x[0], x[1]))
        strikes = [x[0] for x in ladder]
        if len(set(strikes)) != len(strikes):
            continue
        neighbors = [(at, x[3]) if x[3] else None for x in ladder]
        for i in range(1, len(ladder) - 1):
            k, t, rule, b = ladder[i]
            if not rule or not (rule == ladder[i - 1][2] == ladder[i + 1][2]):
                continue
            audit["rule_consistent_triples"] += 1
            if not all(neighbors[i - 1 : i + 2]):
                continue
            audit["three_fresh_books"] += 1
            estimate = neighbor_estimate(neighbors, strikes, i, True)
            if estimate is None:
                continue
            audit["comparable_triples"] += 1
            f = fee(fees, event, at, b[1], False)
            if f is None:
                return {}, {}, audit, "missing fee"
            choices.append(
                {
                    "ticker": t,
                    "bid": b[0],
                    "ask": b[1],
                    "spread": round(b[1] - b[0], 6),
                    "decision_fee": f,
                    "estimate": estimate,
                    "discount": estimate - b[1] - f,
                    "lower": ladder[i - 1][1],
                    "higher": ladder[i + 1][1],
                }
            )
    if choices:
        audit["best_discount_cents"] = max(r["discount"] for r in choices)
    candidates = sorted(
        (r for r in choices if r["discount"] >= 3), key=lambda r: (-r["discount"], r["ticker"])
    )
    if not candidates:
        return {}, {}, audit, "no discount" if choices else "no fresh comparable triple"
    c = candidates[0]
    matches = [
        r for r in choices if r != c and abs(r["ask"] - c["ask"]) <= 5 and abs(r["spread"] - c["spread"]) <= 2
    ]
    control = min(
        matches,
        key=lambda r: (abs(r["ask"] - c["ask"]), abs(r["spread"] - c["spread"]), r["ticker"]),
        default={},
    )
    return c, control, audit, "selected"


def flow(trades, placed):
    sizes = defaultdict(Decimal)
    for t in trades:
        if placed - 3600 <= t["ts"] < placed and not t["block"]:
            sizes[t["side"]] += Decimal(str(t["size"]))
    total = sum(sizes.values())
    passed = (
        None if any(k not in ("yes", "no") for k in sizes) else total >= 10 and 3 * sizes["yes"] >= 2 * total
    )
    return float(total), float(sizes["yes"]), passed


def crossed(trades, side, bid, arrival, end):
    volume = Decimal(0)
    opposite = {"yes": "no", "no": "yes"}[side]
    for t in trades:
        if t["block"] or not arrival < t["ts"] < end or t[side] >= bid:
            continue
        if t["side"] not in ("yes", "no"):
            raise ValueError("missing trade direction")
        if t["side"] == opposite:
            volume += Decimal(str(t["size"]))
            if volume >= 1:
                return t
    return None
