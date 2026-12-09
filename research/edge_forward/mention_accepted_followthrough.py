"""Bounded, public-read-only follow-through of 22 pre-registered mention tickers."""

import argparse
import csv
import fcntl
import gzip
import hashlib
import io
import json
import math
import os
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path

from research.edge_forward.mention_accepted_pair_terminal import canonical, scan
from research.edge_forward.mention_accepted_pair import dec, ts, utc

REGISTRATION = "8892cc15a658de4a7ef04b4917588e998a5330e7485e98bdf517c88edc219288"
ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path("research/results/edge-forward/mention-accepted-followthrough")
RAW = Path("data/raw/edge-forward-mention-accepted-followthrough")
PROBE_FROM = "2026-12-10T00:00:00+00:00"
TERMINAL = {
    "executed",
    "filled",
    "canceled",
    "cancelled",
    "expired",
    "rejected",
    "voided",
}
MAX_GETS = 22
ZERO = D(0)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (
        data.encode()
        if isinstance(data, str)
        else (json.dumps(data, sort_keys=True, indent=2, default=str) + "\n").encode()
    )
    if path.suffix == ".gz":
        raw = gzip.compress(raw, mtime=0)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_bytes(raw)
    tmp.replace(path)


def read(path, default=None):
    if not path.exists():
        return default
    b = path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix == ".gz" else b)


