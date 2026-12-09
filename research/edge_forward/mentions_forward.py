"""Read-only prospective enrollment, support audit and checkpoint review for mentions."""

import argparse
import csv
import fcntl
import hashlib
import json
import os
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import httpx

from research.edge_discovery.replay import arm, describe, sum_arms, zero
from research.edge_discovery.rules import fee, flow
from research.edge_forward.mentions_forward_public import Public, read, stamp, ts, write

MAIN = Path("/Users/hyperionpett/code/kalshi-bot")
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = MAIN / "research/results/edge-forward/mentions-forward"
DEFAULT_RAW = MAIN / "data/raw/edge-forward-mentions"
SOURCE = MAIN / "data/paper/mentions.json"
ROLES = ("candidate", "control", "mirror")


def observe(state, source, freeze, now):
    allowed = set(source["non_sports_series"])
    registered = state.setdefault("placements", {})
    excluded = set(freeze["excluded_events"])
    boundary = ts(freeze["boundary"])
    excluded.update(r["event"] for r in source["orders"] if r["placed"] <= boundary)
    for e in list(registered):
        if e in excluded:
            del registered[e]
    mirrors = {
        r["ticker"]: r for r in source["orders"] if r["rule"] == "mention_mirror"
    }
    end = state.get("checkpoint_poll", now)
    newids = {
        r["event"]
        for r in source["orders"]
        if r["rule"] == "mention_no"
        and r["placed"] > boundary
        and r["event"] not in excluded
    }
    for r in source["orders"]:
        if (
            r["rule"] != "mention_no"
            or r["event"] not in newids
            or r["family"] == "sports broadcasts"
            or r["ticker"].partition("-")[0] not in allowed
        ):
            continue
        if r["placed"] <= boundary or (
            r["placed"] > end
            and r["event"] not in state.get("checkpoint_event_ids", [])
        ):
            continue
        mid = r.get("yes_mid", 101 - r["price"] - r["spread"] / 2)
        if not 20 <= mid <= 80:
            continue
        e, t = r["event"], r["ticker"]
        terms = registered.setdefault(e, {})
        pair = terms.get(t)
        if pair and pair["id"] != r["id"]:
            if (pair["placed"], pair["id"]) <= (r["placed"], r["id"]):
                continue
            pair = None
        terms[t] = pair or {
            "event": e,
            "ticker": t,
            "date": r["day"],
            "id": r["id"],
            "placed": r["placed"],
            "mid": mid,
            "spread": r["spread"],
            "no": r["price"],
            "seen_at": now,
        }
        o = terms[t]
        if (o["placed"], o["mid"], o["no"], o["spread"]) != (
            r["placed"],
            mid,
            r["price"],
            r["spread"],
        ):
            raise ValueError("Existing placement fields changed")
        m = mirrors.get(t)
        if m:
            if m["event"] != e or m["side"] != "yes":
                raise ValueError("Conflicting mirror")
            if o.get("yes") is not None and (o["yes"], o["mirror_placed"]) != (
                m["price"],
                m["placed"],
            ):
                raise ValueError("Existing mirror fields changed")
            o.update(
                yes=m["price"],
                mirror_placed=m["placed"],
                mirror_id=m["id"],
                paper_yes=m["status"],
                paper_yes_net=m.get("net"),
            )
        live = r.get("live", {})
        o.update(
            paper_no=r["status"],
            paper_no_net=r.get("net"),
            actual_checked=r.get("polled"),
            actual_order_key=(
                hashlib.sha256(live["order_id"].encode()).hexdigest()
                if live.get("order_id")
                else None
            ),
            actual_filled=live.get("filled") if live.get("order_id") else None,
            actual_final="pnl" in live,
            actual_fees=live.get("fees"),
            actual_cost=live.get("cost"),
        )
    state.update(
        excluded_count=len(excluded),
        additional_exclusions=sorted(excluded - set(freeze["excluded_events"])),
        queue_events=sorted({q["event"] for q in source.get("queue", {}).values()}),
        all_postboundary_no_events=len(newids),
    )
    return registered


def ordered(group):
    return sorted(group.values(), key=lambda r: (r["placed"], r["id"], r["ticker"]))[:5]


