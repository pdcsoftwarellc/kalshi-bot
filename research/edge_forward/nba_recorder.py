"""Read-only NBA points-ladder collection. Default runner accepts only public market GETs."""

from __future__ import annotations
import argparse, csv, fcntl, hashlib, io, json, time
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

if __package__:
    from .nba_store import API, Store, DEFAULT, atomic, dump, ts, utc
    from .nba_rules import selection, taker_fee
    from .nba_review import EXECUTABLE, leg as arm_accounting, write_review
else:
    from nba_store import API, Store, DEFAULT, atomic, dump, ts, utc
    from nba_rules import selection, taker_fee
    from nba_review import EXECUTABLE, leg as arm_accounting, write_review

SERIES = "KXNBAPTS"
WINNER = "KXNBAGAME"
EAST = ZoneInfo("America/New_York")
GAMES = 30
DATES = 10
BATCH = 75
FIELDS = (
    "ticker",
    "event_ticker",
    "market_type",
    "custom_strike",
    "floor_strike",
    "strike_type",
    "rules_primary",
    "rules_secondary",
    "open_time",
    "close_time",
    "expected_expiration_time",
    "status",
    "volume_fp",
    "fee_waiver_expiration_time",
)
PROTOCOL = Path(__file__).with_name("nba_protocol.md")


def fixture(e):
    return datetime.strptime(e.partition("-")[2][:7], "%y%b%d").date().isoformat()


def levels(b):
    vals = b.get("orderbook_fp") or {}
    if any(
        not isinstance(vals.get(side), list) for side in ("yes_dollars", "no_dollars")
    ):
        raise ValueError("missing depth field in direct orderbook")

    def best(side):
        points = [
            (Decimal(p), Decimal(q)) for p, q in vals.get(side, []) if Decimal(q) > 0
        ]
        return max(points, key=lambda v: v[0]) if points else (None, None)

    yes, ys = best("yes_dollars")
    no, ns = best("no_dollars")
    return {
        "bid": float(yes * 100) if yes is not None else None,
        "ask": float((1 - no) * 100) if no is not None else None,
        "bid_size": float(ys) if ys is not None else None,
        "ask_size": float(ns) if ns is not None else None,
    }


def direct_books(api, stage, tickers, deadline=None):
    tickers = sorted(set(tickers))
    quotes = {}
    refs = []
    for ix in range(0, len(tickers), BATCH):
        group = tickers[ix : ix + BATCH]
        d, ref = api.get(
            stage, "/markets/orderbooks", [("tickers", t) for t in group], deadline
        )
        if not d or not isinstance(d.get("orderbooks"), list):
            raise ValueError("missing orderbook batch")
        refs.append(ref)
        for b in d["orderbooks"]:
            if b["ticker"] not in group or b["ticker"] in quotes:
                raise ValueError("unrelated or duplicate orderbook")
            quotes[b["ticker"]] = {
                **levels(b),
                "sent": ref["sent"],
                "received": ref["received"],
                "request": ref["id"],
            }
    return quotes, refs


def board(api, event, stage, d, deadline=None):
    ms, rs, _ = api.pages(
        stage, "/markets", {"event_ticker": event, "limit": 1000}, "markets", deadline
    )
    normalized = {}
    for m in ms:
        if m["event_ticker"] != event or m["ticker"] in normalized:
            raise ValueError("unexpected/duplicate ladder ticker")
        if ts(m["open_time"]) <= d < ts(m["close_time"]) and m["status"] == "active":
            normalized[m["ticker"]] = {k: m.get(k) for k in FIELDS}
    start = rs[0]["sent"]
    qw, bs = direct_books(api, stage, normalized, deadline)
    return {
        "event": event,
        "listing_requests": rs,
        "book_requests": bs,
        "sent": start,
        "received": max(r["received"] for r in rs + bs),
        "markets": normalized,
        "books": qw,
        "complete": set(qw) == set(normalized),
        "missing_tickers": sorted(set(normalized) - set(qw)),
    }


def valid(q):
    return (
        q is not None
        and q.get("bid") is not None
        and q.get("ask") is not None
        and 0 < q["bid"] < q["ask"] < 100
    )


def moved(h, t, ticker):
    a = h["books"].get(ticker)
    b = t["books"].get(ticker)
    if a is None or b is None or a["received"] >= b["received"]:
        return False
    av = h["markets"].get(ticker, {}).get("volume_fp")
    bv = t["markets"].get(ticker, {}).get("volume_fp")
    volume_changed = av is not None and bv is not None and Decimal(bv) > Decimal(av)
    return volume_changed or a["bid"] != b["bid"] or a["ask"] != b["ask"]


