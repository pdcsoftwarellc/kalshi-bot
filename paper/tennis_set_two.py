"""One-contract set-two match favorite paper trial and its equal-or-fewer-chances control."""
import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path

from paper.game_trial import RETRY_ERRORS, fees, run_recording
from paper.ledger import scan_game_recordings
from paper.trader import OUT
from research.tennis_fact_coverage import CENTRAL, RAW, TOURS, frame, signs
from research.three_signal_backtest import QKEYS, cash_stats, dt, filled, grade_arm

FILE = "tennis-set-two-favorite.json"
PREFIXES = tuple(sorted(t+"-" for t in TOURS))
GROUPS = {"break_chances": "More break chances (rule)", "equal_or_fewer": "Equal or fewer (control)"}
OPEN = {"waiting", "quoted", "pending"}


def favorite_book(record):
    """Select the favorite from the frozen pair, using only information known at quote receipt."""
    at = record.get("quote_ts")
    if at is None or at-record["signal_ts"] > 30:
        return None, "no timely quote"
    books = record.get("books", {})
    if len(books) != 2 or set(books) != set(record["listed"]):
        return None, "missing paired books"
    mid_sums = {}
    for ticker, q in books.items():
        try:
            bid, ask, bs, az = [Decimal(str(q[k])) for k in QKEYS]
            if not (all(x.is_finite() for x in (bid, ask, bs, az)) and 0 < bid < ask < 1 and bs > 0 and az >= 1):
                return None, "invalid paired books"
        except InvalidOperation:
            return None, "invalid paired books"
        mid_sums[ticker] = bid+ask
    if len(set(mid_sums.values())) != 2:
        return None, "tied midpoints"
    return max(mid_sums, key=mid_sums.get), "quoted"


def grade_favorite(api, record, chosen, meta, schedule, asof):
    books = record["books"]
    event, at = record["event"], record["quote_ts"]
    markets = {m["ticker"]: m for m in meta["markets"]}
    if (meta["event_ticker"] != event or set(markets) != set(books)
            or any(m["event_ticker"] != event for m in markets.values())):
        raise ValueError(f"Event market pair mismatch for {event}")
    for key in ("fee_multiplier_override", "fee_type_override"):
        if meta.get(key) is not None and not any(
                x["event_ticker"] == event and x.get(key) == meta[key] for x in schedule["overrides"]):
            raise ValueError(f"Missing dated {key} for {event}")
    ids = {(m.get("custom_strike") or {}).get("tennis_competitor") for m in markets.values()}
    if ids != set(record["state"]["competitor_ids"]):
        raise ValueError(f"Competitor IDs differ from the recorded match {event}")
    if not all(dt(m["created_time"]) <= record["signal_ts"] and dt(m["open_time"]) <= at < dt(m["close_time"])
               for m in markets.values()):
        return {"status": "outside paired market hours"}
    result = grade_arm(api, record, markets[chosen], books[chosen], schedule, asof)
    result["both_books"] = books
    return result


def observe(match, row, ref):
    at = row["ts"]
    if "signal" in match:
        leg = match["signal"]
        qt = row.get("quote_ts")
        if "quote_ts" in leg or qt is None or not leg["signal_ts"] < qt <= at:
            return
        leg.update(quote_ts=qt, quote_row=ref, quote_record_ts=at, books={
            m["ticker"]: {k: m["quote"].get(k) for k in QKEYS} for m in (row, row.get("other")) if m})
        chosen, leg["status"] = favorite_book(leg)
        if chosen:
            leg.update(ticker=chosen, next_check=qt+16)
        return

    s = row["state"]
    old = match.pop("previous", None)
    cur = frame(s, at, ref)
    if cur is None:
        return
    if (cur["phase"], cur["completed"]) == ("1st_set", 0):
        # Only the immediately preceding eligible frame can establish the set transition.
        match["previous"] = {k: cur[k] for k in ("row", "ts", "ids", "phase", "completed")}
        return
    if (cur["phase"], cur["completed"]) != ("2nd_set", 1):
        return
    for name, i, evidence in signs(old, cur, s, all_set_starts=True):
        ids = cur["ids"]
        match["signal"] = dict(event=row["event"], fact=name, signal_ts=at, signal_row=ref, status="waiting",
            date=datetime.fromtimestamp(at, CENTRAL).date().isoformat(),
            listed={m["ticker"]: m.get("yes") for m in (row, row.get("other")) if m},
            state=dict(target=ids[i], other_id=ids[1-i], competitor_ids=ids,
                       prior_row=old["row"], prior_ts=old["ts"], **evidence))


