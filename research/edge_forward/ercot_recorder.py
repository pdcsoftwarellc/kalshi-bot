"""Bounded prospective ERCOT first-crossing collector. Anonymous GETs only."""

import argparse
import csv
import fcntl
import gzip
import hashlib
import io
import json
import sqlite3
import time
from collections import Counter
from statistics import NormalDist, stdev
from math import ceil
from datetime import date, datetime, timedelta
from pathlib import Path

if __package__:
    from .ercot_sources import (
        CT,
        BASE,
        D,
        DEFAULT,
        DISPLAY,
        Store,
        Public,
        calendar,
        choose,
        event_for,
        fees,
        first_csv,
        market_book,
        matched_hours,
        normalized_listing,
        parse_display,
        settlement,
        ts,
        utc,
    )
    from .nba_review import date_indices, interval
    from .nba_store import atomic
else:
    from ercot_sources import (
        CT,
        BASE,
        D,
        DEFAULT,
        DISPLAY,
        Store,
        Public,
        calendar,
        choose,
        event_for,
        fees,
        first_csv,
        market_book,
        matched_hours,
        normalized_listing,
        parse_display,
        settlement,
        ts,
        utc,
    )
    from nba_review import date_indices, interval
    from nba_store import atomic

START = date(2026, 12, 9)
STOP = date(2027, 1, 7)
DIAG = START - timedelta(days=1)
RESULTS = Path.home() / "code/kalshi-bot/research/results/edge-forward/ercot"
PROTOCOL = Path(__file__).with_name("ercot_protocol.md")
KNOWN_MISSES = {
    "above cap",
    "no YES offer",
    "sub-one-lot ask",
    "above initial ask",
    "market closed",
}


def stamp(day, h, m):
    return datetime(day.year, day.month, day.day, h, m, tzinfo=CT).timestamp()


def days():
    return [DIAG + timedelta(days=i) for i in range((STOP - DIAG).days + 1)]


def initialize(st):
    digest = hashlib.sha256(
        PROTOCOL.read_bytes() + PROTOCOL.with_name("ercot_amendments.md").read_bytes()
    ).hexdigest()
    if st.get("registration") not in (None, digest):
        raise ValueError("registration hash mismatch")
    if not st.get("started"):
        st.set("started", time.time())
        st.set("registration", digest)
    existing = {r["day"] for r in st.events()}
    for day in days():
        if str(day) not in existing:
            st.put(
                {
                    "event": event_for(day),
                    "day": str(day),
                    "diagnostic": day == DIAG,
                    "editions": {},
                    "selection": None,
                    "final": None,
                    "exchange": None,
                }
            )