def acquire_event(api, e, orders, cache, now):
    """Clear mutable acquisition state only after a successful complete query."""
    group = ordered(orders)
    cache["markets"] = api.markets(e, group[0]["placed"])
    cache["listing_at"] = now
    if not cache["markets"]:
        raise ValueError("No event markets on expected public partitions")
    cache["fees"] = api.fees(e)
    for o in group:
        t = o["ticker"]
        m = cache["markets"].get(t)
        if not m:
            continue
        # Freeze a complete postsettlement read; interim windows are provisional.
        old = cache.setdefault("tapes", {}).get(t, {})
        start = o["placed"] - 3600
        close = ts(m["close_time"])
        end = min(close, int(now) - 120)
        settled = bool(
            m["settlement_ts"]
            and ts(m["settlement_ts"]) <= now
            and m["settlement_value_dollars"] is not None
        )
        final = bool(settled and end >= close)
        if end <= start or (old.get("final") and old["end"] == close):
            continue
        if (
            old
            and not final
            and end - old["end"] < 6 * 3600
            and not (old["end"] < o["placed"] <= end)
        ):
            continue
        rows = api.trades(t, start, end)
        cache["tapes"][t] = {
            "start": start,
            "end": end,
            "final": final,
            "trades": rows,
            "retrieved_at": now,
        }


def through(rows, side, bid, arrival, end):
    need = Decimal(1)
    used = []
    for t in rows:
        if (
            not arrival < t["ts"] < end
            or t["block"] is not False
            or t["side"] == side
            or Decimal(str(t[side])) >= Decimal(str(bid))
        ):
            continue
        qty = min(need, Decimal(str(t["size"])))
        need -= qty
        used.append(
            {
                "id": t["id"],
                "ts": t["ts"],
                "quantity": str(qty),
                "price": t[side],
                "aggressor": t["side"],
            }
        )
        if need == 0:
            return used, True
    return used, False


def term(o, source, now):
    row = dict(o)
    m = source.get("markets", {}).get(o["ticker"])
    tape = source.get("tapes", {}).get(o["ticker"])
    row.update(
        market_present=bool(m),
        trade_coverage_end=tape and tape["end"],
        prior_volume=None,
        prior_yes_volume=None,
        passed=None,
        settlement_cents=None,
        settled_at=None,
        actual_proxy_by_check=None,
        complete=False,
        trade_count=None,
    )
    for key in ROLES:
        row[key] = arm("missing public market or tape")
    if not m or not tape:
        return row
    if tape["start"] > o["placed"] - 3600 or tape["end"] < o["placed"]:
        return row
    rows = tape["trades"]
    total, yes, passed = flow(rows, o["placed"])
    end = min(tape["end"], ts(m["close_time"]))
    settlement = m["settlement_value_dollars"]
    grade = m["settlement_ts"]
    payout = (
        100 * Decimal(str(settlement))
        if settlement is not None and grade and ts(grade) <= now
        else None
    )
    if payout is not None and not 0 <= payout <= 100:
        raise ValueError("Invalid final payout")
    row.update(
        prior_volume=total,
        prior_yes_volume=yes,
        passed=passed,
        expiry=ts(m["close_time"]),
        settlement_cents=None if payout is None else float(payout),
        settled_at=grade,
        trade_count=len(rows),
        final_tape=tape["final"],
    )
    if m.get("market_type") != "binary":
        return row

    def rest(side, when):
        if when is None or o.get(side) is None:
            return arm("missing recorded mirror")
        arrival = when + 2
        used, filled = through(rows, side, o[side], arrival, end)
        row[side + "_arrival"] = arrival
        row[side + "_prints"] = used
        if not filled:
            return (
                zero("observed full-window miss")
                if tape["final"]
                else arm("pending through-close tape")
            )
        close_print = used[-1]
        f = fee(source["fees"], o["event"], close_print["ts"], o[side], True)
        row[side + "_fee"] = f
        row[side + "_completion_id"] = close_print["id"]
        pay = payout if (side == "yes" or payout is None) else 100 - payout
        return arm(
            "fee unknown"
            if f is None
            else "strict-through estimate"
            if pay is not None
            else "fill awaiting settlement",
            1,
            o[side] + f if f is not None else None,
            float(pay) if pay is not None else None,
        )

    row["control"] = rest("no", o["placed"])
    row["mirror"] = rest("yes", o.get("mirror_placed"))
    row["candidate"] = (
        row["control"]
        if passed is True
        else zero("flow skip")
        if passed is False
        else arm("missing flow")
    )
    if (
        o.get("actual_filled") is not None
        and o.get("actual_checked")
        and (tape["final"] or tape["end"] >= o["actual_checked"])
    ):
        _, row["actual_proxy_by_check"] = through(
            rows, "no", o["no"], o["placed"] + 2, min(end, o["actual_checked"])
        )
    row["complete"] = bool(
        tape["final"]
        and payout is not None
        and all(row[k]["net"] is not None for k in ROLES)
    )
    return row


