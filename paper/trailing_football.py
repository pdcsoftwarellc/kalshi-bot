"""One-contract paper trial for a fourth-quarter NFL or college football trailer out of timeouts."""

import argparse
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path
import time
from zoneinfo import ZoneInfo

import httpx

from paper.gasoline import market_details
from paper.ledger import ledger_writer, scan_game_recordings
from paper.nhl import observe_quote, team_ticker
from paper.trader import Api, OUT
from research.api_cost import ROOT, save, timestamp


RAW = ROOT / "data/raw/live-games"
FILE = "trailing-football.json"
SERIES = ("KXNFLGAME-", "KXNCAAFGAME-")
ARMS = ("trailer", "leader")
CENTRAL = ZoneInfo("America/Chicago")


def trailing_side(state):
    if (state.get("status") != "inprogress" or state.get("quarter") != 4
            or state.get("live_data_delayed") is True):
        return None
    clock = state.get("clock")
    if not isinstance(clock, str):
        return None
    minutes, has_minutes, seconds = clock.partition(":")
    try:
        remainder = float(seconds if has_minutes else minutes)
        left = 60 * int(minutes) + remainder if has_minutes else remainder
    except ValueError:
        return None
    if not (0 <= remainder < 60 and 0 < left <= 900):
        return None
    home, away = state.get("home_points"), state.get("away_points")
    if type(home) is not int or type(away) is not int or min(home, away) < 0:
        return None
    if not 1 <= abs(home - away) <= 8:
        return None
    trailer, leader = ("away", "home") if home > away else ("home", "away")
    out = state.get(f"{trailer}_timeouts_remaining")
    remaining = state.get(f"{leader}_timeouts_remaining")
    if type(out) is int and out == 0 and type(remaining) is int and 1 <= remaining <= 3:
        return trailer
    return None


def observe(game, row, ref):
    if "legs" in game:
        quote_ts = row.get("quote_ts")
        if quote_ts is None or not game["signal_ts"] < quote_ts <= row["ts"]:
            return
        for leg in game["legs"].values():
            if leg["status"] not in ("waiting", "missing quote"):
                continue
            # A recorder batch may reach disk after the deadline. Use its recorded receipt time.
            leg["status"] = "waiting"
            observe_quote(leg, row, ref)
            if leg["status"] == "usable":
                price = Decimal(str(leg["listing"]["yes_ask_dollars"]))
                cost = (price + Decimal(".07") * price * (1 - price)).quantize(
                    Decimal(".0001"), rounding=ROUND_CEILING)
                leg.update(status="paper open", contracts=1, price=str(price), cost=str(cost),
                           estimated_fee=str(cost - price), next_settlement_check=quote_ts + 300)
        return
    state = row["state"]
    trailer = trailing_side(state)
    if trailer is None:
        return
    sides = {"trailer": trailer, "leader": "away" if trailer == "home" else "home"}
    game.update(signal_ts=row["ts"], signal_row=ref,
                state={k: state[k] for k in ("quarter", "clock", "home_points", "away_points",
                                             "home_timeouts_remaining", "away_timeouts_remaining")})
    game["legs"] = {
        arm: dict(team=side, ticker=team_ticker(row, side), signal_ts=row["ts"], status="waiting")
        for arm, side in sides.items()
    }


def scan(state, raw):
    return scan_game_recordings(state, raw, SERIES, observe)


def settle(leg, market, now):
    if market.get("ticker") != leg["ticker"]:
        raise ValueError("Settlement ticker mismatch")
    if market.get("status") not in ("settled", "finalized") or not market.get("settlement_ts"):
        leg["next_settlement_check"] = now + 300
        return
    if not timestamp(market["open_time"]) <= leg["quote_ts"] < timestamp(market["close_time"]):
        leg.update(status="void outside trading hours", market_close=market["close_time"])
        return
    payout = Decimal(market["settlement_value_dollars"])
    if not payout.is_finite() or not 0 <= payout <= 1:
        raise ValueError("Invalid settlement payout")
    leg.update(status="settled", settlement_ts=market["settlement_ts"], payout=str(payout),
               net=str(payout - Decimal(leg["cost"])))


def step(state, raw, api, now):
    changed = scan(state, raw)
    for game in state["games"].values():
        for leg in game.get("legs", {}).values():
            if leg["status"] == "waiting" and now > leg["signal_ts"] + 30:
                leg["status"] = "missing quote"
                changed = True
            if leg["status"] == "paper open" and now >= leg["next_settlement_check"]:
                try:
                    settle(leg, market_details(api, leg["ticker"]), now)
                    leg.pop("settlement_error", None)
                except (httpx.HTTPError, KeyError, TypeError, ArithmeticError, ValueError, RuntimeError) as exc:
                    leg.update(settlement_error=str(exc)[:200], next_settlement_check=now + 120)
                changed = True
    return changed


def summary(state, now):
    signals = [g for g in state["games"].values() if "legs" in g]
    dates = {datetime.fromtimestamp(g["signal_ts"], CENTRAL).date() for g in signals}
    print(f"Football paper | NFL and college | {len(state['games'])} games observed | "
          f"{len(signals)} signals across {len(dates)} Central dates")
    for arm in ARMS:
        legs = [g["legs"][arm] for g in signals]
        counts = Counter("missing quote" if leg["status"] == "waiting" and now > leg["signal_ts"] + 30
                         else leg["status"] for leg in legs)
        done = [leg for leg in legs if leg["status"] == "settled"]
        cost = sum((Decimal(leg["cost"]) for leg in done), Decimal(0))
        net = sum((Decimal(leg["net"]) for leg in done), Decimal(0))
        roi = f"{100 * net / cost:+.2f}%" if cost else "pending"
        misses = len(legs) - len(done) - counts["paper open"] - counts["waiting"]
        print(f"{arm}: {counts['paper open']} open, {len(done)} settled, "
              f"{misses} misses, {counts['waiting']} awaiting quote | net ${net:+.4f}, ROI {roi}")
    pairs = [g["legs"] for g in signals if all(leg["status"] == "settled" for leg in g["legs"].values())]
    if pairs:
        for arm in ARMS:
            cost = sum(Decimal(p[arm]["cost"]) for p in pairs)
            net = sum(Decimal(p[arm]["net"]) for p in pairs)
            print(f"{arm} on {len(pairs)} paired settlements: net ${net:+.4f}, ROI {100*net/cost:+.2f}%")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "report"))
    parser.add_argument("--dir", type=Path, default=OUT)
    args = parser.parse_args()
    file = args.dir / FILE
    if args.command == "report":
        if file.exists():
            summary(json.loads(file.read_text()), time.time())
        else:
            print("Trailing football paper has not started.")
        return
    with ledger_writer(file):
        state = (json.loads(file.read_text()) if file.exists() else
                 dict(started=time.time(), games={}, fill_model="One YES at first sized ask; standard taker fee estimated."))
        save(file, state)
        api = Api(per_second=2)
        print(f"Trailing football paper running. Enrollment opened {datetime.fromtimestamp(state['started'], UTC).isoformat()}.",
              flush=True)
        while True:
            if step(state, RAW, api, time.time()):
                save(file, state)
            time.sleep(2)


if __name__ == "__main__":
    main()