def decide(r, fees, lastbeat, now):
    d = r["decision"]
    head = r.get("head")
    tail = r.get("tail")
    row = {
        "scored_at": now,
        "last_heartbeat": lastbeat,
        "priceable": False,
        "direct_priceable": False,
        "arms": {},
    }
    if r["schedule_seen"] > d or r["schedule_seen"] < d - 90:
        return {**row, "reason": "missing predecision schedule confirmation"}
    if lastbeat is None or d - lastbeat > 90:
        return {**row, "reason": "heartbeat gap"}
    if not head or not tail or not head["complete"] or not tail["complete"]:
        return {**row, "reason": "missing full board"}
    if not (
        d - 60
        <= head["sent"]
        <= head["received"]
        < tail["sent"]
        <= tail["received"]
        < d
    ):
        return {**row, "reason": "decision receipt outside frozen minute"}
    if not tail["markets"]:
        return {**row, "reason": "no open points strikes"}
    if not fees or fees["received"] >= d or d - fees["received"] > 86400:
        return {**row, "reason": "missing as-issued fees"}
    quotes = {
        t: {**q, "end": d, "active": moved(head, tail, t)}
        for t, q in tail["books"].items()
    }
    all_direct = {t: {**q, "active": True} for t, q in quotes.items()}
    ca, co, au, why = selection(
        r["event"], d, tail["markets"].values(), quotes, fees["values"]
    )
    _, _, other, _ = selection(
        r["event"], d, tail["markets"].values(), all_direct, fees["values"]
    )
    row.update(
        reason=why,
        priceable=bool(au["comparable_triples"] and why != "missing fee"),
        direct_priceable=bool(other["comparable_triples"]),
        audit=au,
        direct_audit=other,
        direct_two_sided=sum(valid(q) for q in quotes.values()),
        active_two_sided=sum(valid(q) and q["active"] for q in quotes.values()),
        full_ladder_size=len(tail["markets"]),
        fee_requests=fees["refs"],
    )
    for name, leg in (("candidate", ca), ("control", co)):
        if leg:
            row["arms"][name] = {"selection": leg, "arrival": None, "settlement": None}
    return row


def schedule(st, api):
    all_events, refs, pages = api.pages(
        "schedule",
        "/events",
        {
            "series_ticker": WINNER,
            "status": "open",
            "with_milestones": "true",
            "limit": 200,
        },
        "events",
    )
    existing = {r["event"]: r for r in st.events()}
    rcount = 0
    scheduled = {}
    for payload, ref in zip(pages, refs, strict=True):
        offered = {e["event_ticker"] for e in payload["events"]}
        for m in payload.get("milestones", []):
            if m.get("type") != "basketball_game" or not m.get("start_date"):
                continue
            for w in offered & set(m.get("primary_event_tickers") or []):
                if not w.startswith(WINNER + "-"):
                    continue
                e = SERIES + w[len(WINNER) :]
                proposed = (ts(m["start_date"]), m["id"], ref)
                if e in scheduled and scheduled[e][:2] != proposed[:2]:
                    raise ValueError("conflicting milestone schedules")
                scheduled[e] = proposed
    begun = st.get("started")
    checkpoint = st.get("checkpoint")
    for e, (tip, mid, ref) in scheduled.items():
        d = tip - 1800
        if d < begun or (checkpoint and d > checkpoint["decision"]):
            continue
        r = existing.get(
            e,
            {
                "event": e,
                "date": fixture(e),
                "first_seen": ref["received"],
                "result": None,
            },
        )
        changed = r.get("tip") != tip or r.get("milestone") != mid
        if changed and r.get("result"):
            post = {"tip": tip, "milestone": mid}
            if r.get("latest_postdecision_revision") != post:
                st.revision({**r, "tip": tip}, mid, ref)
                r["latest_postdecision_revision"] = post
                st.put(r)
            continue
        if r.get("result"):
            continue
        if (
            r.get("schedule_seen") is not None
            and r.get("decision", 1e30) <= ref["received"]
        ):
            # A page received past the original cutoff cannot replace the last knowable tip.
            if changed:
                post = {"tip": tip, "milestone": mid}
                if r.get("latest_postdecision_revision") != post:
                    st.revision({**r, "tip": tip}, mid, ref)
                    r["latest_postdecision_revision"] = post
                    st.put(r)
            continue
        if changed:
            r.update(tip=tip, decision=d, milestone=mid)
            for key in ("head", "tail", "head_attempt", "tail_attempt"):
                r.pop(key, None)
            st.revision(r, mid, ref)
            rcount += 1
        r["schedule_seen"] = ref["received"]
        r["schedule_request"] = ref["id"]
        st.put(r)
    last = refs[-1]["received"]
    st.set("last_schedule", last)
    st.beat(
        last,
        "schedule",
        {
            "winner_events": len(all_events),
            "matched_milestones": len(scheduled),
            "revisions": rcount,
        },
    )
    return len(scheduled)