def events_and_terms(state, now):
    events = []
    terms = []
    enrolled = state.get("placements", {})
    for e, group in enrolled.items():
        first = ordered(group)[0]
        obs = state.get("public", {}).get(e, {})
        rows = [
            dict(term(o, obs, now), placement_rank=i)
            for i, o in enumerate(ordered(group), 1)
        ]
        terms.extend(rows)
        board = obs.get("markets", {})
        latest_close = max((ts(m["close_time"]) for m in board.values()), default=None)
        preregistered = len(rows) == 5
        short_closed = bool(
            board
            and latest_close <= now
            and e not in state["queue_events"]
            and latest_close <= obs["listing_at"]
        )
        set_closed = preregistered or short_closed
        complete = bool(
            set_closed and not obs.get("error") and all(r["complete"] for r in rows)
        )
        eligibility_close = rows[-1]["placed"] if preregistered else latest_close
        grades = [ts(r["settled_at"]) for r in rows if r.get("settled_at")]
        event = {
            "event": e,
            "date": first["date"],
            "first_placement": first["placed"],
            "first_id": first["id"],
            "terms": len(rows),
            "flow_passes": sum(r["passed"] is True for r in rows),
            "skipped_terms": sum(r["passed"] is False for r in rows),
            "closed_opportunity_set": set_closed,
            "opportunity_set_close": eligibility_close,
            "latest_term_settlement": max(grades, default=None),
            "paired_complete": complete,
            "complete_by_market_clock": max([eligibility_close] + grades)
            if complete
            else None,
            "status": "complete"
            if complete
            else obs.get("error")
            or "waiting for complete settlement, tape or eligible set",
        }
        for k in ROLES:
            event[k] = sum_arms([r[k] for r in rows])
        events.append(event)
    events.sort(key=lambda r: (r["first_placement"], r["first_id"], r["event"]))
    complete = state.setdefault("completion_log", {})
    for i, e in enumerate(events, 1):
        e["placement_ordinal"] = i
    new = sorted(
        (r for r in events if r["paired_complete"] and r["event"] not in complete),
        key=lambda r: (r["complete_by_market_clock"], r["first_placement"], r["event"]),
    )
    for r in new:
        complete[r["event"]] = {
            "first_observed_complete": now,
            "completion_ordinal": len(complete) + 1,
        }
    for r in events:
        r.update(complete.get(r["event"], {}))
    return events, terms


def serial(o):
    return o.item() if hasattr(o, "item") else o


def compact_stats(events, terms):
    stats = json.loads(json.dumps(describe(events), default=serial))
    rates = defaultdict(Counter)
    ids = {r["event"] for r in events}
    selected = [r for r in terms if r["event"] in ids]
    for r in selected:
        count = rates[r["date"][:7]]
        for role in ROLES:
            count[role + "_fills"] += r[role]["fills"] or 0
    stats["monthly_fills"] = dict(rates)
    stats["mirror_net"] = sum(r["mirror"]["net"] for r in events)
    stats["both_control_mirror_filled"] = sum(
        bool(r["control"]["fills"] and r["mirror"]["fills"]) for r in selected
    )
    stats["flow_skipped_terms"] = sum(r["passed"] is False for r in selected)
    stats["terms"] = len(selected)
    stats["actual_no_alignment"] = dict(
        Counter(
            f"actual={r['actual_filled']}, proxy={r['actual_proxy_by_check']}"
            for r in selected
            if r["actual_proxy_by_check"] is not None
        )
    )
    return stats


def all_placements(events):
    known = [
        r
        for r in events
        if r["closed_opportunity_set"] and r["candidate"]["net"] is not None
    ]
    total = sum(r["candidate"]["net"] for r in known)
    return {
        "registered": len(events),
        "candidate_known": len(known),
        "candidate_missing": len(events) - len(known),
        "net_cents_on_known": total,
        "net_per_known_event": total / len(known) if known else None,
        "net_per_all_registered": total / len(events)
        if events and len(known) == len(events)
        else None,
        "complete_pairs": sum(r["paired_complete"] for r in events),
    }


