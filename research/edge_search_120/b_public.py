"""Build a minimum-size, cutoff-routed public exchange extract for frozen weather checkpoints."""

import argparse
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from datetime import time as clocktime

from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import ASOF, dt
from research.edge_search_120.b_common import (
    CACHE,
    FIRST,
    LAST,
    OUT,
    SERIES,
    days,
    dump,
    event,
    load,
)
from research.edge_search_120.pacing import before_public_get


# Pace actual Kalshi network access, including retry requests. Cache reads need no delay.
class Reader(Public):
    def __init__(self):
        self.previous = 0.0
        before_public_get()
        super().__init__(CACHE / "kalshi")
        self.client.event_hooks["request"].append(self.pace)

    def pace(self, request):
        time.sleep(max(0, self.previous + 1.05 - time.monotonic()))
        before_public_get()
        self.previous = time.monotonic()


def listed(api):
    expected = {event(s, d) for s in SERIES for d in days()}
    lower = int(datetime.combine(FIRST, clocktime(0), UTC).timestamp())
    upper = int(
        datetime.combine(LAST + timedelta(days=1), clocktime(13), UTC).timestamp()
    )
    cutoff = dt(api.cut["market_settled_ts"])
    result = defaultdict(dict)
    keys = (
        "event_ticker",
        "ticker",
        "market_type",
        "open_time",
        "close_time",
        "strike_type",
        "floor_strike",
        "cap_strike",
        "yes_sub_title",
        "rules_primary",
        "rules_secondary",
        "expiration_value",
        "settlement_ts",
        "settlement_value_dollars",
        "fee_waiver_expiration_time",
        "price_level_structure",
    )
    fees = {}
    for s in sorted(SERIES):
        series = api.get("/series/" + s)["series"]
        changes = api.get(
            "/series/fee_changes", series_ticker=s, show_historical="true"
        )["series_fee_change_arr"]
        fees[s] = {
            k: series.get(k)
            for k in (
                "fee_type",
                "fee_multiplier",
                "contract_terms_url",
                "settlement_sources",
                "contract_url",
            )
        }
        fees[s]["changes"] = changes
        # Discovery by time range is complete on one partition only when the entire
        # window is newer than the settlement cutoff. Strip any out-of-scope target.
        paths = ["/markets"] if lower >= cutoff else ["/historical/markets", "/markets"]
        for path in paths:
            for m in api.pages(
                path,
                "markets",
                series_ticker=s,
                min_close_ts=lower,
                max_close_ts=upper,
                limit=1000,
            ):
                e, t = m["event_ticker"], m["ticker"]
                if e not in expected or (
                    m.get("settlement_ts") and dt(m["settlement_ts"]) < cutoff
                ) != (path.startswith("/historical")):
                    continue
                result[e][t] = {k: m.get(k) for k in keys}
    # Event requests close listing holes for early-closing and delayed contracts.
    for e in sorted(expected - result.keys()):
        d = datetime.strptime(e.split("-")[1], "%y%b%d").replace(tzinfo=UTC).timestamp()
        ms = api.markets(e, d)
        result[e] = {t: {k: m.get(k) for k in keys} for t, m in ms.items()}
    fees["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"] in expected
    ]
    assert all(
        m["settlement_ts"] and dt(m["settlement_ts"]) <= ASOF
        for ms in result.values()
        for m in ms.values()
    )
    dump(OUT / "listings.json.gz", {"markets": result, "fees": fees, "cutoff": api.cut})
    dump(OUT / "listing-requests.json.gz", api.requests)
    print("listings", len(result), sum(map(len, result.values())), flush=True)


def threshold(m, st, kind, d):
    if m.get("market_type") != "binary" or not m.get("rules_secondary"):
        return None
    p = m.get("rules_primary") or ""
    if (
        "maximum temperature" if kind == "B1" else "minimum temperature"
    ) not in p.lower() or "CLI" + st not in p:
        return None
    if (
        "the weather company" not in p.lower()
        and "national weather service" not in p.lower()
    ):
        return None
    if d.strftime("%b ") + str(d.day) + d.strftime(", %Y") not in p:
        return None
    k = m["strike_type"]
    floor = m.get("floor_strike")
    cap = m.get("cap_strike")
    if any(v != int(v) for v in (floor, cap) if v is not None):
        return None
    if k == "less" and cap is not None:
        return None, int(cap) - 1
    if k == "greater" and floor is not None:
        return int(floor) + 1, None
    if k == "between" and floor is not None and cap is not None:
        return int(floor), int(cap)
    return None