def write_json(path, obj):
    atomic(path, (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode())


def capture_edition(st, api, r, day, h, clock):
    end = clock + 300
    raw, receipt = api.get("hourly-display", DISPLAY, deadline=end)
    issued, vals = parse_display(raw, day)
    if issued.timestamp() != clock:
        return
    if set(vals) != {f"{n:02d}00" for n in range(1, h + 1)}:
        return
    serial = str(h)
    stage = {
        "clock": utc(clock),
        "received": receipt["received"],
        "receipt": receipt["id"],
        "peak_mw": str(max(map(D, vals.values()))),
        "hours": vals,
    }
    listing = r.get("listing") or {}
    if not 0 <= receipt["received"] - listing.get("received", 0) <= 600:
        # Preserve source if preceding pre-issued listing was unavailable.
        stage["state"] = "missing listing"
    elif not listing["markets"]:
        stage["state"] = "no listed thresholds"
    else:
        selected = choose(listing["markets"], vals, receipt["received"])
        stage["listing_requests"] = listing["requests"]
        stage["state"] = "crossing" if selected else "no crossing"
        if selected and not r["selection"]:
            prior = [r["editions"].get(str(i), {}).get("state") for i in range(1, h)]
            reliable = all(v in ("no crossing", "no listed thresholds") for v in prior)
            sel = {
                "market": selected,
                "source": stage,
                "hour": h,
                "first_crossing_identified": reliable,
                "decision": None,
                "arrival": None,
            }
            r["selection"] = sel
            r["editions"][serial] = stage
            st.put(r)
            # For gaps log the first actually observed crossing descriptively, never count it as first.
            obtain_decision(st, api, r)
    r["editions"][serial] = stage
    st.put(r)


def obtain_decision(st, api, r):
    sel = r["selection"]
    end = sel["source"]["received"] + 10
    if time.time() >= end:
        sel["decision"] = {"state": "missing decision clock"}
        sel["arrival"] = {"state": "arrival anchor missing"}
        st.put(r)
        return
    try:
        sel["decision"] = market_book(api, sel["market"], st.get("fees"), end)
        st.put(r)
    except Exception as exc:
        st.incident("decision", exc)


def obtain_arrival(st, api, r):
    sel = r["selection"]
    decision = sel["decision"]
    if "received" not in decision:
        sel["arrival"] = {"state": "arrival anchor missing"}
        st.put(r)
        return
    when = decision["received"] + 60
    end = when + 10
    if time.time() < when:
        return
    market = sel["market"]
    if not sel.get("first_arrival_book"):
        if time.time() >= end:
            sel["arrival"] = {"state": "missing arrival clock"}
            st.put(r)
            return
        try:
            sel["first_arrival_book"] = market_book(api, market, st.get("fees"), end)
            st.put(r)
        except Exception as exc:
            st.incident("arrival depth", exc)
            return
    # Fix the first returned depth before any subsequent metadata lookup/restart.
    arr = dict(sel["first_arrival_book"])
    verify_end = min(end + 3, arr["received"] + 3)
    if time.time() >= verify_end:
        arr["depth_state"] = arr["state"]
        arr["market_status"] = "unobserved"
        if arr["state"] not in KNOWN_MISSES:
            arr["state"] = "missing arrival market status"
        sel["arrival"] = arr
        st.put(r)
        return
    try:
        m, ref = api.json(
            "arrival-status", "/markets/" + market["ticker"], deadline=verify_end
        )
        if not m or m["market"]["ticker"] != market["ticker"]:
            raise ValueError("missing live status")
        current = m["market"]
        arr["market_status_receipt"] = ref["id"]
        arr["market_status"] = current["status"]
        if not ts(current["open_time"]) <= arr["received"] < ts(current["close_time"]):
            arr["state"] = "market closed"
        elif current["status"] != "active" and arr["state"] not in KNOWN_MISSES:
            arr["state"] = "unknown active status at arrival"
        elif (
            arr["state"] == "inside cap"
            and decision.get("ask_cents") is not None
            and D(arr["ask_cents"]) > D(decision["ask_cents"])
        ):
            arr["state"] = "above initial ask"
        sel["arrival"] = arr
        st.put(r)
    except Exception as exc:
        st.incident("arrival status", exc)


def source_day_done(r):
    return bool(r["selection"]) or len(r["editions"]) == 23


def execution(r):
    sel = r["selection"]
    if not sel:
        if len(r["editions"]) < 23:
            return "pending"
        return (
            "no crossing"
            if all(
                s["state"] in ("no crossing", "no listed thresholds")
                for s in r["editions"].values()
            )
            else "unknown first crossing"
        )
    if not sel["first_crossing_identified"]:
        return "unknown first crossing"
    d = sel.get("decision")
    a = sel.get("arrival")
    if not d or not a:
        return "pending"
    # Either known failed requirement rules out a supported one-contract purchase.
    if d["state"] in KNOWN_MISSES or a["state"] in KNOWN_MISSES:
        return "observed nonpurchase"
    if d["state"] == a["state"] == "inside cap":
        return "executable"
    return "unknown execution"


def complete(r):
    return bool(
        r["final"]
        and source_day_done(r)
        and (not r["selection"] or r["exchange"] and r["selection"]["arrival"])
    )


def tick(st, api, out):
    now = time.time()
    st.beat(now, "collector")
    rows = st.events()
    # Highest priority after restart is the original selected contract's on-clock books.
    for r in rows:
        if not r["selection"]:
            continue
        if not r["selection"]["decision"]:
            obtain_decision(st, api, r)
        if r["selection"]["decision"] and not r["selection"]["arrival"]:
            obtain_arrival(st, api, r)
    rows = st.events()
    today = calendar(now)
    for r in rows:
        day = date.fromisoformat(r["day"])
        if day > today:
            continue
        for h in range(1, 24):
            clock = stamp(day, h, 20)
            s = str(h)
            if s in r["editions"] or r["selection"]:
                continue
            if now >= clock + 300:
                r["editions"][s] = {"state": "missing edition", "clock": utc(clock)}
                st.put(r)
                continue
            if r.get("listing_hour") != h and clock - 240 <= now < clock:
                if time.time() - r.get("list_attempt", 0) >= 20:
                    r["list_attempt"] = time.time()
                    st.put(r)
                    try:
                        r["listing"] = normalized_listing(api, day)
                        r["listing_hour"] = h
                        st.put(r)
                    except Exception as exc:
                        st.incident("preissued listing", exc)
            if (
                clock <= time.time() < clock + 300
                and time.time() - r.get("source_attempt", 0) >= 14
            ):
                r["source_attempt"] = time.time()
                st.put(r)
                try:
                    capture_edition(st, api, r, day, h, clock)
                except Exception as exc:
                    st.incident("hourly edition", exc)
            break
    if now >= stamp(STOP + timedelta(days=8), 6, 0):
        return export(st, out, time.time())
    # Never let archive/fee work block an imminent quote or source deadline.
    critical = any(
        r["selection"]
        and not r["selection"]["arrival"]
        or any(
            stamp(date.fromisoformat(r["day"]), h, 20) - 12
            <= time.time()
            < stamp(date.fromisoformat(r["day"]), h, 20) + 300
            and str(h) not in r["editions"]
            and not r["selection"]
            for h in range(1, 24)
        )
        for r in st.events()
    )
    if not critical:
        if not st.get("fees") or now - st.get("fees")["received"] > 21600:
            if now - st.get("fee_attempt", 0) > 60:
                st.set("fee_attempt", now)
                try:
                    st.set("fees", fees(api))
                except Exception as exc:
                    st.incident("fees", exc)
        for r in st.events():
            day = date.fromisoformat(r["day"])
            if (
                day >= today
                or now < stamp(day + timedelta(days=1), 5, 50)
                or complete(r)
                or now < r.get("settle_retry", 0)
            ):
                continue
            r["settle_retry"] = now + 900
            st.put(r)
            try:
                if not r["final"]:
                    r["final"] = first_csv(api, day)
                    st.put(r)
                if r["selection"] and not r["exchange"]:
                    r["exchange"] = settlement(api, r["selection"]["market"]["ticker"])
                    st.put(r)
            except Exception as exc:
                st.incident("official/settlement", exc)
        if not st.get("startup_probe") and now - st.get("startup_attempt", 0) > 60:
            st.set("startup_attempt", now)
            try:
                start_probe(st, api)
            except Exception as exc:
                st.incident("diagnostic startup", exc)
    diagnostic_arrival(st, api)
    return export(st, out, time.time())


def diagnostic_arrival(st, api):
    pr = st.get("startup_probe")
    if not pr or not pr.get("book") or pr.get("arrival"):
        return
    due = pr["book"]["received"] + 60
    if time.time() < due:
        return
    if time.time() >= due + 10:
        pr["arrival"] = {"state": "missing diagnostic arrival window"}
    else:
        try:
            pr["arrival"] = market_book(api, pr["market"], st.get("fees"), due + 10)
        except Exception as exc:
            st.incident("diagnostic arrival", exc)
            return
        pr["actual_delay_seconds"] = pr["arrival"]["received"] - pr["book"]["received"]
    st.set("startup_probe", pr)


def start_probe(st, api):
    if st.get("startup_probe") or calendar(time.time()) != DIAG:
        return
    listing = normalized_listing(api, DIAG)
    raw, ref = api.get("diagnostic-source", DISPLAY)
    issued, vals = parse_display(raw, DIAG)
    if not vals or issued.date() != DIAG:
        raise ValueError("no diagnostic operating-day totals")
    m = choose(listing["markets"], vals, ref["received"])
    rec = {
        "day": str(DIAG),
        "source_utc": utc(issued.timestamp()),
        "received_utc": utc(ref["received"]),
        "source_id": ref["id"],
        "hours": vals,
        "peak_mw": str(max(map(D, vals.values()))),
        "listing_requests": listing["requests"],
        "listed": len(listing["markets"]),
        "market": m,
        "counts_in_pilot": False,
        "source_receipt_age_seconds": ref["received"] - issued.timestamp(),
        "day_eligibility": "left-truncated Dec 8 diagnostic",
        "within_frozen_edition_window": 0 <= ref["received"] - issued.timestamp() < 300,
    }
    st.set("startup_selection", rec)
    if m:
        rec["book"] = market_book(api, m, st.get("fees"), time.time() + 10)
    st.set("startup_probe", rec)


def observation(r):
    selected = r["selection"] or {}
    src = selected.get("source") or next(
        (
            v
            for _, v in sorted(r["editions"].items(), key=lambda x: -int(x[0]))
            if v.get("hours")
        ),
        {},
    )
    final = r["final"] or {}
    ex = r["exchange"] or {}
    market = selected.get("market") or {}
    dec = selected.get("decision") or {}
    arr = selected.get("arrival") or {}
    comp = matched_hours(src["hours"], final) if final and src.get("hours") else {}
    state = execution(r)
    cost = None
    net = None
    fee = None
    if state in ("observed nonpurchase", "no crossing"):
        cost = net = fee = D(0)
    elif state == "executable":
        cost = D(arr["all_in"])
        fee = D(arr["fee_cents"])
        if ex:
            net = D(ex["payout_cents"]) - cost
    return {
        "operating_day": r["day"],
        "diagnostic": r["diagnostic"],
        "event": r["event"],
        "state": state,
        "complete": complete(r),
        "eligible_edition_count": sum(
            bool(v.get("hours")) for v in r["editions"].values()
        ),
        "missing_edition_or_listing_count": sum(
            v["state"].startswith("missing") for v in r["editions"].values()
        ),
        "selection_hour": selected.get("hour"),
        "first_crossing_identified": selected.get("first_crossing_identified"),
        "ticker": market.get("ticker"),
        "threshold_mw": market.get("floor_strike"),
        "edition_clock_utc": src.get("clock"),
        "source_receipt_utc": utc(src.get("received")),
        "preliminary_peak_mw": src.get("peak_mw"),
        "decision_status": dec.get("state"),
        "decision_receipt_utc": utc(dec.get("received")),
        "decision_ask_cents": dec.get("ask_cents"),
        "decision_size": dec.get("size"),
        "arrival_status": arr.get("state"),
        "arrival_receipt_utc": utc(arr.get("received")),
        "arrival_ask_cents": arr.get("ask_cents"),
        "arrival_size": arr.get("size"),
        "official_publication": final.get("published"),
        "official_received_utc": utc(final.get("received")),
        "official_peak_mw": final.get("peak_mw"),
        "official_minus_prelim_peak_mw": str(D(final["peak_mw"]) - D(src["peak_mw"]))
        if final and src.get("peak_mw")
        else None,
        "paired_hours": comp.get("paired_hours"),
        "revised_hours": comp.get("changed_hours"),
        "largest_downward_revision_mw": comp.get("largest_downward_revision_mw"),
        "exchange_settled_utc": ex.get("settled_utc"),
        "exchange_payout_cents": ex.get("payout_cents"),
        "official_implied_yes_payout_cents": int(
            D(final["peak_mw"]) > D(str(market["floor_strike"]))
        )
        * 100
        if final and market
        else None,
        "actual_fractional_settlement": D(ex["payout_cents"]) not in (0, 100)
        if ex
        else None,
        "fee_cents": str(fee) if fee is not None else None,
        "cost_cents": str(cost) if cost is not None else None,
        "candidate_net_cents": str(net) if net is not None else None,
        "cash_net_cents": "0",
        "paired_improvement_cents": str(net) if net is not None else None,
    }


def review(out, rows):
    obs = [observation(r) for r in rows]
    known = [r for r in obs if r["candidate_net_cents"] is not None]
    unknown = [
        r
        for r in obs
        if r["state"] in ("unknown execution", "unknown first crossing", "pending")
    ]
    fills = [r for r in obs if r["state"] == "executable"]
    done = len(known)
    total = sum((D(r["candidate_net_cents"]) for r in known), D(0))
    cost = sum((D(r["cost_cents"]) for r in known), D(0))
    paid = sum(r["state"] == "executable" for r in known)
    best = min(
        known, key=lambda r: (-D(r["candidate_net_cents"]), r["event"]), default=None
    )
    decision = "retire" if not fills and not unknown else "collect more data"
    reason = (
        "Zero eligible days had a qualifying direct one-lot. All first-crossing and execution opportunities had known dispositions."
        if decision == "retire"
        else "Zero executable opportunities were confirmed and at least one date lacked first-crossing or execution evidence."
        if not fills
        else "The development cohort contains displayed one-lot executions. Independent evidence is required before a paper test."
    )
    data = {
        "decision": decision,
        "reason": reason,
        "calendar_operating_days": len(rows),
        "known_pnl_days": done,
        "unknown_first_crossing_or_execution_days": len(unknown),
        "executable_days": len(fills),
        "scored_executable_days": paid,
        "net_cents_per_known_operating_day": float(total / done) if done else None,
        "paired_improvement_vs_cash_per_known_day": float(total / done)
        if done
        else None,
        "return_on_deployed_cost_pct": float(100 * total / cost) if cost else None,
        "known_net_after_one_cent_worse": float((total - paid) / done)
        if done
        else None,
        "best_day": best and best["operating_day"],
        "mean_net_without_best_day": float(
            (total - D(best["candidate_net_cents"])) / (done - 1)
        )
        if done > 1
        else None,
        "source_final_paired_days": sum(bool(r["paired_hours"]) for r in obs),
        "missing_first_complete_csv_days": sum(
            r["official_publication"] is None for r in obs
        ),
        "missing_settlement_on_selected_days": sum(
            bool(r["ticker"]) and r["exchange_payout_cents"] is None for r in obs
        ),
        "execution_states": dict(Counter(r["state"] for r in obs)),
    }
    monthly = {r["operating_day"][:7]: 0 for r in obs}
    for r in fills:
        monthly[r["operating_day"][:7]] += 1
    nets = [float(r["candidate_net_cents"]) for r in known]
    ci = None
    if len(nets) >= 2:
        rng = date_indices(len(nets))
        ci = interval(
            [sum(nets[next(rng)] for _ in nets) / len(nets) for _ in range(5000)]
        )
    sd = stdev(nets) if len(nets) >= 2 else None
    powered = (
        ceil(((NormalDist().inv_cdf(0.9875) + NormalDist().inv_cdf(0.8)) * sd) ** 2)
        if sd and paid >= 2 and done >= 10
        else None
    )
    data.update(
        supported_days_by_month=monthly,
        net_and_improvement_ci97_5=ci,
        development_sd_cents=sd,
        power_events_80pct_for_1c=powered,
        uncertainty_method="5000 whole operating-date draws seeded 1207; 97.5% interval for two probes; independent operating days assumed in power projection",
    )
    write_json(out / "review.json", data)
    brief = f"# ERCOT first-crossing feasibility\n\n**{decision.capitalize()}.** {reason}\n\n{done} of {len(rows)} calendar operating days have identifiable candidate P&L. {len(fills)} days supported a displayed purchase. {data['source_final_paired_days']} have preliminary and first-complete official hourly values. Holding cash earns zero on each matched day.\n\n"
    brief += "| Measure | Result |\n|---|---:|\n" + "".join(
        f"| {label} | {data[key] if data[key] is not None else 'unavailable'} |\n"
        for label, key in [
            (
                "Net and paired gain over cash, ¢ per known day",
                "net_cents_per_known_operating_day",
            ),
            ("Adjusted 97.5% interval, ¢ per known day", "net_and_improvement_ci97_5"),
            ("Displayed one-lots by fixture month", "supported_days_by_month"),
            (
                "Estimated independent operating days for 1¢ at 80% power",
                "power_events_80pct_for_1c",
            ),
            ("Missing first complete official CSVs", "missing_first_complete_csv_days"),
            (
                "Missing settlements on selected days",
                "missing_settlement_on_selected_days",
            ),
            ("Return on one-contract cost, %", "return_on_deployed_cost_pct"),
            ("Net at 1¢ worse execution", "known_net_after_one_cent_worse"),
            ("Net excluding best operating day", "mean_net_without_best_day"),
            (
                "First-crossing or execution gaps",
                "unknown_first_crossing_or_execution_days",
            ),
        ]
    )
    brief += (
        "\n[Operating-day ledger](event_ledger.csv) · [Numerical review](review.json)\n"
    )
    atomic(out / "review.md", brief.encode())
    return data


def export(st, out, now):
    rows = st.events()
    target = [r for r in rows if not r["diagnostic"]]
    obs = [observation(r) for r in target]
    activity = []
    for r in rows:
        day = date.fromisoformat(r["day"])
        if r["selection"]:
            s = r["selection"]
            if not s["decision"]:
                activity.append(
                    (max(now, s["source"]["received"]), "decision direct book")
                )
            elif not s["arrival"]:
                activity.append(
                    (
                        max(now, s["decision"].get("received", now) + 60),
                        "arrival direct book",
                    )
                )
        else:
            for h in range(1, 24):
                c = stamp(day, h, 20)
                if str(h) not in r["editions"] and c + 300 > now:
                    activity.append((max(now, c), "official hourly edition"))
                    break
        if not complete(r):
            t = stamp(day + timedelta(days=1), 5, 50)
            activity.append(
                (
                    max(now, t, r.get("settle_retry", 0)),
                    "first complete CSV / settlement",
                )
            )
    pr = st.get("startup_probe")
    if pr and pr.get("book") and not pr.get("arrival"):
        activity.append(
            (max(now, pr["book"]["received"] + 60), "diagnostic arrival book")
        )
    next_at, kind = min(activity, default=(None, None))
    end = stamp(STOP + timedelta(days=8), 6, 0)
    finished = all(complete(r) for r in target) or now >= end
    states = Counter(r["state"] for r in obs)
    result = {
        "started_utc": utc(st.get("started")),
        "last_heartbeat_utc": utc(st.lastbeat(now)),
        "updated_utc": utc(now),
        "read_only": True,
        "first_operating_day": str(START),
        "last_operating_day": str(STOP),
        "target_days": len(target),
        "completed_days": sum(r["complete"] for r in obs),
        "source_paired_days": sum(bool(r["paired_hours"]) for r in obs),
        "selected_days": sum(r["first_crossing_identified"] is True for r in obs),
        "executable_days": states["executable"],
        "missing_days": states["unknown execution"] + states["unknown first crossing"],
        "missing_settlement_days": sum(
            r["state"] == "executable" and r["candidate_net_cents"] is None for r in obs
        ),
        "collection_complete": finished,
        "next_collection_utc": utc(next_at) if not finished else None,
        "next_collection_kind": kind if not finished else None,
        "decision": None,
        "diagnostic": st.get("startup_probe"),
        "public_requests": st.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],
        "states": dict(states),
        "recent_incidents": [
            {"utc": utc(t), "scope": op, "detail": msg}
            for t, op, msg in st.db.execute(
                "SELECT time,operation,detail FROM incidents ORDER BY time DESC LIMIT 4"
            )
        ],
    }
    allobs = [observation(r) for r in rows]
    f = io.StringIO()
    w = csv.DictWriter(f, fieldnames=list(allobs[0]))
    w.writeheader()
    w.writerows(allobs)
    atomic(out / "event_ledger.csv", f.getvalue().encode())
    if finished:
        data = review(out, target)
        result.update(decision=data["decision"], review_path=str(out / "review.md"))
    write_json(out / "status.json", result)
    return result