def table(path, rows, base):
    rows = [
        {
            **{k: v for k, v in r.items() if k not in ROLES},
            **{
                f"{role}_{key}": val
                for role in ROLES
                if role in r
                for key, val in r[role].items()
            },
        }
        for r in rows
    ]
    tmp = path.with_suffix(".csv.tmp")
    keys = list(dict.fromkeys([*base, *(k for row in rows for k in row)]))
    with tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, keys, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    k: json.dumps(v, sort_keys=True)
                    if isinstance(v, (dict, list))
                    else v
                    for k, v in r.items()
                }
            )
    os.replace(tmp, path)


def render(state, out, raw, freeze, *, offline=False):
    now = state["as_of"]
    events, terms = events_and_terms(state, now)
    complete = [r for r in events if r["paired_complete"]]
    complete.sort(key=lambda r: r["completion_ordinal"])
    triggered = len(complete) >= freeze["target"]
    originals = sorted(complete[:30], key=lambda r: r["completion_ordinal"])
    if triggered and not state.get("checkpoint_poll"):
        state["checkpoint_poll"] = now
        state["checkpoint_event_ids"] = [r["event"] for r in events]
    if triggered and not (out / "milestone-30.json").exists():
        if offline:
            raise ValueError(
                "Offline replay cannot establish a new milestone in a live output directory"
            )
        stats = compact_stats(originals, terms)
        gates = {
            "paired_sample": len(originals) >= freeze["original_power_target"],
            "dates": stats["paired_dates"] >= 10,
            "candidate_fills": stats["candidate_fills"] >= 16,
            "positive_adjusted_net_lower": (stats.get("net_ci97_5") or [-1])[0] > 0,
            "positive_adjusted_improvement_lower": (
                stats.get("improvement_ci97_5") or [-1]
            )[0]
            > 0,
            "positive_worse_net": stats["worse_net_per_event"] > 0,
            "positive_no_best_net": stats["without_best_net"] > 0,
        }
        whole = all_placements(events)
        result = {
            "boundary": freeze["boundary"],
            "checkpoint_poll": stamp(now),
            "target": 30,
            "selection": "first observed complete; contemporaneous ties broken by latest settlement/set closure then placement and ticker",
            "original_power_target": freeze["original_power_target"],
            "promotion_gates": gates,
            "decision": "paper-test" if all(gates.values()) else "collect more data",
            "metrics": stats,
            "full_placement_cohort": whole,
            "checkpoint_events": [r["event"] for r in originals],
            "registered_event_ids": [r["event"] for r in events],
            "later_completions_in_same_poll": max(0, len(complete) - 30),
        }
        write(out / "review-30.json", result)
        (out / "review-30.md").write_text(
            f"# Prospective mentions review\n\n{result['decision'].capitalize()}. First 30 complete pairs across {stats['paired_dates']} dates averaged {stats['net_per_event']:+.2f}¢ candidate and {stats['paired_improvement']:+.2f}¢ paired improvement. The frozen requirement is {freeze['original_power_target']:,} paired events.\n\nAll {len(events)} enrolled placements remain in the denominator report; {len(events) - len(complete)} events remained incomplete. [Full gates and metrics](review-30.json) · [Event ledger at trigger](checkpoint-events.csv) · [Term ledger at trigger](checkpoint-terms.csv)\n"
        )
        table(
            out / "checkpoint-events.csv",
            events,
            ["event", "placement_ordinal", "completion_ordinal"],
        )
        table(
            out / "checkpoint-terms.csv", terms, ["event", "ticker", "placement_rank"]
        )
        write(raw / "checkpoint-inputs.json.gz", state)
        write(
            out / "milestone-30.json",
            {
                "kind": "30_new_complete_paired_mention_events",
                "triggered_at": stamp(now),
                "paired": len(originals),
                "observed_complete_at_poll": len(complete),
                "decision": result["decision"],
                "review_path": str(out / "review-30.json"),
                "checkpoint_sha256": hashlib.sha256(
                    (raw / "checkpoint-inputs.json.gz").read_bytes()
                ).hexdigest(),
            },
        )
    count = len(complete)
    health = (
        "degraded" if state["errors"] or now - state["source_mtime"] > 1800 else "ok"
    )
    status = {
        "boundary": freeze["boundary"],
        "observed_at": stamp(now),
        "health": health,
        "source_updated_at": stamp(state["source_mtime"]),
        "source_age_seconds": round(now - state["source_mtime"]),
        "source_path": str(SOURCE),
        "registered_events": len(events),
        "new_eligible_terms": len(terms),
        "complete_paired_events": count,
        "remaining_to_30": max(0, 30 - count),
        "candidate_supported_fills": sum(r["candidate"]["fills"] or 0 for r in terms),
        "completion_dates": len({r["date"] for r in complete}),
        "pending_events": len(events) - count,
        "whole_event_exclusions": state["excluded_count"],
        "postboundary_regular_no_events": state["all_postboundary_no_events"],
        "flow_skip_terms": sum(r["passed"] is False for r in terms),
        "observed_unfilled_no": sum(
            r["control"]["status"] == "observed full-window miss" for r in terms
        ),
        "observed_unfilled_yes": sum(
            r["mirror"]["status"] == "observed full-window miss" for r in terms
        ),
        "accepted_no_with_comparable_status": sum(
            r["actual_proxy_by_check"] is not None for r in terms
        ),
        "observed_prior_tapes": sum(r["prior_volume"] is not None for r in terms),
        "missing_prior_tapes": sum(r["prior_volume"] is None for r in terms),
        "missing_final_settlements": sum(r["settlement_cents"] is None for r in terms),
        "full_window_tapes": sum(r.get("final_tape") is True for r in terms),
        "missing_mirrors": sum(r.get("yes") is None for r in terms),
        "milestone_reached": (out / "milestone-30.json").exists(),
        "review_path": str(out / "review-30.json") if triggered else None,
        "fee_coverage_events": sum(
            bool(v.get("fees")) for v in state.get("public", {}).values()
        ),
        "errors": state["errors"],
        "last_public_cutoff": state.get("cutoff"),
        "original_power_target": freeze["original_power_target"],
        "all_placement_candidate": all_placements(events) if triggered else None,
    }
    base = [
        "event",
        "date",
        "placement_ordinal",
        "first_placement",
        "terms",
        "paired_complete",
        "completion_ordinal",
        "first_observed_complete",
        "status",
    ]
    table(
        out / "coverage-events.csv",
        [{k: v for k, v in r.items() if k not in ROLES} for r in events],
        base,
    )
    table(
        out / "coverage-terms.csv",
        [
            {
                k: v
                for k, v in r.items()
                if k
                in {
                    "event",
                    "date",
                    "ticker",
                    "placement_rank",
                    "placed",
                    "mirror_placed",
                    "mid",
                    "no",
                    "yes",
                    "spread",
                    "trade_coverage_end",
                    "prior_volume",
                    "prior_yes_volume",
                    "passed",
                    "market_present",
                    "final_tape",
                    "complete",
                    "no_arrival",
                    "yes_arrival",
                }
            }
            for r in terms
        ],
        [
            "event",
            "date",
            "ticker",
            "placement_rank",
            "placed",
            "mid",
            "no",
            "yes",
            "final_tape",
            "complete",
        ],
    )
    write(out / "status.json", status)
    return status