def fee_state(st, api):
    s, r = api.get("fees", "/series/" + SERIES)
    ch, c = api.get(
        "fees",
        "/series/fee_changes",
        {"series_ticker": SERIES, "show_historical": "true"},
    )
    os, refs, _ = api.pages(
        "fees", "/events/fee_changes", {"limit": 1000}, "event_fee_changes"
    )
    v = {
        SERIES: {
            **{k: s["series"][k] for k in ("fee_type", "fee_multiplier")},
            "changes": ch["series_fee_change_arr"],
        },
        "overrides": [z for z in os if z["event_ticker"].startswith(SERIES + "-")],
    }
    st.set(
        "fees",
        {
            "received": refs[-1]["received"],
            "values": v,
            "refs": [q["id"] for q in [r, c, *refs]],
        },
    )


def arrival_disposition(q, start, end):
    if (
        not q
        or q.get("sent") is None
        or q.get("received") is None
        or not start <= q["sent"] <= q["received"] < end
    ):
        return "missing arrival window"
    if "ask" not in q:
        return "missing two-sided arrival quote"
    # Both raw depth arrays must have been present to normalize a direct book. An
    # explicit empty ask side is therefore known even though it has no price.
    if q["ask"] is None:
        return "no displayed YES ask"
    if q.get("ask_size") is None:
        return "missing arrival ask size"
    if q["ask_size"] < 1:
        return "less than one contract at best ask"
    return EXECUTABLE if valid(q) else "missing two-sided arrival quote"


def record_arrivals(st, api, group, now):
    d = group[0]["decision"]
    armrows = [
        (r, n, a)
        for r in group
        for n, a in r["result"]["arms"].items()
        if a["arrival"] is None
    ]
    if not armrows:
        return
    start = d + 60
    end = start + 15
    if now >= end:
        for r, n, a in armrows:
            a["arrival"] = {"status": "missing arrival window"}
            st.put(r)
        return
    feeinfo = st.get("fees")
    quotes, refs = direct_books(
        api,
        "arrival-" + str(int(d)),
        [a["selection"]["ticker"] for _, _, a in armrows],
        end,
    )
    for r, n, a in armrows:
        t = a["selection"]["ticker"]
        q = quotes.get(t)
        if q is None:
            # A missing ticker in a nominally successful batch can be retried until expiry.
            continue
        status = arrival_disposition(q, start, end)
        rec = {"status": status, "quote": q, "requests": [f["id"] for f in refs]}
        if status == "displayed one-contract ask":
            f = (
                taker_fee(
                    feeinfo["values"], r["tail"]["markets"][t], q["received"], q["ask"]
                )
                if feeinfo and feeinfo["received"] < q["received"]
                else None
            )
            rec.update(
                fee_cents=f,
                cost_cents=round(q["ask"] + f, 6) if f is not None else None,
                fee_requests=feeinfo["refs"] if feeinfo else [],
            )
        a["arrival"] = rec
        st.put(r)


def settle(st, api, r, now):
    cutoff = st.get("cutoff")
    if not cutoff or now - cutoff["received"] > 3600:
        c, ref = api.get("settlement", "/historical/cutoff")
        cutoff = {"received": ref["received"], "value": c, "request": ref["id"]}
        st.set("cutoff", cutoff)
    boundary = ts(cutoff["value"]["market_settled_ts"])
    for key, a in r["result"]["arms"].items():
        if a["settlement"] is not None:
            continue
        t = a["selection"]["ticker"]
        obj, ref = api.get("settlement", "/markets/" + t)
        if (
            not obj
            or obj["market"].get("settlement_ts")
            and ts(obj["market"]["settlement_ts"]) < boundary
        ):
            obj, ref = api.get("settlement", "/historical/markets/" + t)
        if not obj:
            continue
        m = obj["market"]
        value = m.get("settlement_value_dollars")
        if m["ticker"] != t:
            raise ValueError("settlement identity mismatch")
        if value is None or not m.get("settlement_ts"):
            continue
        cents = Decimal(value) * 100
        if not 0 <= cents <= 100:
            raise ValueError("invalid settlement")
        a["settlement"] = {
            "payout_cents": float(cents),
            "settled": m["settlement_ts"],
            "received": ref["received"],
            "request": ref["id"],
            "cutoff_request": cutoff["request"],
        }
        st.put(r)
    r["settle_retry_after"] = now + 1800
    st.put(r)


