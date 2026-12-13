"""One-contract NBA timeout and ordinary-play leader paper trial on fresh recorded games."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from paper.gasoline import market_details
from paper.game_trial import RETRY_ERRORS, fees, run_recording
from paper.ledger import scan_game_recordings
from paper.rules import nba_close_leader
from paper.trader import OUT
from research.api_cost import ROOT, timestamp
from research.three_signal_backtest import QKEYS, cash_stats, grade_arm

FILE = "nba-timeout-leader.json"
RAW = ROOT / "data/raw/live-games"
SERIES = "KXNBAGAME"
ARMS = ("timeout", "ordinary")
CENTRAL = ZoneInfo("America/Chicago")


def observe(game, row, ref):
    legs = game.setdefault("legs", {})
    at, qt = row["ts"], row.get("quote_ts")
    listings = [m for m in (row, row.get("other")) if m]
    for leg in legs.values():
        if "quote_ts" in leg or qt is None or not leg["signal_ts"] < qt <= at:
            continue
        leg.update(quote_ts=qt, quote_row=ref)
        if qt-leg["signal_ts"] > 30:
            leg["status"] = "late"
            continue
        # Freeze the first listing even if identity lookup or a public read must be retried.
        leg["books"] = {m["ticker"]: {k: m["quote"].get(k) for k in QKEYS} for m in listings}
        leg.update(status="quoted", next_check=qt+16)

    signal = nba_close_leader(row["state"], at)
    if signal is None:
        return
    arm, leader, clock = signal
    if arm in legs:
        return
    state = row["state"]
    legs[arm] = {"status": "waiting", "signal_ts": at, "signal_row": ref, "leader": leader,
                 "clock": clock, "score_home_away": [state["home_points"], state["away_points"]],
                 "last_event_created_ts": state["last_event_created_ts"], "last_event_is_timeout": arm == "timeout",
                 "listed_at_signal": {m["ticker"]: m.get("yes") for m in listings}}


def identities(api, event):
    matches = [m for m in api.pages("/milestones", "milestones", related_event_ticker=event, limit=100)
               if m.get("details", {}).get("main_game_event_ticker") == event
               and event in (m.get("primary_event_tickers") or [])]
    if len(matches) != 1:
        raise ValueError(f"Expected one game milestone for {event}")
    milestone = matches[0]
    data = api.get("/events/"+event, with_nested_markets="true")["event"]
    if data["event_ticker"] != event:
        raise ValueError("Event identity mismatch")
    teams = {}
    for side in ("home", "away"):
        team_id = milestone["details"][side+"_team_id"]
        markets = [m for m in data["markets"] if m["event_ticker"] == event
                   and (m.get("custom_strike") or {}).get("basketball_team") == team_id and team_id]
        if len(markets) != 1:
            raise ValueError(f"Missing unique {side} team market for {event}")
        m = markets[0]
        teams[side] = {"id": team_id, "ticker": m["ticker"], "created": m["created_time"]}
    if teams["home"]["id"] == teams["away"]["id"]:
        raise ValueError("Team identities coincide")
    overrides = {k: data[k] for k in ("fee_type_override", "fee_multiplier_override") if data.get(k) is not None}
    return {"milestone": milestone["id"], "teams": teams, "fee_overrides": overrides}


def check_leg(api, event, game, leg, now):
    if "identity" not in game:
        game["identity"] = identities(api, event)
    team = game["identity"]["teams"][leg["leader"]]
    ticker = team["ticker"]
    if ticker not in leg["listed_at_signal"] or timestamp(team["created"]) > leg["signal_ts"]:
        leg.update(status="team not listed at signal")
        return
    leg["ticker"] = ticker
    book = leg["books"].get(ticker)
    if book is None:
        leg.update(status="market missing")
        return
    market = market_details(api, ticker)
    if (market["ticker"] != ticker or market["event_ticker"] != event
            or (market.get("custom_strike") or {}).get("basketball_team") != team["id"]):
        raise ValueError(f"Market identity changed for {ticker}")
    # A provisional tape read can be incomplete. Recheck the original 15-second window at settlement.
    if leg["status"] == "pending" and market.get("status") not in ("settled", "finalized"):
        leg["next_check"] = now+120
        return
    schedule = fees(api, event, game["identity"]["fee_overrides"])
    result = grade_arm(api, {"event": event, "quote_ts": leg["quote_ts"]}, market, book, schedule, now)
    leg.update(result=result, status=result["status"])
    if result["status"] == "pending":
        leg["next_check"] = now+120


def step(state, raw, api, now):
    changed = scan_game_recordings(state, raw, (SERIES+"-",), observe)
    for event, game in state["games"].items():
        for leg in game.get("legs", {}).values():
            if leg["status"] == "waiting" and now > leg["signal_ts"]+30:
                leg["status"] = "missing quote"
                changed = True
            if leg["status"] not in ("quoted", "pending") or now < leg["next_check"]:
                continue
            try:
                check_leg(api, event, game, leg, now)
                leg.pop("lookup_error", None)
            except RETRY_ERRORS as exc:
                leg.update(lookup_error=f"{type(exc).__name__} {exc}".strip()[:240], next_check=now+60)
            changed = True
    return changed


def complete(leg):
    return leg["status"] not in ("waiting", "quoted", "pending")


def settled(leg, trade_required=True):
    return leg["status"] == "settled" and (not trade_required or leg["result"]["tape"]["supported"])


def totals(legs, trade_required):
    return cash_stats([leg["result"] for leg in legs if settled(leg, trade_required)],
                      sum(complete(leg) for leg in legs))


def summary(state):
    print(f"NBA Q4 leader paper trial since {datetime.fromtimestamp(state['started'], CENTRAL):%F %T %Z}, "
          f"{len(state['games'])} new games observed")
    for arm in ARMS:
        legs = [g["legs"][arm] for g in state["games"].values() if arm in g.get("legs", {})]
        dates = {datetime.fromtimestamp(leg["signal_ts"], CENTRAL).date() for leg in legs}
        counts = Counter(leg["status"] for leg in legs)
        print(f"{arm} leader: {len(legs)} signals on {len(dates)} dates, {dict(counts)}")
        awaiting = sum(leg["status"] == "pending" and leg["result"]["tape"]["supported"] for leg in legs)
        retries = sum("lookup_error" in leg for leg in legs)
        if awaiting or retries:
            print(f"  {awaiting} trade-supported entries awaiting settlement, {retries} public lookups retrying")
        for label, require in (("trade-supported", True), ("displayed ask", False)):
            t = totals(legs, require)
            roi = "pending" if t["roi_pct"] is None else f"{t['roi_pct']:+.2f}%"
            per_game = t["net_cents_per_opportunity"]
            per_game = "pending" if per_game is None else f"{per_game:+.2f}¢"
            print(f"  {label}: {t['entries']} settled entries, net ${t['net_usd']:+.4f}, ROI {roi}, "
                  f"{per_game} per completed signal")
    paired = [g["legs"] for g in state["games"].values()
              if all(arm in g.get("legs", {}) and complete(g["legs"][arm]) for arm in ARMS)]
    if paired:
        for label, require in (("trade-supported", True), ("displayed ask", False)):
            t, c = [totals([p[a] for p in paired], require) for a in ARMS]
            print(f"  {len(paired)} common games, {label} timeout minus ordinary: "
                  f"${t['net_usd']-c['net_usd']:+.4f}")


def report(directory):
    path = Path(directory)/FILE
    if path.exists():
        summary(json.loads(path.read_bytes()))
    else:
        print("NBA timeout paper enrollment has not opened.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "report"))
    parser.add_argument("--dir", type=Path, default=OUT)
    args = parser.parse_args()
    if args.command == "report":
        report(args.dir)
        return
    run_recording(args.dir/FILE, RAW, step, "NBA timeout leader and ordinary-play control", contracts_per_arm=1)


if __name__ == "__main__":
    main()