def choose(event_id, wx, ms):
    s, ds = event_id.split("-")
    d = datetime.strptime(ds, "%y%b%d").date()
    w = wx.get("obs")
    if not ms:
        return {}, None, "missing market listing"
    if not w:
        return {}, None, "missing issued weather observation"
    decision = wx["decision"]
    opens = {
        t: m
        for t, m in ms.items()
        if dt(m["open_time"]) <= decision < dt(m["close_time"])
    }
    if not opens:
        return {}, None, "no listed open contracts"
    bounds = {t: threshold(m, SERIES[s], wx["kind"], d) for t, m in opens.items()}
    if None in bounds.values():
        return {}, None, "unverified contract specification"
    if wx["kind"] == "B1":
        options = [
            (-hi, t)
            for t, (_, hi) in bounds.items()
            if hi is not None and hi <= w["maximum"] - 2
        ]
    else:
        options = [
            (lo, t)
            for t, (lo, _) in bounds.items()
            if lo is not None and w["min_F"] + 2 <= lo <= w["spot_F"]
        ]
    if not options:
        return bounds, None, "no qualifying listed temperature band"
    return bounds, min(options)[1], "eligible"


def possible(kind, w, bound):
    lo, hi = bound
    return (
        hi is None or hi >= w["maximum"]
        if kind == "B1"
        else lo is None or lo <= w["min_F"]
    )


def quote_data(bar, at):
    if not bar or bar["end"] != at:
        return None, "missing minute"
    bid, ask = bar["bid"], bar["ask"]
    if bid is None or ask is None:
        return None, "missing side"
    if not (0 < bid < ask < 100):
        return None, "one-sided or crossed"
    if not bar["active"]:
        return None, "unverified freshness"
    return {
        "ask": round(100 - bid, 6),
        "bid": round(100 - ask, 6),
        "spread": round(ask - bid, 6),
    }, "fresh quote"


def choose_control(kind, obs, bounds, decision, at, t):
    c = quote_data(decision.get(t), at)[0]
    if not c:
        return None
    options = []
    for other, bounds_ in bounds.items():
        if other == t or not possible(kind, obs, bounds_):
            continue
        q = quote_data(decision.get(other), at)[0]
        if q:
            diff = abs(q["ask"] - c["ask"])
            sd = abs(q["spread"] - c["spread"])
            if diff <= 5.0000001 and sd <= 2.0000001:
                options.append((diff, sd, other))
    return min(options)[2] if options else None


def quotes(api):
    from research.edge_discovery.rules import fee

    wx = load(OUT / "weather-inputs.json.gz")
    listings = load(OUT / "listings.json.gz")
    fees = listings["fees"]
    result = {}
    for ix, e in enumerate(
        sorted(wx, key=lambda e: (datetime.strptime(e.split("-")[1], "%y%b%d"), e))
    ):
        meta = wx[e]
        at = meta["decision"]
        ms = listings["markets"][e]
        bounds, t, status = choose(e, meta, ms)
        r = result[e] = {
            "status": status,
            "bounds": bounds,
            "ticker": t,
            "decision": {},
            "arrival": {},
            "prints": {},
            "control": None,
        }
        if t:
            # Get all eligible controls together, with a common end minute.
            wanted = [t] + [
                o
                for o, b in bounds.items()
                if o != t and possible(meta["kind"], meta["obs"], b)
            ]
            decision = r["decision"] = api.bars({o: ms[o] for o in wanted}, at, at)
            c = quote_data(decision.get(t), at)[0]
            if not c:
                continue
            f = fee(fees, e, at, c["ask"], False)
            if f is None or c["ask"] + f > 98:
                continue
            control = r["control"] = choose_control(
                meta["kind"], meta["obs"], bounds, decision, at, t
            )
            chosen = {}
            for o in [t, control]:
                if not o:
                    continue
                q = quote_data(decision.get(o), at)[0]
                f = fee(fees, e, at, q["ask"], False)
                if (
                    f is not None
                    and q["ask"] + f <= 98
                    and dt(ms[o]["close_time"]) > at + 60
                ):
                    chosen[o] = ms[o]
            if chosen:
                arrival = r["arrival"] = api.bars(chosen, at + 60, at + 60)
                for o in chosen:
                    q, _ = quote_data(arrival.get(o), at + 60)
                    old = quote_data(decision[o], at)[0]
                    if (
                        q
                        and q["ask"] + fee(fees, e, at + 60, q["ask"], False)
                        <= old["ask"] + fee(fees, e, at, old["ask"], False) + 1e-8
                    ):
                        r["prints"][o] = api.trades(
                            o, at + 60, min(dt(ms[o]["close_time"]), at + 120)
                        )
        if ix and ix % 100 == 0:
            print("events", ix, "/", len(wx), flush=True)
    dump(OUT / "quote-inputs.json.gz", result)
    dump(OUT / "quote-requests.json.gz", api.requests)
    print("finished", len(result), len(api.requests), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["list", "quotes"])
    stage = parser.parse_args().stage
    assert (OUT / "owned-inventory.json.gz").exists()
    api = Reader()
    try:
        (listed if stage == "list" else quotes)(api)
    finally:
        api.client.close()