def health_export(st, now):
    events = st.events()
    resolved = [r for r in events if r.get("result")]
    prices = [r for r in resolved if r["result"].get("priceable")]
    direct = [r for r in resolved if r["result"].get("direct_priceable")]
    checkpoint = st.get("checkpoint")
    dates = {r["date"] for r in prices}
    if not checkpoint and len(prices) >= GAMES and len(dates) >= DATES:
        boundary = max(r["decision"] for r in resolved)
        if not any(not r.get("result") and r["decision"] <= boundary for r in events):
            checkpoint = {
                "decision": boundary,
                "recorded": now,
                "games": len(prices),
                "dates": len(dates),
            }
            st.set("checkpoint", checkpoint)
    selected = [r for r in resolved if r["result"].get("arms")]
    arms = [a for r in selected for a in r["result"]["arms"].values()]
    pa = sum(a["arrival"] is None for a in arms)
    ps = sum(a["settlement"] is None for a in arms)
    candidates = [
        r
        for r in events
        if not r.get("result")
        and (not checkpoint or r["decision"] <= checkpoint["decision"])
    ]
    next_d = min((r["decision"] for r in candidates), default=None)
    reasons = Counter(r["result"]["reason"] for r in resolved)
    h = st.lastbeat(now)
    status = {
        "study": "NBA points ladder forward v1",
        "updated_utc": utc(now),
        "started_utc": utc(st.get("started")),
        "priceable_games": len(prices),
        "fixture_dates": len(dates),
        "priceable_fixture_dates": sorted(dates),
        "target_games": GAMES,
        "target_dates": DATES,
        "direct_book_priceable_games": len(direct),
        "checkpoint_reached": bool(checkpoint),
        "checkpoint_utc": utc(checkpoint["recorded"]) if checkpoint else None,
        "pending_arrivals": pa,
        "pending_settlements": ps,
        "collection_complete": bool(checkpoint and not pa and not ps),
        "decisions_observed": len(resolved),
        "selected_games": len(selected),
        "matched_control_games": sum(
            "control" in r["result"]["arms"] for r in selected
        ),
        "candidate_direct_ask_observations": sum(
            (r["result"]["arms"]["candidate"].get("arrival") or {}).get("status")
            == "displayed one-contract ask"
            for r in selected
        ),
        "reasons": dict(reasons),
        "scheduled_games": len(candidates),
        "next_decision_utc": utc(next_d),
        "next_decision_events": sorted(
            r["event"] for r in candidates if r["decision"] == next_d
        ),
        "last_heartbeat_utc": utc(h),
        "last_schedule_utc": utc(st.get("last_schedule")),
        "public_requests": st.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],
        "unscored_startup_probe": st.get("probe"),
        "recent_incidents": [
            {"utc": utc(t), "operation": o, "error": e}
            for t, o, e in st.db.execute(
                "SELECT time,operation,detail FROM incidents ORDER BY time DESC LIMIT 4"
            )
        ],
        "read_only": True,
    }
    fields = [
        "event",
        "fixture_date",
        "tip_utc",
        "decision_utc",
        "schedule_receipt_utc",
        "state",
        "priceable",
        "direct_book_priceable",
        "listed",
        "active_two_sided",
        "comparable_triples",
        "best_discount",
        "selection_time_utc",
    ]
    extra = [
        "ticker",
        "decision_ask",
        "estimated_probability_cents",
        "discount",
        "arrival_status",
        "arrival_request_utc",
        "arrival_receipt_utc",
        "arrival_ask",
        "displayed_size",
        "fee_cents",
        "cost_cents",
        "payout_cents",
        "net_cents",
    ]
    fields += [f"{kind}_{k}" for kind in ("candidate", "control") for k in extra]
    stream = io.StringIO()
    w = csv.DictWriter(stream, fieldnames=fields)
    w.writeheader()
    for r in sorted(events, key=lambda x: (x["decision"], x["event"])):
        s = r.get("result") or {}
        audit = s.get("audit", {})
        state = s.get(
            "reason",
            "outside checkpoint"
            if checkpoint and r["decision"] > checkpoint["decision"]
            else "scheduled",
        )
        row = dict(
            event=r["event"],
            fixture_date=r["date"],
            tip_utc=utc(r["tip"]),
            decision_utc=utc(r["decision"]),
            schedule_receipt_utc=utc(r["schedule_seen"]),
            state=state,
            priceable=s.get("priceable"),
            direct_book_priceable=s.get("direct_priceable"),
            listed=s.get("full_ladder_size"),
            active_two_sided=s.get("active_two_sided"),
            comparable_triples=audit.get("comparable_triples"),
            best_discount=audit.get("best_discount_cents"),
            selection_time_utc=utc(s.get("scored_at")),
        )
        for kind in ("candidate", "control"):
            if state == "no discount":
                for field in ("net_cents", "fee_cents", "cost_cents"):
                    row[kind + "_" + field] = 0
                row[kind + "_arrival_status"] = state
            if kind not in s.get("arms", {}):
                if state == "selected" and kind == "control":
                    row["control_arrival_status"] = "unmatched"
                continue
            a = s["arms"][kind]
            sel = a["selection"]
            arr = a.get("arrival") or {}
            q = arr.get("quote") or {}
            sett = a.get("settlement") or {}
            acct = arm_accounting(r, kind)
            pay = sett.get("payout_cents")
            values = [
                sel["ticker"],
                sel["ask"],
                sel["estimate"],
                sel["discount"],
                arr.get("status"),
                utc(q.get("sent")),
                utc(q.get("received")),
                q.get("ask"),
                0 if acct["state"] == "no displayed YES ask" else q.get("ask_size"),
                acct.get("fee"),
                acct.get("cost"),
                pay,
                round(acct["net"], 6) if acct["net"] is not None else None,
            ]
            row.update({kind + "_" + k: v for k, v in zip(extra, values, strict=True)})
        w.writerow(row)
    atomic(st.root / "event_ledger.csv", stream.getvalue().encode())
    if checkpoint:
        atomic(
            st.root / "checkpoint.json",
            (
                dump(
                    {
                        **checkpoint,
                        "cohort": sorted(r["event"] for r in resolved),
                        "priceable": sorted(r["event"] for r in prices),
                    }
                )
                + "\n"
            ).encode(),
        )
    if status["collection_complete"]:
        summary = write_review(st.root, resolved)
        for key in (
            "decision",
            "decision_reason",
            "execution_feasibility",
            "executable_candidate_games",
            "observed_unavailable_candidate_games",
            "unknown_candidate_arrival_games",
        ):
            status[key] = summary[key]
        status["review_path"] = str(st.root / "review.md")
    atomic(
        st.root / "status.json",
        (json.dumps(status, indent=2, sort_keys=True) + "\n").encode(),
    )
    return status


