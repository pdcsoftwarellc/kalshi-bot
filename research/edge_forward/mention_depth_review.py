"""Paired, event-level execution review for the preregistered mention-depth study."""

import argparse
import fcntl
import hashlib
import json
import math
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import NormalDist

import httpx
import numpy as np

from research.edge_discovery.replay import arm, describe, sum_arms, zero
from research.edge_discovery.rules import fee
from research.edge_forward.mention_depth_capture import OUT, RAW, SOURCE, database, pick
from research.edge_forward.mentions_forward import (
    observe,
    ordered,
    serial,
    synchronize,
    table,
    through,
)
from research.edge_forward.mentions_forward_public import Public, read, stamp, ts, write

FAILURES = (
    httpx.HTTPError,
    KeyError,
    ValueError,
    TypeError,
    OSError,
    ArithmeticError,
    AssertionError,
)


def selected(state):
    def first(e):
        r = ordered(state["placements"][e])[0]
        return (r["placed"], r["id"], e)

    return sorted(state["placements"], key=first)[:30]


def acquire(api, e, group, cache, now):
    orders = ordered(group)
    board = api.markets(e, orders[0]["placed"])
    if not board:
        raise ValueError("missing event listing")
    cache.update(markets=board, listing_at=now)
    for o in orders:
        t = o["ticker"]
        m = board.get(t)
        if not m:
            continue
        if not (
            m.get("settlement_ts")
            and ts(m["settlement_ts"]) <= now
            and m.get("settlement_value_dollars") is not None
            and m.get("close_time")
        ):
            continue
        close = ts(m["close_time"])
        if now < close + 120:
            continue
        if not cache.get("fees"):
            cache["fees"] = api.fees(e)
        start = min(o["placed"], o.get("mirror_placed") or o["placed"]) + 2
        old = cache.setdefault("tapes", {}).get(t)
        if old and old["start"] == start and old["end"] == close:
            continue
        cache["tapes"][t] = {
            "start": start,
            "end": close,
            "trades": api.trades(t, start, close),
            "retrieved_at": now,
        }
    return cache


def leg(o, side, tape, m, fees, now):
    when = o["placed"] if side == "no" else o.get("mirror_placed")
    bid = o.get(side)
    if when is None or bid is None:
        return arm("missing recorded bid"), {}
    if not m or not tape or not fees:
        return arm("missing final window, grade or fee"), {}
    if (
        m.get("market_type") != "binary"
        or not m.get("settlement_ts")
        or ts(m["settlement_ts"]) > now
    ):
        return arm("missing binary grade"), {}
    if (
        m.get("settlement_value_dollars") is None
        or tape["start"] > when + 2
        or tape["end"] != ts(m["close_time"])
    ):
        return arm("missing final window or grade"), {}
    value = 100 * Decimal(m["settlement_value_dollars"])
    if not 0 <= value <= 100:
        raise ValueError("invalid settlement")
    proof, filled = through(tape["trades"], side, bid, when + 2, tape["end"])
    if not filled:
        return zero("observed full-lot miss"), {
            "proof": proof,
            "grade_yes_cents": float(value),
            "fee": 0,
        }
    f = fee(fees, o["event"], proof[-1]["ts"], bid, True)
    if f is None:
        return arm("missing dated fee", 1), {
            "proof": proof,
            "grade_yes_cents": float(value),
            "fee": None,
        }
    return arm(
        "strict through-print",
        1,
        bid + f,
        float(value if side == "yes" else 100 - value),
    ), {"proof": proof, "grade_yes_cents": float(value), "fee": f}