def synchronize(out, mirror):
    if not mirror or not mirror.is_dir() or mirror.resolve() == out.resolve():
        return
    for p in out.iterdir():
        if not p.is_file() or p.suffix not in {".json", ".csv", ".md"}:
            continue
        dest = mirror / p.name
        b = p.read_bytes()
        if dest.exists() and dest.read_bytes() == b:
            continue
        tmp = dest.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_bytes(b)
        os.replace(tmp, dest)


def run(args):
    raw, out = args.raw, args.out
    out.mkdir(parents=True, exist_ok=True)
    raw.mkdir(parents=True, exist_ok=True)
    lock = (raw / "run.lock").open("a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return {"health": "collection already in progress"}
    freeze = read(out / "freeze.json")
    if (
        not (out / "milestone-30.json").exists()
        and (raw / "checkpoint-inputs.json.gz").exists()
    ):
        state = read(raw / "checkpoint-inputs.json.gz")
        status = render(state, out, raw, freeze)
        write(raw / "inputs.json.gz", state)
        synchronize(out, args.mirror)
        return status
    f = raw / "inputs.json.gz"
    state = read(f) if f.exists() else {}
    if (out / "milestone-30.json").exists() and not state.get("checkpoint_poll"):
        state = read(raw / "checkpoint-inputs.json.gz")
    now = time.time()
    source_raw = args.source.read_bytes()
    data = json.loads(source_raw)
    previous = hashlib.sha256(
        json.dumps(
            state.get("placements", {}), sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    registered = observe(state, data, freeze, now)
    current = hashlib.sha256(
        json.dumps(registered, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    state.update(
        as_of=now,
        source_mtime=args.source.stat().st_mtime,
        source_sha256=hashlib.sha256(source_raw).hexdigest(),
        errors={},
    )
    if previous != current:
        write(
            raw / "placements" / (current + ".json.gz"),
            {
                "as_of": stamp(now),
                "source_sha256": state["source_sha256"],
                "placements": registered,
            },
        )
    queue = state.get("public", {})
    state["public"] = queue
    due = []
    for e, group in sorted(
        registered.items(), key=lambda v: (ordered(v[1])[0]["placed"], v[0])
    ):
        cache = queue.get(e, {})
        tickers = [r["ticker"] for r in ordered(group)]
        if e in state.get("completion_log", {}) and tickers == cache.get(
            "checked_tickers"
        ):
            continue
        if (
            now - cache.get("last_ok", 0) >= 3600
            or tickers != cache.get("checked_tickers")
            or cache.get("error")
        ):
            due.append(e)
    api = None
    if due or now - state.get("cutoff_checked", 0) > 86400:
        try:
            api = Public(raw / "responses")
            state.update(cutoff=api.cut, cutoff_checked=now)
            for e in due:
                cache = queue.setdefault(e, {})
                was = dict(cache)
                was["tapes"] = dict(cache.get("tapes", {}))
                try:
                    acquire_event(api, e, registered[e], was, now)
                    was.pop("error", None)
                    was.update(
                        last_ok=now,
                        checked_tickers=[r["ticker"] for r in ordered(registered[e])],
                    )
                    queue[e] = was
                except (
                    httpx.HTTPError,
                    KeyError,
                    ValueError,
                    OSError,
                    ArithmeticError,
                    AssertionError,
                ) as exc:
                    cache["error"] = f"{type(exc).__name__}: {exc}"
                    state["errors"][e] = cache["error"]
        except (
            httpx.HTTPError,
            KeyError,
            ValueError,
            OSError,
            ArithmeticError,
            AssertionError,
        ) as exc:
            state["errors"]["public"] = f"{type(exc).__name__}: {exc}"
        finally:
            if api:
                write(
                    raw / "requests" / (str(int(now * 1000000)) + ".json.gz"),
                    {
                        "received_run": stamp(now),
                        "source_sha256": state["source_sha256"],
                        "cutoff": api.cut,
                        "requests": list(api.refs.values()),
                    },
                )
                api.client.close()
    status = render(state, out, raw, freeze)
    write(f, state)
    synchronize(out, args.mirror)
    return status


def replay(args):
    freeze = read(args.out / "freeze.json")
    checkpoint = (args.raw / "checkpoint-inputs.json.gz").exists()
    state = read(
        args.raw / ("checkpoint-inputs.json.gz" if checkpoint else "inputs.json.gz")
    )
    events, terms = events_and_terms(state, state["as_of"])
    complete = sorted(
        (r for r in events if r["paired_complete"]),
        key=lambda r: r["completion_ordinal"],
    )
    if checkpoint:
        original = read(args.out / "review-30.json")
        reconstructed = compact_stats(complete[:30], terms)
        assert (
            reconstructed == original["metrics"]
            and all_placements(events) == original["full_placement_cohort"]
        )
        assert [r["event"] for r in complete[:30]] == original["checkpoint_events"]
        return {
            "verified": True,
            "freeze_boundary": freeze["boundary"],
            "checkpoint": original,
        }
    return {
        "verified": True,
        "milestone_reached": False,
        "freeze_boundary": freeze["boundary"],
        "registered_events": len(events),
        "new_eligible_terms": len(terms),
        "complete_paired_events": len(complete),
        "remaining_to_30": max(0, 30 - len(complete)),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("run", "status", "replay"))
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    p.add_argument("--source", type=Path, default=SOURCE)
    p.add_argument("--mirror", type=Path)
    args = p.parse_args()
    if args.mode == "status":
        result = read(args.out / "status.json")
    elif args.mode == "replay":
        result = replay(args)
    else:
        try:
            result = run(args)
        except Exception as exc:
            # Preserve last successful coverage while making a failed poll visible.
            if (args.out / "status.json").exists():
                status = read(args.out / "status.json")
                status.update(
                    health="degraded",
                    last_failed_poll=stamp(time.time()),
                    last_error=f"{type(exc).__name__}: {exc}",
                )
                write(args.out / "status.json", status)
                synchronize(args.out, args.mirror)
            raise
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