def run(root, out, once):
    root.mkdir(exist_ok=True, parents=True)
    out.mkdir(exist_ok=True, parents=True)
    with (root / "collector.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        st = Store(root)
        api = Public(st)
        initialize(st)
        while True:
            try:
                res = tick(st, api, out)
            except Exception as exc:
                st.incident("collector", exc)
                if once:
                    raise
                time.sleep(2)
                continue
            if res["collection_complete"] or once:
                return
            now = time.time()
            n = ts(res["next_collection_utc"])
            remaining = n - now
            time.sleep(
                0.35
                if remaining < 1
                and res["next_collection_kind"]
                in ("arrival direct book", "decision direct book")
                else min(15, max(0.5, remaining))
                if remaining > 0
                else 2
            )


def verify(root):
    con = sqlite3.connect(
        f"file:{(root / 'observations.sqlite').resolve()}?mode=ro", uri=True
    )
    con.execute("BEGIN")
    hashes = {x[0] for x in con.execute("SELECT DISTINCT body_hash FROM requests")}
    for h in hashes:
        body = gzip.decompress(
            (root / "responses" / h[:2] / (h + ".json.gz")).read_bytes()
        )
        if hashlib.sha256(body).hexdigest() != h:
            raise ValueError("raw hash mismatch")

    class Archived:
        pages = Public.pages

        def __init__(self, ids):
            self.ids = iter(ids)

        def get(self, stage, url, params=(), deadline=None):
            i = next(self.ids)
            at, end, path, par, code, h, dateh, age, last = con.execute(
                "SELECT sent,received,path,params,status,body_hash,server_date,age,last_modified FROM requests JOIN http_headers ON request_id=id WHERE id=?",
                (i,),
            ).fetchone()
            if path != url or {str(k): str(v) for k, v in json.loads(par)} != {
                str(k): str(v) for k, v in dict(params).items()
            }:
                raise ValueError("offline request mismatch")
            ref = {
                "id": i,
                "sent": at,
                "received": end,
                "status": code,
                "body_hash": h,
                "server_date": dateh,
                "age": age,
                "last_modified": last,
            }
            data = gzip.decompress(
                (root / "responses" / h[:2] / (h + ".json.gz")).read_bytes()
            )
            return (data if code == 200 else None), ref

        def json(self, stage, path, params=(), deadline=None):
            raw, ref = self.get(stage, BASE + path, params, deadline)
            return (json.loads(raw) if raw is not None else None), ref

    counts = Counter()

    def check_market_and_books(day, market, source, source_at, listing_ids, book_rows):
        listing = normalized_listing(Archived(listing_ids), day)
        if choose(listing["markets"], source, source_at) != market:
            raise ValueError("offline frozen selection differs")
        counts["selections"] += 1
        for q in book_rows:
            if not q or not q.get("request"):
                continue
            cost = fees(Archived(q["fee_requests"])) if q.get("fee_requests") else None
            redo = market_book(Archived([q["request"]]), market, cost, float("inf"))
            if q != redo:
                raise ValueError("offline direct book differs")
            counts["books"] += 1

    pr = con.execute("SELECT data FROM meta WHERE key='startup_probe'").fetchone()
    if pr:
        item = json.loads(pr[0])
        if item.get("market"):
            source_raw, ref = Archived([item["source_id"]]).get(
                "diagnostic-source", DISPLAY
            )
            issued, v = parse_display(source_raw, DIAG)
            if utc(issued.timestamp()) != item["source_utc"] or v != item["hours"]:
                raise ValueError("startup edition differs")
            check_market_and_books(
                DIAG,
                item["market"],
                v,
                ref["received"],
                item["listing_requests"],
                [item.get("book"), item.get("arrival")],
            )
    checked = 0
    for (dat,) in con.execute("SELECT data FROM events"):
        r = json.loads(dat)
        day = date.fromisoformat(r["day"])
        sel = r["selection"]
        if sel:
            src = sel["source"]
            check_market_and_books(
                day,
                sel["market"],
                src["hours"],
                src["received"],
                src["listing_requests"],
                [sel.get("decision"), sel.get("first_arrival_book")],
            )
        final = r["final"]
        if final:
            ids = [
                final["catalog"]["id"],
                *[x["receipt"]["id"] for x in final["checked"]],
            ]
            if first_csv(Archived(ids), day) != final:
                raise ValueError("first-complete official CSV differs")
            counts["csvs"] += 1
        ex = r["exchange"]
        if ex:
            ids = [
                ex["cutoff_request"],
                *[
                    i
                    for (i,) in con.execute(
                        "SELECT id FROM requests WHERE stage='settlement' AND id>? AND id<=? ORDER BY id",
                        (ex["cutoff_request"], ex["receipt"]["id"]),
                    )
                ],
            ]
            if settlement(Archived(ids), ex["ticker"]) != ex:
                raise ValueError("exchange payout differs")
            counts["settlements"] += 1
        for v in r["editions"].values():
            if "receipt" not in v:
                continue
            h = con.execute(
                "SELECT body_hash FROM requests WHERE id=?", (v["receipt"],)
            ).fetchone()[0]
            raw = gzip.decompress(
                (root / "responses" / h[:2] / (h + ".json.gz")).read_bytes()
            )
            issued, vals = parse_display(raw, date.fromisoformat(r["day"]))
            if vals != v["hours"] or utc(issued.timestamp()) != v["clock"]:
                raise ValueError("edition replay mismatch")
            checked += 1
    print(
        json.dumps(
            {
                "raw_hashes_verified": len(hashes),
                "editions_reproduced": checked,
                "frozen_selections_rebuilt": counts["selections"],
                "direct_books_rebuilt": counts["books"],
                "first_complete_csvs_rebuilt": counts["csvs"],
                "exchange_payouts_rebuilt": counts["settlements"],
                "sqlite_integrity": con.execute("PRAGMA quick_check").fetchone()[0],
            }
        )
    )


def main():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("command", choices=["run", "once", "status", "verify"])
    p.add_argument("--data-dir", type=Path, default=DEFAULT)
    p.add_argument("--results", type=Path, default=RESULTS)
    a = p.parse_args()
    if a.command == "verify":
        return verify(a.data_dir)
    if a.command == "status":
        j = json.loads((a.results / "status.json").read_text())
        j["heartbeat_age_seconds"] = round(time.time() - ts(j["last_heartbeat_utc"]), 2)
        print(json.dumps(j, indent=2))
        return
    run(a.data_dir, a.results, a.command == "once")


if __name__ == "__main__":
    main()