def rows(state, books, now):
    events = []
    terms = []
    for i, e in enumerate(selected(state), 1):
        group = ordered(state["placements"][e])
        c = state.get("public", {}).get(e, {})
        board = c.get("markets", {})
        erows = []
        for rank, o in enumerate(group, 1):
            t = o["ticker"]
            m = board.get(t)
            tape = c.get("tapes", {}).get(t)
            depth = books[t]
            no, nproof = leg(o, "no", tape, m, c.get("fees"), now)
            yes, yproof = leg(o, "yes", tape, m, c.get("fees"), now)
            both = sum_arms([no, yes])
            supported = sum(v is not None and v["fills"] == 1 for v in (no, yes))
            category = (
                (
                    "both"
                    if supported == 2
                    else "NO only"
                    if no["fills"] == 1
                    else "YES only"
                    if yes["fills"] == 1
                    else "neither"
                )
                if both["net"] is not None
                else "ungraded"
            )
            market_window = bool(
                tape
                and m
                and m.get("settlement_ts")
                and ts(m["settlement_ts"]) <= now
                and m.get("settlement_value_dollars") is not None
            )
            candidate = control = arm("missing pre-placement depth")
            ccat = bcat = "missing"
            if "postable" in depth:
                if not depth["postable"]:
                    candidate = control = zero("both arms mechanically skipped")
                    bcat = ccat = "mechanical skip"
                else:
                    control = both
                    bcat = category
                    candidate = (
                        both if depth["depth_pass"] else zero("depth/spread skip")
                    )
                    ccat = category if depth["depth_pass"] else "depth/spread skip"
            # The recorder improves each *rounded* raw bid by 1 cent. With integer
            # bid sum <100 both are strictly below the opposite raw ask despite
            # at most half a cent rounding. This supports the standalone control.
            structural = None if o.get("yes") is None else o["yes"] + o["no"] < 100
            standalone = (
                arm("missing mirror bid")
                if structural is None
                else both
                if structural
                else zero("recorded bids sum to 100 cents or more")
            )
            real = None
            if o.get("actual_filled") is not None and o.get("actual_checked") and tape:
                clips, hit = through(
                    tape["trades"],
                    "no",
                    o["no"],
                    o["placed"] + 2,
                    min(tape["end"], o["actual_checked"]),
                )
                real = {
                    "filled_lots": o["actual_filled"],
                    "observed_through_at_last_poll": hit,
                    "actual_cost_usd": o.get("actual_cost"),
                    "actual_fees_usd": o.get("actual_fees"),
                    "poll_time": o["actual_checked"],
                    "paper_lots_through": str(
                        sum((Decimal(v["quantity"]) for v in clips), Decimal(0))
                    ),
                    "authenticated_order_hash": o.get("actual_order_key"),
                }
            row = {
                **o,
                "rank": rank,
                "depth": depth,
                "market_window": market_window,
                "close_time": (m or {}).get("close_time"),
                "settled_at": (m or {}).get("settlement_ts"),
                "candidate": candidate,
                "control": control,
                "unfiltered_recorded_control": standalone,
                "candidate_category": ccat,
                "control_category": bcat,
                "no_leg": no,
                "yes_leg": yes,
                "no_details": nproof,
                "yes_details": yproof,
                "real": real,
            }
            erows.append(row)
            terms.append(row)
        maxclose = max(
            (ts(m["close_time"]) for m in board.values() if m.get("close_time")),
            default=None,
        )
        set_closed = len(group) == 5 or bool(
            board
            and all(m.get("close_time") for m in board.values())
            and maxclose <= c["listing_at"]
            and e not in state.get("queue_events", [])
        )
        final = (
            set_closed and all(r["market_window"] for r in erows) and not c.get("error")
        )
        cr = sum_arms([r["candidate"] for r in erows])
        cl = sum_arms([r["control"] for r in erows])
        events.append(
            {
                "event": e,
                "date": group[0]["date"],
                "ordinal": i,
                "first_placement": group[0]["placed"],
                "terms": len(group),
                "closed_set": set_closed,
                "final_windows": final,
                "paired_complete": bool(
                    final and cr["net"] is not None and cl["net"] is not None
                ),
                "missing_books": sum("postable" not in r["depth"] for r in erows),
                "candidate": cr,
                "control": cl,
                "unfiltered_recorded_control": sum_arms(
                    [r["unfiltered_recorded_control"] for r in erows]
                ),
                "status": c.get("error")
                or (
                    "closed" if final else "waiting for complete event and public tape"
                ),
            }
        )
    return events, terms


