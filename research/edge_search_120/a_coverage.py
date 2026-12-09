"""Outcome-blind timing coverage on the originally selected fixture minute."""

from collections import Counter
from datetime import datetime, timezone
import json
from statistics import median

from research.edge_search_120.a_source import END, RESULT, SERIES, load, save, stamp
from research.edge_search_120.a_replay import active_quote, build_intents, valid_bar


def run():
    manifests = {}
    for group in SERIES:
        bars = load(RESULT / group / "minutes.json.gz")
        market = load(RESULT / group / "listings.json.gz")
        tape = load(RESULT / group / "trade_windows.json.gz")
        indexed = {r["game"]: r for r in build_intents(group)}
        event_inventory = []
        for game, e in sorted(market.items(), key=lambda row: (row[1]["day"], row[0])):
            selection = indexed.get(game, {})
            entry = {
                "game": game,
                "date": e["day"],
                "partial": e["day"] > END.isoformat(),
                "split": selection.get("split", "partial"),
                "eligible": selection.get("eligible", False),
                "selection_reason": selection.get("reason"),
                "sources": {},
            }
            for role in ("default", "alt"):
                m = e[role]
                t = m["ticker"] if m else None
                entry["sources"][role] = {
                    "series": SERIES[group][role == "alt"],
                    "event": e[role + "_event"]["event_ticker"]
                    if e[role + "_event"]
                    else None,
                    "ticker": t,
                    "candles_requested": bool(t and t in bars),
                    "returned_minutes": len(bars.get(t, [])),
                    "trade_window_requested": bool(t and t in tape),
                    "returned_trades": len(tape.get(t, [])) if t in tape else None,
                }
            event_inventory.append(entry)
        manifests[group] = {
            "events": event_inventory,
            "by_date": {
                d: dict(
                    Counter(
                        (
                            "eligible"
                            if e["eligible"]
                            else "partial"
                            if e["partial"]
                            else "ineligible"
                        )
                        for e in event_inventory
                        if e["date"] == d
                    )
                )
                for d in sorted({e["date"] for e in event_inventory})
            },
        }
        lengths = {}
        for split in ("development", "holdout"):
            output = []
            for r in build_intents(group):
                if not r["eligible"] or r["split"] != split:
                    continue
                at = r["decision"]
                a = market[r["game"]]["alt"]
                rec = {
                    "game": r["game"],
                    "day": r["day"],
                    "decision_utc": datetime.fromtimestamp(
                        at, timezone.utc
                    ).isoformat(),
                    "rule_terms": r["rules_compatible"],
                    "selection_reason": r["reason"],
                }
                output.append(rec)
                if not a:
                    rec["quote_status"] = "not_listed"
                    continue
                t = a["ticker"]
                prices = {b[0]: b for b in bars.get(t, [])}
                b = prices.get(at)
                if at - 60 < stamp(a["open_time"]):
                    klass = "not_yet_open"
                elif at >= stamp(a["close_time"]):
                    klass = "already_closed"
                elif b is None:
                    klass = "no_candle_in_decision_minute"
                elif not valid_bar(b):
                    klass = "one_sided_locked_or_invalid"
                elif b[4] - b[1] > 10:
                    klass = "spread_above_10"
                elif active_quote(b):
                    klass = "active_two_sided_in_minute"
                else:
                    klass = "unchanged_two_sided_no_volume"
                rec["quote_status"] = klass
                recent = [
                    ts
                    for ts, q in prices.items()
                    if at - 3600 <= ts < at and active_quote(q)
                ]
                later = [
                    ts
                    for ts, q in prices.items()
                    if at < ts <= at + 3600 and active_quote(q)
                ]
                rec["prior_active_minutes_ago"] = (
                    None if not recent else (at - max(recent)) // 60
                )
                rec["next_active_minutes_later"] = (
                    None if not later else (min(later) - at) // 60
                )
            # Only archived response availability, no prices/P&L needed for this timing audit.
            prior = [
                r["prior_active_minutes_ago"]
                for r in output
                if r.get("prior_active_minutes_ago") is not None
            ]
            nxt = [
                r["next_active_minutes_later"]
                for r in output
                if r.get("next_active_minutes_later") is not None
            ]
            lengths[split] = {
                "rows": output,
                "states": Counter(r["quote_status"] for r in output),
                "seen_within_preceding_hour": len(prior),
                "seen_within_following_hour": len(nxt),
                "median_prior_lag_min_conditional": median(prior) if prior else None,
                "median_later_wait_min_conditional": median(nxt) if nxt else None,
            }
        (RESULT / group / "minute_coverage.json").write_text(
            json.dumps(lengths, indent=2) + "\n"
        )
        print(
            group,
            [
                (
                    s,
                    x["states"],
                    x["seen_within_preceding_hour"],
                    x["seen_within_following_hour"],
                )
                for s, x in lengths.items()
            ],
        )
    save(
        RESULT / "a_inventory" / "coverage_manifest.json.gz",
        {
            "studies": manifests,
            "protocol": "a_protocol_20261208T0056Z.md",
            "recorder": "The existing game recorder monitored winner series of US sports and tennis; no matching direct soccer books or orders in snapshot 169e1c8d. Heartbeats cannot establish historical liquidity on these contracts.",
        },
    )


if __name__ == "__main__":
    run()