def run_probe(st, api, candidates):
    if not candidates:
        return
    upcoming = sorted(candidates, key=lambda r: (r["decision"], r["event"]))
    if upcoming[0]["decision"] - time.time() < 180:
        return
    first = upcoming[0]
    t = time.time()
    q = board(api, first["event"], "unscored-startup", t)
    sample = {
        "event": first["event"],
        "sample_utc": utc(q["received"]),
        "scheduled_decision_utc": utc(first["decision"]),
        "listed": len(q["markets"]),
        "received_books": len(q["books"]),
        "two_sided": sum(valid(x) for x in q["books"].values()),
        "one_lot_at_best": sum(
            valid(x) and x["ask_size"] >= 1 for x in q["books"].values()
        ),
        "complete": q["complete"],
        "requests": [x["id"] for x in q["listing_requests"] + q["book_requests"]],
        "counted": False,
    }
    st.set("probe", sample)
    atomic(
        st.root / "startup_probe.json.gz",
        __import__("gzip").compress(dump(q).encode(), mtime=0),
    )


def tick(st, api, now=None):
    now = time.time() if now is None else now
    st.beat(now, "collector")
    rows = st.events()
    cp = st.get("checkpoint")
    active = [
        r
        for r in rows
        if not r.get("result") and (not cp or r["decision"] <= cp["decision"])
    ]
    # First consume predecision evidence when D has passed, before any new schedule or fee GET.
    for r in sorted(active, key=lambda r: r["decision"]):
        if now >= r["decision"]:
            d = r["decision"]
            fees = st.get("fees")
            result = decide(r, fees, st.lastbeat(d), now)
            if now >= d + 60:
                result.update(
                    reason="decision processing missed before arrival",
                    priceable=False,
                    arms={},
                )
            r.update(result=result, fee_at_decision=fees)
            st.put(r)
    rows = st.events()
    due = {}
    for r in rows:
        if not r.get("result") or not any(
            a["arrival"] is None for a in r["result"]["arms"].values()
        ):
            continue
        if time.time() >= r["decision"] + 60:
            due.setdefault(r["decision"], []).append(r)
    for group in due.values():
        try:
            record_arrivals(st, api, group, time.time())
        except Exception as exc:
            st.incident("arrival", exc)
    active = sorted(
        [
            r
            for r in rows
            if not r.get("result") and (not cp or r["decision"] <= cp["decision"])
        ],
        key=lambda r: (r["decision"], r["event"]),
    )
    for label, opening, ending in (("head", 55, 28), ("tail", 14, 0)):
        for r in active:
            d = r["decision"]
            t = time.time()
            if (r.get(label) or {}).get(
                "complete"
            ) or not d - opening <= t < d - ending:
                continue
            if t - r.get(label + "_attempt", 0) < 2:
                continue
            r[label + "_attempt"] = t
            st.put(r)
            try:
                r[label] = board(
                    api, r["event"], r["event"] + "-" + label, d, d - ending
                )
                st.put(r)
            except Exception as exc:
                st.incident(r["event"] + "-" + label, exc)
    current = time.time()
    near = any(-1 <= r["decision"] - current <= 180 for r in active)
    busy = any(
        -1 <= r["decision"] - current <= 16 or 28 <= r["decision"] - current <= 55
        for r in active
    )
    arrival_near = any(
        0 <= r["decision"] + 60 - current <= 15
        for r in rows
        if r.get("result")
        and any(a["arrival"] is None for a in r["result"]["arms"].values())
    )
    if (
        not cp
        and not busy
        and not arrival_near
        and current - st.get("last_schedule", 0) >= (24 if near else 300)
        and current - st.get("schedule_attempt", 0) > 10
    ):
        st.set("schedule_attempt", current)
        try:
            schedule(st, api)
        except Exception as exc:
            st.incident("schedule", exc)
    if not busy and not arrival_near:
        if (
            not cp
            and current - (st.get("fees") or {}).get("received", 0) > 21600
            and current - st.get("fee_attempt", 0) > 60
        ):
            st.set("fee_attempt", current)
            try:
                fee_state(st, api)
            except Exception as exc:
                st.incident("fees", exc)
        for r in rows:
            if (
                not r.get("result")
                or not r["result"]["arms"]
                or current < max(r["tip"] + 7200, r.get("settle_retry_after", 0))
            ):
                continue
            if not any(a["settlement"] is None for a in r["result"]["arms"].values()):
                continue
            try:
                settle(st, api, r, current)
            except Exception as exc:
                st.incident("settlement", exc)
                r["settle_retry_after"] = current + 120
                st.put(r)
        if not st.get("probe") and current - st.get("probe_attempt", 0) > 300:
            st.set("probe_attempt", current)
            try:
                run_probe(st, api, [r for r in st.events() if not r.get("result")])
            except Exception as exc:
                st.incident("unscored startup", exc)
    return health_export(st, time.time())