def check_leg(api, leg, now):
    meta = api.get("/events/"+leg["event"], with_nested_markets="true")["event"]
    markets = {m["ticker"]: m for m in meta["markets"]}
    if leg["status"] == "pending" and markets[leg["ticker"]]["status"] not in ("settled", "finalized"):
        leg["next_check"] = now+120
        return
    overrides = {k: meta[k] for k in ("fee_type_override", "fee_multiplier_override") if meta.get(k) is not None}
    schedule = fees(api, leg["event"], overrides)
    result = grade_favorite(api, leg, leg["ticker"], meta, schedule, now)
    leg.update(result=result, status=result["status"])
    if leg["status"] == "pending":
        leg["next_check"] = now+120


def step(state, raw, api, now):
    changed = scan_game_recordings(state, raw, PREFIXES, observe)
    for match in state["games"].values():
        leg = match.get("signal")
        if not leg:
            continue
        if leg["status"] == "waiting" and now > leg["signal_ts"]+30:
            # The recorder may append its batch later. Its own receipt times govern eligibility.
            leg["status"] = "no timely quote"
            changed = True
        if leg["status"] not in ("quoted", "pending") or now < leg["next_check"]:
            continue
        try:
            check_leg(api, leg, now)
            leg.pop("lookup_error", None)
        except RETRY_ERRORS as exc:
            leg.update(lookup_error=f"{type(exc).__name__} {exc}".strip()[:240], next_check=now+60)
        changed = True
    return changed


def totals(legs, trade_required=True):
    closed = [leg for leg in legs if leg["status"] not in OPEN]
    return cash_stats([l["result"] for l in closed if l["status"] == "settled" and filled(l["result"], trade_required)],
                      len(closed))


def report(directory):
    path = Path(directory)/FILE
    if not path.exists():
        print("Tennis set-two paper enrollment has not opened.")
        return
    state = json.loads(path.read_bytes())
    print(f"Tennis set-two favorite paper trial since {datetime.fromtimestamp(state['started'], CENTRAL):%F %T %Z}; "
          f"{len(state['games'])} new matches observed")
    signals = [m["signal"] for m in state["games"].values() if "signal" in m]
    per_match = []
    for fact, label in GROUPS.items():
        legs = [s for s in signals if s["fact"] == fact]
        statuses = Counter(s["status"] for s in legs)
        waiting = sum(s["status"] == "pending" and s["result"]["tape"]["supported"] for s in legs)
        print(f"{label}: {len(legs)} signals, {len({s['date'] for s in legs})} dates, "
              f"{waiting} supported entries awaiting settlement, {dict(statuses)}")
        errors = [s for s in legs if "lookup_error" in s]
        if errors:
            print(f"  Retrying {len(errors)} public lookups; latest recorded error: {errors[-1]['lookup_error']}")
        for require, mode in ((True, "trade-supported"), (False, "displayed ask")):
            t = totals(legs, require)
            roi = "pending" if t["roi_pct"] is None else f"{t['roi_pct']:+.2f}%"
            print(f"  {mode}: {t['entries']} settled, {t['wins']} wins, net ${t['net_usd']:+.4f}, ROI {roi}")
            if require:
                per_match.append(t["net_cents_per_opportunity"])
    if all(v is not None for v in per_match):
        print(f"Rule minus control: {per_match[0]-per_match[1]:+.2f}¢ per completed signal")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "report"))
    parser.add_argument("--dir", type=Path, default=OUT)
    args = parser.parse_args()
    if args.command == "report":
        report(args.dir)
    else:
        run_recording(args.dir/FILE, RAW, step, "Tennis set-two favorite and control", contracts_per_match=1)


if __name__ == "__main__":
    main()