def csv_save(path, rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    save(path, out.getvalue())


class Public:
    """Only explicitly registered market, public tape, cutoff and fee paths are allowed."""

    def __init__(self, raw, reg, clock, *, clock_limit):
        self.raw = raw
        self.tickers = {r["ticker"] for r in reg}
        self.events = {r["event"] for r in reg}
        self.series = {e.split("-")[0] for e in self.events}
        self.hour = clock.strftime("%Y%m%dT%H")
        self.count = 0
        self.stop = clock_limit
        self.last = 0.0

    def get(self, route, *, immutable=False, **params):
        import httpx

        if route in {"/historical/trades", "/markets/trades"}:
            allowed = params.get("ticker") in self.tickers
        elif route in {"/series/fee_changes", "/events/fee_changes"}:
            allowed = (
                params.get("series_ticker") in self.series
                if route.startswith("/series")
                else params.get("event_ticker") in self.events
            )
        elif route.startswith(("/markets/", "/historical/markets/")):
            allowed = route.rsplit("/", 1)[-1] in self.tickers
        elif route.startswith("/series/"):
            allowed = route.split("/")[-1] in self.series
        else:
            allowed = route == "/historical/cutoff" and not params
        if not allowed:
            raise ValueError("Request outside registered cohort")
        key = digest(
            json.dumps(
                [route, params, None if immutable else self.hour], sort_keys=True
            ).encode()
        )
        f = self.raw / "requests" / (key + ".json.gz")
        if f.exists():
            return read(f)
        if self.count >= MAX_GETS or time.monotonic() + 7 > self.stop:
            raise TimeoutError("bounded public request budget reached")
        time.sleep(max(0, self.last + 0.85 - time.monotonic()))
        shared = self.raw.parent / "edge-search-120-global-read-clock"
        with shared.open("a+") as clk:
            fcntl.flock(clk, fcntl.LOCK_EX)
            clk.seek(0)
            last = float(clk.read() or 0)
            time.sleep(max(0, min(0.70, last + 0.70 - time.monotonic())))
            clk.seek(0)
            clk.truncate()
            clk.write(str(time.monotonic()))
            clk.flush()
        self.last = time.monotonic()
        self.count += 1
        url = "https://external-api.kalshi.com/trade-api/v2" + route
        start = datetime.now(timezone.utc).isoformat()
        resp = httpx.get(url, params=params, timeout=5, follow_redirects=False)
        resp.raise_for_status()
        rec = dict(
            route=route,
            params=params,
            started=start,
            received=datetime.now(timezone.utc).isoformat(),
            status=resp.status_code,
            http_date=resp.headers.get("date"),
            body=resp.json(),
        )
        save(f, rec)
        return rec

    def pages(self, route, field, *, immutable=False, **params):
        out = []
        pages = []
        cursors = set()
        while True:
            rec = self.get(route, immutable=immutable, **params)
            pages.append(rec)
            out.extend(rec["body"][field])
            cur = rec["body"].get("cursor")
            if not cur:
                return out, pages
            if cur in cursors:
                raise ValueError("repeated public cursor")
            cursors.add(cur)
            params["cursor"] = cur


def freeze_account(statefile, reg, now):
    with statefile.open("rb") as fh:
        raw = fh.read()
        mtime = os.fstat(fh.fileno()).st_mtime
    ids = {r["ticker"]: r for r in reg}
    result = defaultdict(dict)
    for o in json.loads(raw)["orders"]:
        ticker = o.get("ticker")
        if ticker not in ids or o.get("rule") not in ("mention_no", "mention_mirror"):
            continue
        row = ids[ticker]
        s = "no" if o["rule"] == "mention_no" else "yes"
        if o.get("id") != row[s + "_id"]:
            continue
        if s in result[ticker]:
            raise ValueError("duplicated original order ID")
        if (o.get("event"), o.get("side"), o.get("price"), o.get("placed")) != (
            row["event"],
            s,
            row[s + "_bid"],
            row[s + "_placed"],
        ):
            raise ValueError("original order identity, time or bid changed")
        lv = o.get("live") or {}
        result[ticker][s] = dict(
            payout=o.get("payout"),
            status=o.get("status"),
            checked=o.get("checked"),
            ack=bool(lv.get("order_id")),
            order_hash=digest(lv["order_id"].encode()) if lv.get("order_id") else None,
            live={
                k: lv.get(k)
                for k in ("count", "filled", "cost", "fees", "pnl", "exchange_status")
            },
            account_error=bool(lv.get("error")),
        )
    return dict(
        observed=utc(now),
        mtime=utc(mtime),
        source_sha256=digest(raw),
        pairs=dict(result),
    )


def get_public(pub, row, local, fetch_until):
    cut = pub.get("/historical/cutoff")
    cutoff = cut["body"]
    # All registered orders began Dec 6/8. A future historical tier may contain ones graded after placement.
    end_seen = (local or {}).get("no", {}).get("checked")
    prior_grade = bool((local or {}).get("no", {}).get("payout") is not None)
    tiers = ["/markets/"]
    if row["no_placed"] < ts(cutoff["market_settled_ts"]):
        tiers = (
            ["/historical/markets/", "/markets/"]
            if prior_grade and end_seen and end_seen < ts(cutoff["market_settled_ts"])
            else ["/markets/", "/historical/markets/"]
        )
    for i, path in enumerate(tiers):
        try:
            receipt = pub.get(path + row["ticker"])
        except Exception as exc:
            if getattr(
                getattr(exc, "response", None), "status_code", None
            ) == 404 and i + 1 < len(tiers):
                continue
            raise
        m = receipt["body"]["market"]
        assert m["ticker"] == row["ticker"] and m["event_ticker"] == row["event"]
        if m.get("status") not in ("finalized", "settled") or not m.get(
            "settlement_ts"
        ):
            return None, dict(
                code="public_unsettled",
                observed=receipt["received"],
                public_status=m.get("status"),
            )
        valid = ts(m["settlement_ts"]) < ts(cutoff["market_settled_ts"])
        if valid == (path == "/historical/markets/"):
            break
    else:
        raise ValueError("settlement tier mismatch")
    if ts(m["settlement_ts"]) > fetch_until:
        return None, dict(code="after_deadline", observed=receipt["received"])
    start = min(row["no_placed"], row["yes_placed"]) - 3600
    close = ts(m["close_time"])
    trcut = ts(cutoff["trades_created_ts"])
    trade_pages = []
    for route, lo, hi in (
        ("/historical/trades", start, min(close, trcut)),
        ("/markets/trades", max(start, trcut), close),
    ):
        if lo < hi:
            _, part = pub.pages(
                route,
                "trades",
                immutable=True,
                ticker=row["ticker"],
                min_ts=math.floor(lo) - 1,
                max_ts=math.ceil(hi) + 1,
                limit=1000,
            )
            trade_pages.extend(part)
    series = row["event"].split("-")[0]
    ser = pub.get("/series/" + series)
    _, history = pub.pages(
        "/series/fee_changes",
        "series_fee_change_arr",
        series_ticker=series,
        show_historical="true",
    )
    _, over = pub.pages(
        "/events/fee_changes",
        "event_fee_changes",
        event_ticker=row["event"],
        limit=1000,
    )
    pack = dict(
        cutoff=cut,
        market=receipt,
        trades=trade_pages,
        series=ser,
        changes=history,
        overrides=over,
    )
    if any(
        ts(rr["received"]) < ts(m["settlement_ts"]) for rr in [ser, *history, *over]
    ):
        raise ValueError(
            "cached fees predate settlement; requires a later hourly fee receipt"
        )
    return pack, dict(code="public_finalized", observed=receipt["received"])


def terminal_grade(row, account, pack, previous_tape):
    a = account.get("no", {})
    mirror = account.get("yes", {})
    lv = a.get("live") or {}
    if not a.get("ack") or mirror.get("ack") or "yes" not in account:
        raise ValueError("account identity or unsubmitted YES receipt missing")
    status = (lv.get("exchange_status") or "").lower()
    if status not in TERMINAL:
        raise ValueError("no terminal authenticated account quantity")
    if any(lv.get(k) is None for k in ("count", "filled", "cost", "fees")):
        raise ValueError("missing terminal quantity or cash")
    q, cost, fee = dec(lv["filled"]), 100 * dec(lv["cost"]), 100 * dec(lv["fees"])
    if not (
        lv["count"] == 1
        and ZERO <= q <= 1
        and ZERO <= cost <= q * dec(row["no_bid"])
        and fee >= 0
    ):
        raise ValueError("invalid terminal account cash or quantity")
    if q < dec(row.get("original_quantity", 0)):
        raise ValueError(
            "terminal quantity predates or conflicts with original authenticated fill"
        )
    if status == "rejected" and (q or cost or fee):
        raise ValueError("rejected order contains nonzero cash")
    m = pack["market"]["body"]["market"]
    assert (
        m["ticker"] == row["ticker"]
        and m["event_ticker"] == row["event"]
        and m["market_type"] == "binary"
    )
    close, settle = ts(m["close_time"]), ts(m["settlement_ts"])
    assert close <= settle and m["status"] in ("finalized", "settled")
    ypay = 100 * dec(m["settlement_value_dollars"])
    assert ZERO <= ypay <= 100
    for s, pay in (("yes", ypay), ("no", 100 - ypay)):
        if account[s]["payout"] is not None:
            assert 100 * dec(account[s]["payout"]) == pay
    no_net = q * (100 - ypay) - cost - fee
    if lv["pnl"] is not None:
        assert abs(100 * dec(lv["pnl"]) - no_net) < D(".000001")
    unique = {}
    if not pack["trades"]:
        raise ValueError("missing public trade pages")
    previous_route = None
    cursor = ""
    for rec in pack["trades"]:
        if rec["route"] != previous_route:
            assert not cursor
            previous_route = rec["route"]
        assert rec["params"].get("cursor", "") == cursor
        cursor = rec["body"].get("cursor") or ""
        assert rec["params"]["ticker"] == row["ticker"]
        for x in rec["body"]["trades"]:
            tr = canonical(x, row["ticker"])
            if tr["id"] in unique:
                assert tr == unique[tr["id"]]
            unique[tr["id"]] = tr
    assert not cursor
    b = previous_tape
    expected = {
        p["id"]: {**p, "yes": dec(p["yes"]), "no": dec(p["no"]), "size": dec(p["size"])}
        for p in b["trades"]
    }
    assert {
        k: p for k, p in unique.items() if b["start"] <= p["ts"] <= b["end"]
    } == expected
    tape = sorted(unique.values(), key=lambda p: (p["ts"], p["id"]))
    sides = {}
    for s in ("yes", "no"):
        lot, pr, proof = scan(tape, s, dec(row[s + "_bid"]), row[s + "_placed"], close)
        sides[s] = (lot, pr, proof)
    assert set(sides["no"][2]).isdisjoint(sides["yes"][2])
    changes = [
        x for part in pack["changes"] for x in part["body"]["series_fee_change_arr"]
    ]
    overrides = [
        x
        for part in pack["overrides"]
        for x in part["body"]["event_fee_changes"]
        if x["event_ticker"] == row["event"]
    ]
    default = pack["series"]["body"]["series"]
    assert default["ticker"] == row["event"].split("-")[0]

    def maker(at, bid):
        past = [r for r in changes if ts(r["scheduled_ts"]) <= at]
        if changes and not past:
            raise ValueError("unverified historical fee")
        r = max(past, key=lambda u: ts(u["scheduled_ts"])) if past else default
        kind, mult = r["fee_type"], dec(r["fee_multiplier"])
        dated = [r for r in overrides if ts(r["scheduled_ts"]) <= at]
        if dated:
            rr = max(dated, key=lambda x: ts(x["scheduled_ts"]))
            kind = rr.get("fee_type_override") or kind
            if rr.get("fee_multiplier_override") is not None:
                mult = dec(rr["fee_multiplier_override"])
        if kind == "quadratic":
            return ZERO
        if kind != "quadratic_with_maker_fees":
            raise ValueError("unsupported dated maker schedule")
        p = dec(bid) / 100
        return (
            (p + D(".0175") * mult * p * (1 - p)).quantize(
                D(".0001"), rounding=ROUND_CEILING
            )
            - p
        ) * 100

    yespr = sides["yes"][1]
    fill = int(bool(yespr))
    yfee = maker(yespr["ts"], row["yes_bid"]) if yespr else ZERO
    ycost = fill * dec(row["yes_bid"])
    ynet = fill * ypay - ycost - yfee
    ch = [ts(r["scheduled_ts"]) for r in changes + overrides]
    times = [row["yes_placed"] + 2, math.nextafter(close, -math.inf)] + [
        t for t in ch if row["yes_placed"] + 2 < t < close
    ]
    free = all(maker(t, row["yes_bid"]) == 0 for t in times)
    return dict(
        ticker=row["ticker"],
        event=row["event"],
        rank=row["rank"],
        crosses=row["crosses"],
        no_bid=row["no_bid"],
        yes_bid=row["yes_bid"],
        account_status=status,
        no_qty=q,
        no_cost_cents=cost,
        no_fee_cents=fee,
        no_net_cents=no_net,
        exchange_yes_payout_cents=ypay,
        exchange_close=m["close_time"],
        exchange_settle=m["settlement_ts"],
        public_no_qty=sides["no"][0],
        public_no_fill=int(bool(sides["no"][1])),
        mirror_qty=sides["yes"][0],
        mirror_fill=fill,
        mirror_fee_cents=yfee,
        mirror_cost_cents=ycost,
        mirror_net_cents=ynet,
        mirror_proof_ids=sides["yes"][2],
        pair_net_cents=no_net + ynet,
        original_prefix_ids=len(expected),
        distinct_trades=len(unique),
        true_conditional_low_cents=no_net + min(ZERO, ypay - row["yes_bid"])
        if free
        else None,
        true_conditional_high_cents=no_net + max(ZERO, ypay - row["yes_bid"])
        if free
        else None,
        local_account_grade_matched=lv.get("pnl") is not None,
    )


def refresh(main):
    out = main / OUTPUT
    raw = main / RAW
    reg = read(out / "registered.json")
    assert digest((out / "registered.json").read_bytes()) == REGISTRATION
    roster = reg["rows"]
    final = out / "terminal.json"
    deadline = ts(reg["deadline_utc"])
    raw.mkdir(parents=True, exist_ok=True)
    with (raw / "sample.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "another bounded sample is running"
        if final.exists():
            return read(final)["state"]
        now = datetime.now(timezone.utc)
        state = read(raw / "observations.json", {})
        pub = Public(
            raw,
            roster,
            now,
            clock_limit=time.monotonic() + min(90, max(0, deadline - now.timestamp())),
        )
        old = main / "research/results/edge-forward/mention-accepted-pair"
        assert (
            digest((old / "followthrough.json.gz").read_bytes())
            == reg["previous_C_sha256"]
        )
        old_inputs = read(old / "inputs.json.gz")["records"]
        if now.timestamp() < deadline:
            source = main / "data/paper/mentions.json"
            identities = read(raw / "account-identities.json", {})
            try:
                account = freeze_account(source, roster, now.timestamp())
                for t, legs in account["pairs"].items():
                    no = legs.get("no")
                    if not no:
                        continue
                    observed = no.get("order_hash")
                    if t in identities and observed != identities[t]:
                        no["ack"] = False
                        no["identity_error"] = True
                    elif observed and t not in identities:
                        identities[t] = observed
                save(raw / "account-identities.json", identities)
                save(raw / "account-snapshot.json", account)
                state["account_read_error"] = None
            except (OSError, ValueError, KeyError) as exc:
                account = {}
                state["account_read_error"] = str(exc)[:200]
            probes = 0
            cursor = state.get("cursor", 0)
            seq = roster[cursor:] + roster[:cursor]
            for row in seq:
                t = row["ticker"]
                item = state.setdefault("terms", {}).setdefault(t, {})
                if (raw / "closures" / (t + ".json.gz")).exists():
                    continue
                local = account.get("pairs", {}).get(t, {})
                lv = local.get("no", {}).get("live") or {}
                item["account_status"] = lv.get("exchange_status")
                item["account_qty"] = lv.get("filled")
                item["account_error"] = bool(local.get("no", {}).get("account_error"))
                item["error"] = None
                item["local_seen_utc"] = account.get("observed")
                public_path = raw / "final-public" / (t + ".json.gz")
                pack = read(public_path)
                if not pack:
                    graded = local.get("no", {}).get("payout") is not None
                    overdue = now.timestamp() >= ts(PROBE_FROM)
                    if not graded and (
                        not overdue
                        or probes >= 2
                        or item.get("probe_date") == now.date().isoformat()
                    ):
                        item["state"] = (
                            "pending_local_or_public_grade"
                            if local
                            else "missing_local_order"
                        )
                        continue
                    if not graded:
                        probes += 1
                        item["probe_date"] = now.date().isoformat()
                    try:
                        pack, msg = get_public(pub, row, local, deadline)
                        item["last_public"] = msg
                        if not pack:
                            item["state"] = msg["code"]
                            continue
                        if time.time() >= deadline:
                            break
                        save(public_path, pack)
                    except Exception as exc:
                        item["state"] = "public_evidence_incomplete"
                        item["error"] = f"{type(exc).__name__}: {exc}"[:220]
                        if isinstance(exc, TimeoutError):
                            break
                        continue
                try:
                    result = terminal_grade(row, local, pack, old_inputs[t]["b_tape"])
                    if time.time() >= deadline:
                        break
                    save(
                        raw / "closures" / (t + ".json.gz"),
                        dict(
                            graded_at=utc(time.time()),
                            result=result,
                            account=local,
                            account_source_sha256=account["source_sha256"],
                            account_received_utc=account["observed"],
                            public_sha256=digest(public_path.read_bytes()),
                        ),
                    )
                    item["state"] = "complete"
                except (
                    ValueError,
                    AssertionError,
                    KeyError,
                    TypeError,
                    ArithmeticError,
                ) as exc:
                    item["state"] = "terminal_evidence_incomplete"
                    item["error"] = f"{type(exc).__name__}: {exc}"[:220]
            state["cursor"] = (cursor + 3) % len(roster)
        state["last_public_gets"] = pub.count
        state["cumulative_public_gets"] = (
            state.get("cumulative_public_gets", 0) + pub.count
        )
        save(raw / "observations.json", state)
        return publish(main, state, datetime.now(timezone.utc), freeze_terminal=True)[
            "state"
        ]


def publish(main, state, now, *, freeze_terminal):
    out = main / OUTPUT
    raw = main / RAW
    reg = read(out / "registered.json")
    assert digest((out / "registered.json").read_bytes()) == REGISTRATION
    old = main / "research/results/edge-forward/mention-accepted-pair"
    orig = read(old / "inputs.json.gz")["records"]
    rows = []
    closed = []
    events = defaultdict(list)
    for r in reg["rows"]:
        t = r["ticker"]
        saved = read(raw / "closures" / (t + ".json.gz"))
        info = state.get("terms", {}).get(t, {})
        verify = None
        if saved:
            p = raw / "final-public" / (t + ".json.gz")
            assert digest(p.read_bytes()) == saved["public_sha256"]
            verify = terminal_grade(r, saved["account"], read(p), orig[t]["b_tape"])
            assert json.dumps(verify, sort_keys=True, default=str) == json.dumps(
                saved["result"], sort_keys=True
            )
            assert ts(saved["graded_at"]) < ts(reg["deadline_utc"])
            closed.append(verify)
        missing = not bool(verify)
        detail = info.get("state", "awaiting_sample") if missing else "complete"
        stop_reason = (
            detail if missing and now.timestamp() >= ts(reg["deadline_utc"]) else None
        )
        row = dict(
            stop_reason=stop_reason,
            event=r["event"],
            rank=r["rank"],
            ticker=t,
            no_bid=r["no_bid"],
            yes_bid=r["yes_bid"],
            crosses=r["crosses"],
            state=detail,
            account_status=info.get("account_status"),
            observed_actual_qty=info.get("account_qty"),
            account_error=info.get("account_error"),
            error=info.get("error"),
            public_received=(info.get("last_public") or {}).get("observed"),
            no_qty=verify["no_qty"] if verify else None,
            no_cost_cents=verify["no_cost_cents"] if verify else None,
            no_fee_cents=verify["no_fee_cents"] if verify else None,
            no_net_cents=verify["no_net_cents"] if verify else None,
            yes_fill=verify["mirror_fill"] if verify else None,
            yes_fee_cents=verify["mirror_fee_cents"] if verify else None,
            yes_net_cents=verify["mirror_net_cents"] if verify else None,
            pair_net_cents=verify["pair_net_cents"] if verify else None,
            terminal_utc=verify["exchange_settle"] if verify else None,
            yes_proof_ids=" ".join(verify["mirror_proof_ids"]) if verify else None,
            true_conditional_low=verify["true_conditional_low_cents"]
            if verify
            else None,
            true_conditional_high=verify["true_conditional_high_cents"]
            if verify
            else None,
        )
        rows.append(row)
        events[r["event"]].append(row)

    def sum_scored(rows, key):
        vals = [dec(r[key]) for r in rows if r[key] is not None]
        return sum(vals, ZERO) if vals else None

    e_rows = []
    for key, group in sorted(events.items()):
        finished = [r for r in group if r["state"] == "complete"]
        safe = [r for r in finished if not r["crosses"]]
        e_rows.append(
            dict(
                event=key,
                registered=len(group),
                complete_terms=len(finished),
                complete=len(group) == len(finished),
                crossing_terms=sum(r["crosses"] for r in group),
                scored_postable_terms=len(safe),
                graded_pair_net_cents=sum_scored(finished, "pair_net_cents"),
                whole_event_pair_net_cents=sum_scored(finished, "pair_net_cents")
                if len(finished) == len(group)
                else None,
                postable_pair_net_cents=sum_scored(safe, "pair_net_cents"),
            )
        )
    completed = [r for r in e_rows if r["complete"]]
    complete = len(closed) == len(rows)
    expired = now.timestamp() >= ts(reg["deadline_utc"])
    stopped = complete or expired
    missing_states = {
        "public_evidence_incomplete",
        "terminal_evidence_incomplete",
        "missing_local_order",
    }
    postable = [r for r in closed if not r["crosses"]]
    nmiss = (
        len(rows) - len(closed)
        if stopped
        else sum(x["state"] in missing_states for x in rows)
    )
    final_state = (
        "complete" if complete else "deadline_missing" if expired else "collecting"
    )
    result = dict(
        as_of=now.isoformat(),
        state=final_state,
        target_terms=len(rows),
        completed_terms=len(closed),
        target_events=len(events),
        completed_events=len(completed),
        working_terms=len(rows) - len(closed) - nmiss,
        missing_terms=nmiss,
        ungraded_terms=len(rows) - len(closed),
        crossing_terms=sum(r["crosses"] for r in rows),
        postable_target_terms=sum(not r["crosses"] for r in rows),
        completed_postable_terms=len(postable),
        deadline_utc=reg["deadline_utc"],
        pair_net_cents=sum_scored(closed, "pair_net_cents"),
        physically_postable_pair_net_cents=sum_scored(postable, "pair_net_cents"),
        net_cents_per_complete_event=sum(
            (r["whole_event_pair_net_cents"] for r in completed), ZERO
        )
        / len(completed)
        if completed
        else None,
        real_NO_quantity_observed=sum_scored(rows, "observed_actual_qty"),
        account_states=dict(Counter(str(r["account_status"]) for r in rows)),
        open_partials=sum(
            r["observed_actual_qty"] is not None
            and 0 < dec(r["observed_actual_qty"]) < 1
            and r["account_status"] not in TERMINAL
            for r in rows
        ),
        rejected_or_cancelled=sum(
            r["account_status"]
            in {"rejected", "canceled", "cancelled", "expired", "voided"}
            for r in rows
        ),
        terminal_marker="terminal.json" if stopped else None,
        terminal_report="report.md" if stopped else None,
        report_path=str(out / "report.md"),
        registered_sha256=REGISTRATION,
        source_read_error=state.get("account_read_error"),
        last_public_gets=state.get("last_public_gets", 0),
        cumulative_public_gets=state.get("cumulative_public_gets", 0),
        per_term_states=dict(Counter(r["state"] for r in rows)),
    )
    if freeze_terminal:
        csv_save(out / "terms.csv", rows)
        csv_save(out / "events.csv", e_rows)
        if stopped:
            summary = (
                f"The terminal record covers {len(closed)} of 22 registered terms and {len(completed)} of five complete events. "
                f"{nmiss} terms stopped with missing observations. The term ledger names their last evidence status."
            )
            score = (
                f"Across fully evidenced terms the conditional pair result is {result['pair_net_cents']}¢."
                if closed
                else "No pair has complete evidence."
            )
            if postable:
                score += f" On {len(postable)} mechanically postable complete terms the sum is {result['physically_postable_pair_net_cents']}¢."
            save(
                out / "report.md",
                f"# Historical mention follow-through\\n\\n{summary}\\n\\n{score} Each NO uses authenticated aggregate cash. Each YES uses a strict public resting-fill estimate. Adobe TAIL and AeroVironment ROBO meet at 100¢ and their freely simultaneous two-sided cash is hypothetical. "
                "All 22 accepted orders were registered in advance. Empty or rejected orders need terminal account evidence for a zero. "
                "Incomplete events carry no whole-event P&L. [Term ledger](terms.csv) · [Event ledger](events.csv) · [Registration](registered.json)\\n".replace(
                    "\\n", "\n"
                ),
            )
        save(out / "status.json", result)
        if stopped:
            save(
                out / "terminal.json",
                dict(
                    state=final_state,
                    at=result["as_of"],
                    completed_terms=len(closed),
                    missing_terms=nmiss,
                    report="report.md",
                    report_sha256=digest((out / "report.md").read_bytes()),
                    terms_sha256=digest((out / "terms.csv").read_bytes()),
                ),
            )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("sample", "replay", "status"))
    parser.add_argument("--main", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.action == "sample":
        print(refresh(args.main))
    elif args.action == "status":
        print(
            json.dumps(read(args.main / OUTPUT / "status.json"), indent=2, default=str)
        )
    else:
        current = read(args.main / OUTPUT / "status.json")
        print(
            json.dumps(
                publish(
                    args.main,
                    read(args.main / RAW / "observations.json", {}),
                    datetime.fromisoformat(current["as_of"]),
                    freeze_terminal=False,
                ),
                indent=2,
                default=str,
            )
        )