def register(st, now):
    registered = hashlib.sha256(
        PROTOCOL.read_bytes() + Path(__file__).with_name("nba_rules.py").read_bytes()
    ).hexdigest()
    previous = st.get("registration")
    if previous is None and st.get("started") is None:
        with st.db:
            st.db.executemany(
                "INSERT INTO meta VALUES(?,?)",
                [("started", dump(now)), ("registration", dump(registered))],
            )
        return
    if previous == registered:
        return
    # Only this documented stopping-rule clarification can be applied to the original
    # live cohort, strictly before any possible signal-minute observation.
    permitted = (
        "7f1c2838b070774b2e76b1c3b2d34de8241334eafab792bc872f6a94b3f762eb",
        "c88f6c492b7a9ea018415cecd372c2b6af5541758393d5eb27cfa16ed83efc49",
    )
    rows = st.events()
    if (
        (previous, registered) != permitted
        or not rows
        or st.get("checkpoint")
        or any(
            r.get("result")
            or r.get("head")
            or r.get("tail")
            or now >= r["decision"] - 60
            for r in rows
        )
    ):
        raise RuntimeError("frozen registration differs from stored cohort")
    entry = {
        "previous": previous,
        "current": registered,
        "recorded_utc": utc(now),
        "reason": "Clarified retirement at zero executable candidate asks, preserving unobserved arrivals.",
        "scheduled_games": len(rows),
        "cohort_start": st.get("started"),
    }
    with st.db:
        st.db.execute(
            "INSERT INTO meta VALUES(?,?)", ("retirement_clarification", dump(entry))
        )
        st.db.execute(
            "UPDATE meta SET data=? WHERE key='registration'", (dump(registered),)
        )