def summarize(events, terms):
    good = [r for r in events if r["paired_complete"]]
    ids = {r["event"] for r in good}
    known = [
        r
        for r in events
        if r["final_windows"] and r["unfiltered_recorded_control"]["net"] is not None
    ]
    summary = {
        "registered_events": len(events),
        "paired_events": len(good),
        "unobserved_events": len(events) - len(good),
        "standalone_control_events": len(known),
        "standalone_control_net_per_known_event": sum(
            r["unfiltered_recorded_control"]["net"] for r in known
        )
        / len(known)
        if known
        else None,
        "paired_mean_on_all_registered": None,
        "candidate_mean_on_all_registered": None,
    }
    # Missing depth means the frozen rule could have posted the same two bids
    # as its control or skipped. Bound both possibilities without imputing.
    bounds = None
    if events and len(known) == len(events):
        low = high = ctrl = 0.0
        for t in terms:
            fallback = t["unfiltered_recorded_control"]["net"]
            c = t["candidate"]["net"]
            low += min(0, fallback) if c is None else c
            high += max(0, fallback) if c is None else c
            ctrl += fallback
        n = len(events)
        bounds = {
            "eligible_events": n,
            "candidate_net_cents_per_event": [low / n, high / n],
            "paired_improvement_cents_per_event": [(low - ctrl) / n, (high - ctrl) / n],
            "interpretation": "worst-case missing filter decisions with known unfiltered same-bid outcomes; not a statistical interval",
        }
    summary["all_registered_identification_bounds"] = bounds
    if not good:
        return summary
    stats = json.loads(json.dumps(describe(good), default=serial))
    for k in list(stats):
        if "ci97_5" in k:
            del stats[k]
    control_cost = sum(r["control"]["cost"] for r in good)
    control_net = sum(r["control"]["net"] for r in good)
    stats["control_cost_cents"] = control_cost
    stats["control_return_pct"] = (
        100 * control_net / control_cost if control_cost else None
    )
    by = defaultdict(lambda: np.zeros(4))
    counts = defaultdict(Counter)
    cats = defaultdict(Counter)
    cash = defaultdict(Counter)
    actual = Counter()
    for r in good:
        c, b = r["candidate"], r["control"]
        by[r["date"]] += [1, c["net"], b["net"], c["cost"]]
    for r in terms:
        if r["event"] not in ids:
            continue
        for role in ("candidate", "control"):
            counts[r["date"][:7]][role] += r[role]["fills"]
            cats[role][r[role + "_category"]] += 1
            cash[role][r[role + "_category"]] += r[role]["net"]
        if r["real"]:
            actual[
                str(
                    (
                        r["real"]["filled_lots"] >= 1,
                        r["real"]["observed_through_at_last_poll"],
                    )
                )
            ] += 1
    days = np.array([by[k] for k in sorted(by)])
    nd = len(days)
    n = days[:, 0].sum()
    if nd >= 2:
        draws = days[np.random.default_rng(1207).integers(nd, size=(5000, nd))].sum(
            axis=1
        )
        for name, x in (
            ("net_ci95", draws[:, 1] / draws[:, 0]),
            ("improvement_ci95", (draws[:, 1] - draws[:, 2]) / draws[:, 0]),
            (
                "return_ci95",
                100 * draws[draws[:, 3] > 0, 1] / draws[draws[:, 3] > 0, 3],
            ),
        ):
            stats[name] = np.percentile(x, [2.5, 97.5]).tolist() if len(x) else None
            stats[name.replace("_ci95", "_ci97_5_two_hypothesis_planning")] = (
                np.percentile(x, [1.25, 98.75]).tolist() if len(x) else None
            )
        residual = days[:, 1] - days[:, 2] - days[:, 0] * stats["paired_improvement"]
        sd = math.sqrt(float(np.dot(residual, residual)) * nd / ((nd - 1) * n))
        stats["pilot_effective_sd_cents"] = sd
        stats["two_hypothesis_planning_events_for_one_cent"] = (
            math.ceil(
                ((NormalDist().inv_cdf(0.9875) + NormalDist().inv_cdf(0.8)) * sd) ** 2
            )
            if sd > 0
            else None
        )
        stats["independent_validation_events_for_one_cent"] = (
            math.ceil(
                ((NormalDist().inv_cdf(0.975) + NormalDist().inv_cdf(0.8)) * sd) ** 2
            )
            if sd > 0
            else None
        )
    summary.update(
        metrics=stats,
        monthly_supported_fills=dict(counts),
        outcome_counts=dict(cats),
        net_by_inventory_type=dict(cash),
        actual_no_vs_tape=dict(actual),
    )
    if len(good) == len(events):
        summary.update(
            paired_mean_on_all_registered=stats["paired_improvement"],
            candidate_mean_on_all_registered=stats["net_per_event"],
        )
    return summary


