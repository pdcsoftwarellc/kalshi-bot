"""Price the selector's only changed pick and reconcile the three matched controls."""

import json
from datetime import datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime

from .common import OUT, RAW, ROOT, write


def build():
    with (ROOT / "research/results/2026-12-02-web-sources.json").open() as f:
        archive = json.load(f)["trace"]
    with (ROOT / "data/paper/injury-paper.json").open() as f:
        recorded = json.load(f)["events"]
    rows = json.loads((OUT / "nba-selector.json").read_text())
    result = []
    for r in rows:
        base = {
            "day": r["day"],
            "injured": r["out"],
            "control": r["control"],
            "role_samples": r["absent_games"],
        }
        if not r["ranking"]:
            event = next(
                e
                for e in recorded.values()
                if e["day"] == r["day"] and e["out"] == r["out"]
            )
            assert (
                event["teammate"] == r["control"]
                and event["reason"] == "no opposing trade through limit"
            )
            result.append(
                dict(
                    **base,
                    candidate=None,
                    decision="no prior absence",
                    control_cap=event["cap"],
                    candidate_fills=0,
                    control_fills=0,
                )
            )
            continue
        player = r["ranking"][0]["player"]
        assert r["day"] == "2026-11-28" and player == "Tristan da Silva"
        release = int(parsedate_to_datetime(archive["last_modified"]).timestamp())
        at = release - release % 60
        listing = json.loads((RAW / "orlando-listings.json").read_text())
        names = {
            m["ticker"]
            for m in listing["markets"]
            if m["yes_sub_title"].split(":")[0] == player
            and datetime.fromisoformat(m["open_time"]).timestamp() < release
        }
        bars = json.loads((RAW / "orlando-bars.json").read_text())["markets"]
        assert names.issubset({m["market_ticker"] for m in bars})
        eligible = []
        for m in bars:
            if m["market_ticker"] not in names:
                continue
            times = {b["end_period_ts"]: b for b in m["candlesticks"]}
            if at not in times:
                continue
            quotes = [
                (
                    Decimal(times[t]["yes_bid"]["close_dollars"]) * 100,
                    Decimal(times[t]["yes_ask"]["close_dollars"]) * 100,
                )
                for t in (at, at + 300)
                if t in times
            ]
            bid, ask = quotes[0]
            if 0 < bid < ask < 100 and ask - bid <= 5:
                eligible.append((abs((bid + ask) / 2 - 50), m["market_ticker"], quotes))
        _, ticker, quotes = min(eligible)
        assert ticker.endswith("-10") and len(quotes) == 2
        post_bid, cap = quotes[1]
        assert cap - quotes[0][1] <= 2 and cap - post_bid <= 5
        proof = json.loads((RAW / "orlando-trades.json").read_text())
        assert proof == {"cursor": "", "trades": []} and archive["prints"] == 0
        result.append(
            dict(
                **base,
                candidate=player,
                ticker=ticker,
                eligible_strikes=len(eligible),
                listed_strikes=len(names),
                pre_ask=float(quotes[0][1]),
                cap=float(cap),
                decision="no prints in either order window",
                control_cap=archive["quotes"][archive["selected"]]["post"][1],
                candidate_fills=0,
                control_fills=0,
            )
        )
    write("nba-paired.json", result)
    return result


if __name__ == "__main__":
    build()