def loop(root, once=False):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with (root / "collector.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("NBA forward collector already running")
        st = Store(root)
        api = API(st)
        register(st, time.time())
        while True:
            try:
                status = tick(st, api)
            except Exception as exc:
                st.incident("collector", exc)
                health_export(st, time.time())
                if once:
                    raise
                time.sleep(2)
                continue
            if status["collection_complete"] or once:
                return
            now = time.time()
            rows = st.events()
            clocks = [r["decision"] for r in rows if not r.get("result")]
            clocks += [
                r["decision"] + 60
                for r in rows
                if r.get("result")
                and any(a["arrival"] is None for a in r["result"]["arms"].values())
            ]
            wait = min(
                [15]
                + [
                    0.4 if now >= t - 61 else max(0.4, t - 61 - now)
                    for t in clocks
                    if t >= now - 15
                ]
            )
            time.sleep(wait)


def main():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("command", choices=["run", "once", "status", "verify"])
    p.add_argument("--data-dir", type=Path, default=DEFAULT)
    args = p.parse_args()
    if args.command in ("run", "once"):
        loop(args.data_dir, args.command == "once")
        return
    if args.command == "status":
        q = json.loads((args.data_dir / "status.json").read_text())
        q["current_heartbeat_age_seconds"] = round(
            time.time() - ts(q["last_heartbeat_utc"]), 1
        )
        print(json.dumps(q, indent=2, sort_keys=True))
        return
    verify(args.data_dir)


def verify(root):
    import gzip, sqlite3
    from functools import lru_cache

    con = sqlite3.connect(
        f"file:{(root / 'observations.sqlite').resolve()}?mode=ro", uri=True
    )
    # Take one coherent SQLite snapshot even while the daemon is committing new requests.
    con.execute("BEGIN")

    def raw(k):
        b = gzip.decompress(
            (root / "responses" / k[:2] / (k + ".json.gz")).read_bytes()
        )
        if hashlib.sha256(b).hexdigest() != k:
            raise ValueError("bad archived response")
        return b

    @lru_cache(maxsize=128)
    def receipt(idx):
        r = con.execute(
            "SELECT sent,received,path,params,status,body_hash FROM requests WHERE id=?",
            (idx,),
        ).fetchone()
        if not r or r[4] != 200:
            raise ValueError(f"no successful public receipt for {idx}")
        return (
            json.loads(raw(r[5])),
            {
                "id": idx,
                "sent": r[0],
                "received": r[1],
                "status": r[4],
                "body_hash": r[5],
            },
            r[2],
            json.loads(r[3]),
        )

    class BoardReplay:
        pages = API.pages

        def __init__(self, q):
            self.ids = iter(
                [v["id"] for v in q["listing_requests"] + q["book_requests"]]
            )

        def get(self, stage, path, params, deadline=None):
            data, ref, op, origin = receipt(next(self.ids))
            q = list(params.items()) if isinstance(params, dict) else params
            if path != op or [[str(k), str(v)] for k, v in q] != [
                [str(k), str(v)] for k, v in origin
            ]:
                raise ValueError("offline public request key differs")
            return data, ref

    hashes = {r[0] for r in con.execute("SELECT DISTINCT body_hash FROM requests")}
    for k in hashes:
        raw(k)
    raw_boards = raw_arrivals = raw_payouts = 0

    def check_board(q, at):
        replay = BoardReplay(q)
        sample = board(replay, q["event"], "offline", at)
        if sample != q or next(replay.ids, None) is not None:
            raise ValueError("offline full book disagrees")

    probe = root / "startup_probe.json.gz"
    if probe.exists():
        sample = json.loads(gzip.decompress(probe.read_bytes()))
        check_board(sample, sample["sent"])
        raw_boards += 1
    rows = [json.loads(q[0]) for q in con.execute("SELECT data FROM events")]
    checked_fees = set()

    def verify_fees(info):
        if not info or tuple(info["refs"]) in checked_fees:
            return
        series, fee_changes, *override_pages = [receipt(k)[0] for k in info["refs"]]
        v = {
            SERIES: {
                **{k: series["series"][k] for k in ("fee_type", "fee_multiplier")},
                "changes": fee_changes["series_fee_change_arr"],
            },
            "overrides": [
                q
                for page in override_pages
                for q in page["event_fee_changes"]
                if q["event_ticker"].startswith(SERIES + "-")
            ],
        }
        if v != info["values"]:
            raise ValueError("dated fee schedule does not match public receipts")
        checked_fees.add(tuple(info["refs"]))

    checked = 0
    for r in rows:
        verify_fees(r.get("fee_at_decision"))
        for stage in ("head", "tail"):
            if r.get(stage):
                check_board(r[stage], r["decision"])
                raw_boards += 1
        for arm in (r.get("result") or {}).get("arms", {}).values():
            ticker = arm["selection"]["ticker"]
            arr = arm.get("arrival") or {}
            q = arr.get("quote")
            if q:
                data, ref, op, _ = receipt(q["request"])
                if op != "/markets/orderbooks":
                    raise ValueError("invalid arrival receipt type")
                books = [x for x in data["orderbooks"] if x["ticker"] == ticker]
                if (
                    len(books) != 1
                    or {
                        **levels(books[0]),
                        "sent": ref["sent"],
                        "received": ref["received"],
                        "request": ref["id"],
                    }
                    != q
                ):
                    raise ValueError("offline arrival differs")
                if arr["status"] != arrival_disposition(
                    q, r["decision"] + 60, r["decision"] + 75
                ):
                    raise ValueError(
                        "arrival executability differs from direct evidence"
                    )
                if arr.get("cost_cents") is not None:
                    allfees = [receipt(k)[0] for k in arr["fee_requests"]]
                    serie = allfees[0]["series"]
                    market = r["tail"]["markets"][ticker]
                    actual = {
                        SERIES: {
                            "fee_type": serie["fee_type"],
                            "fee_multiplier": serie["fee_multiplier"],
                            "changes": allfees[1]["series_fee_change_arr"],
                        },
                        "overrides": [
                            v
                            for page in allfees[2:]
                            for v in page["event_fee_changes"]
                            if v["event_ticker"] == r["event"]
                        ],
                    }
                    f = taker_fee(actual, market, q["received"], q["ask"])
                    if (
                        f != arr["fee_cents"]
                        or round(q["ask"] + f, 6) != arr["cost_cents"]
                    ):
                        raise ValueError("arrival fee or cost differs")
                raw_arrivals += 1
            settlement = arm.get("settlement")
            if settlement:
                data, _, _, _ = receipt(settlement["request"])
                m = data["market"]
                if (
                    m["ticker"] != ticker
                    or m["settlement_ts"] != settlement["settled"]
                    or float(Decimal(m["settlement_value_dollars"]) * 100)
                    != settlement["payout_cents"]
                ):
                    raise ValueError("offline settlement differs")
                raw_payouts += 1
        if (
            not r.get("result")
            or r["result"]["reason"] == "decision processing missed before arrival"
        ):
            continue
        s = r["result"]
        redo = decide(r, r.get("fee_at_decision"), s["last_heartbeat"], s["scored_at"])
        if (
            redo["reason"] != s["reason"]
            or redo["priceable"] != s["priceable"]
            or {n: a["selection"] for n, a in redo["arms"].items()}
            != {n: a["selection"] for n, a in s["arms"].items()}
        ):
            raise ValueError("offline decision disagrees")
        checked += 1
    print(
        json.dumps(
            {
                "raw_hashes_verified": len(hashes),
                "event_rows": len(rows),
                "decisions_reproduced": checked,
                "boards_rebuilt_from_raw": raw_boards,
                "decision_fee_versions_checked": len(checked_fees),
                "arrival_books_rebuilt_from_raw": raw_arrivals,
                "payouts_checked_against_raw": raw_payouts,
                "sqlite_integrity": con.execute("PRAGMA quick_check").fetchone()[0],
            }
        )
    )


if __name__ == "__main__":
    main()