def printable(events, terms):
    e = []
    for r in events:
        x = dict(r)
        for k in ("candidate", "control", "unfiltered_recorded_control"):
            v = x.pop(k)
            x.update({k + "_" + j: a for j, a in v.items()})
        e.append(x)
    t = []
    for r in terms:
        x = {k: v for k, v in r.items() if k != "depth"} | {
            "book_" + k: v for k, v in r["depth"].items()
        }
        for role in ("candidate", "control", "unfiltered_recorded_control"):
            v = x.pop(role)
            x.update({role + "_" + k: y for k, y in v.items()})
        t.append(x)
    return e, t


def execute(args):
    out, raw = args.out, args.raw
    out.mkdir(parents=True, exist_ok=True)
    raw.mkdir(parents=True, exist_ok=True)
    freeze = read(out / "freeze.json")
    if args.mode == "status":
        return read(out / "status.json")
    if args.mode == "replay":
        checkpoint = (raw / "checkpoint-inputs.json.gz").exists()
        src = read(
            raw / ("checkpoint-inputs.json.gz" if checkpoint else "inputs.json.gz")
        )
        ev, tr = rows(src, src["books"], src["as_of"])
        if checkpoint:
            result = summarize(ev, tr)
            assert result == read(out / "review-30.json")["analysis"]
            return {"verified": True, "checkpoint": result}
        return {
            "verified": True,
            "registered_events": len(ev),
            "new_eligible_terms": len(tr),
            "complete_paired_events": sum(r["paired_complete"] for r in ev),
            "milestone_reached": False,
        }
    lock = (raw / "review.lock").open("a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return {"status": "review already active"}
    if (out / "milestone-30.json").exists():
        synchronize(out, args.mirror)
        return read(out / "status.json")
    state = read(raw / "inputs.json.gz") if (raw / "inputs.json.gz").exists() else {}
    now = time.time()
    source = args.source.read_bytes()
    observe(state, json.loads(source), freeze, now)
    state.update(as_of=now, source_sha256=hashlib.sha256(source).hexdigest(), errors={})
    con = database(raw)
    evs = selected(state)
    api = None
    newbooks = {}
    for e in evs:
        for o in ordered(state["placements"][e]):
            newbooks[o["ticker"]] = pick(
                con,
                o["ticker"],
                o["placed"],
                o.get("mirror_placed"),
                o.get("yes"),
                o["no"],
            )
    state["books"] = newbooks
    cache = state.setdefault("public", {})
    old = state.get("final_events", [])
    due = [
        e
        for e in evs
        if e not in old
        and (
            e not in cache
            or now - cache[e].get("last_ok", 0) >= 3600
            or cache[e].get("tickers")
            != [o["ticker"] for o in ordered(state["placements"][e])]
            or cache[e].get("error")
        )
    ]
    if due:
        try:
            api = Public(raw / "public-responses")
            state["cutoff"] = api.cut
            for e in due:
                obs = dict(cache.get(e, {}))
                obs["tapes"] = dict(obs.get("tapes", {}))
                try:
                    acquire(api, e, state["placements"][e], obs, now)
                    obs.pop("error", None)
                    obs.update(
                        last_ok=now,
                        tickers=[o["ticker"] for o in ordered(state["placements"][e])],
                    )
                except FAILURES as exc:
                    obs["error"] = f"{type(exc).__name__}: {exc}"
                    state["errors"][e] = obs["error"]
                cache[e] = obs
        except FAILURES as exc:
            state["errors"]["public"] = f"{type(exc).__name__}: {exc}"
        finally:
            if api:
                write(
                    raw / "public-requests" / (str(int(now * 1e6)) + ".json.gz"),
                    {"cutoff": api.cut, "requests": list(api.refs.values())},
                )
                api.client.close()
    events, terms = rows(state, newbooks, now)
    state["final_events"] = [r["event"] for r in events if r["final_windows"]]
    complete = sum(r["paired_complete"] for r in events)
    windows = len(state["final_events"])
    checkpoint = len(events) == 30 and windows == 30
    capture = (
        read(raw / "capture-status.json")
        if (raw / "capture-status.json").exists()
        else {}
    )
    recent = capture.get("observed_at") and now - ts(capture["observed_at"]) < 60
    req_stats = dict(
        con.execute(
            "select count(*) as all_book_gets, coalesce(sum(status=200),0) as successful_book_gets from request"
        ).fetchone()
    )
    con.close()
    status = {
        "health": "ok"
        if recent
        and capture.get("health") == "ok"
        and not state["errors"]
        and now - args.source.stat().st_mtime <= 1800
        else "degraded",
        "observed_at": stamp(now),
        "boundary": freeze["boundary"],
        "registered_events": len(events),
        "completed_market_windows": windows,
        "complete_paired_events": complete,
        "remaining_to_30": 30 - windows,
        "additional_events_after_first_30": max(0, len(state["placements"]) - 30),
        "new_eligible_terms": len(terms),
        "matched_preplacement_books": sum("postable" in r["depth"] for r in terms),
        "missing_preplacement_books": sum("postable" not in r["depth"] for r in terms),
        "queue_first_seen_after_placement": sum(
            r["depth"]["first_queue_seen"] is not None
            and r["depth"]["first_queue_seen"]
            >= min(r["placed"], r.get("mirror_placed") or r["placed"])
            for r in terms
        ),
        "queue_never_seen": sum(r["depth"]["first_queue_seen"] is None for r in terms),
        "request_in_flight_while_placed": sum(
            r["depth"]["request_in_flight_at_placement"] for r in terms
        ),
        "book_coverage_reasons": dict(Counter(r["depth"]["quality"] for r in terms)),
        "milestone_reached": checkpoint,
        "review_path": str(out / "review-30.json") if checkpoint else None,
        "capture": capture,
        "capture_requests": req_stats,
        "errors": state["errors"],
    }
    cov_e = [
        {
            k: v
            for k, v in r.items()
            if k not in ("candidate", "control", "unfiltered_recorded_control")
        }
        for r in events
    ]
    cov_t = [
        {
            "event": r["event"],
            "ticker": r["ticker"],
            "rank": r["rank"],
            "placed": r["placed"],
            "mirror_placed": r.get("mirror_placed"),
            "no": r["no"],
            "yes": r.get("yes"),
            **r["depth"],
        }
        for r in terms
    ]
    table(
        out / "coverage-events.csv",
        cov_e,
        [
            "event",
            "date",
            "ordinal",
            "first_placement",
            "terms",
            "closed_set",
            "final_windows",
            "paired_complete",
            "missing_books",
            "status",
        ],
    )
    table(
        out / "coverage-terms.csv",
        cov_t,
        [
            "event",
            "ticker",
            "rank",
            "placed",
            "receipt",
            "quality",
            "lag_seconds",
            "y_bid",
            "n_bid",
            "y_size",
            "n_size",
            "postable",
            "depth_pass",
        ],
    )
    if checkpoint:
        summary = summarize(events, terms)
        write(raw / "checkpoint-inputs.json.gz", state)
        result = {
            "freeze": freeze["protocol_sha256"],
            "observed_at": stamp(now),
            "decision": "collect independent evidence; 30-event execution/variance pilot",
            "analysis": summary,
        }
        write(out / "review-30.json", result)
        es, ts_ = printable(events, terms)
        table(out / "checkpoint-events.csv", es, ["event", "date", "ordinal"])
        table(out / "checkpoint-terms.csv", ts_, ["event", "ticker", "rank"])
        (out / "review-30.md").write_text(
            f"# Mention depth review\n\n{complete} of all 30 fixed events had complete paired results. {status['matched_preplacement_books']} of {len(terms)} terms had matched direct pre-entry books. [Economics, coverage and uncertainty](review-30.json) · [Event details](checkpoint-events.csv) · [Term details](checkpoint-terms.csv)\n"
        )
    write(raw / "inputs.json.gz", state)
    write(out / "status.json", status)
    if checkpoint:
        write(
            out / "milestone-30.json",
            {
                "triggered_at": stamp(now),
                "paired": complete,
                "closed_windows": windows,
                "review_path": str(out / "review-30.json"),
                "input_sha256": hashlib.sha256(
                    (raw / "checkpoint-inputs.json.gz").read_bytes()
                ).hexdigest(),
            },
        )
    synchronize(out, args.mirror)
    return status


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("run", "status", "replay"))
    p.add_argument("--raw", type=Path, default=RAW)
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--source", type=Path, default=SOURCE)
    p.add_argument("--mirror", type=Path)
    print(json.dumps(execute(p.parse_args()), allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
