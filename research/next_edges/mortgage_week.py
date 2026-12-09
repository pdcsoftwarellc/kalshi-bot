"""One scheduled, recoverable observation of the December 10 Freddie Mac market."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import subprocess
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

from research.edge_forward.nba_store import atomic

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "research/results/edge-forward/mortgage-dec10"
DEFAULT_RAW = ROOT / "data/raw/mortgage-forward-dec10"
RELEASE_DAY = date(2026, 12, 10)
D = datetime(2026, 12, 9, 15, tzinfo=UTC).timestamp()
A = D + 60
R = datetime(2026, 12, 10, 17, tzinfo=UTC).timestamp()
END = R + 7 * 24 * 3600
STAGES = (
    "decision_book",
    "arrival_book",
    "selection",
    "mba",
    "freddie",
    "settled_market",
)
BOOKS = {"decision_book", "arrival_book"}
WINDOWS = {
    "decision_book": (D, D + 10),
    "arrival_book": (A, A + 10),
    "mba": (D - 3 * 3600, D),
    "selection": (D - 300, D),
    "freddie": (R, END),
    "settled_market": (R, END),
}


def iso(t):
    return datetime.fromtimestamp(t, UTC).isoformat(timespec="milliseconds")


def read(p):
    return json.loads(p.read_bytes())


def write(p, value):
    atomic(
        p,
        (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode(),
    )


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def register(out):
    path = out / "registration.json"
    source = (
        ROOT / "research/results/mortgage-survey-history/freddie-first-releases.json"
    )
    manifest = read(source.with_name("manifest.json"))
    if sha(source) != manifest["input_sha256"][source.name]:
        raise ValueError(
            "Prior Freddie snapshot disagrees with its historical manifest"
        )
    prior = read(source)["2026-12-03"]
    protocol = Path(__file__).with_name("mortgage_week_protocol.md")
    fixed = {
        "event": "KX30YMORTW-26DEC10",
        "decision_utc": iso(D),
        "arrival_utc": iso(A),
        "freddie_release_utc": iso(R),
        "grade_deadline_utc": iso(END),
        "prior": prior,
        "prior_archive_sha256": sha(source),
        "protocol_sha256": sha(protocol),
    }
    if path.exists():
        old = read(path)
        if any(old.get(k) != v for k, v in fixed.items()):
            raise ValueError("Registration changed")
        return old
    if time.time() >= D:
        raise ValueError("Cannot register a decision retrospectively")
    registration = {"registered_utc": iso(time.time()), **fixed}
    write(path, registration)
    atomic(out / "protocol.md", protocol.read_bytes())
    return registration


def new_state(reg):
    return {
        "event": reg["event"],
        "prior_rate": reg["prior"]["rate_percent"],
        "stages": {},
        "attempts": {},
    }


def stop_stage(state, stage, status, reason):
    state["stages"][stage] = {"status": status, "reason": reason}


def finish_misses(state, now):
    done = state["stages"]
    for k, (start, end) in WINDOWS.items():
        if k in done:
            continue
        if now >= end:
            stop_stage(state, k, "missing", "scheduled receipt window expired")
    for k in (*BOOKS, "settled_market"):
        start = WINDOWS[k][0]
        if (
            k not in done
            and now >= start
            and "selection" in done
            and not state.get("selection")
        ):
            stop_stage(state, k, "missing", "no timely selected strike")


def planned(state, now):
    """Priority for exact market reads over work that can be retried."""
    finish_misses(state, now)
    todo = []
    for kind in STAGES:
        if kind in state["stages"]:
            continue
        at, end = WINDOWS[kind]
        last = state["attempts"].get(kind, [])
        if last:
            at = max(at, last[-1].get("next", at))
        if at <= now < end:
            return kind, now
        todo.append(min(at, end))
    return None, min(todo, default=None)


def retry_seconds(kind, now):
    if kind in BOOKS:
        return 0.15
    if kind == "selection":
        return 15
    if kind == "mba":
        return 30 if now > D - 600 else 300
    return 120 if now < R + 7200 else 1800


def budget(kind, now):
    end = WINDOWS[kind][1]
    if kind == "mba":
        # Leave the selection clock and the book clock free.
        if now < D - 300:
            end = min(end, D - 301)
        end = min(end, D - 2)
    if kind == "selection":
        end = min(end, D - 1)
    return min(end - now, 9.8 if kind in BOOKS else 40)


def fetch(kind, raw, state):
    if kind in ("mba", "freddie"):
        from research.next_edges.mortgage_week_sources import (
            observe_freddie,
            observe_mba,
        )

        observer = observe_mba if kind == "mba" else observe_freddie
        return observer(raw, RELEASE_DAY)
    from research.next_edges.mortgage_week_exchange import (
        get_book,
        get_settlement,
        select_market,
    )

    if kind == "selection":
        return select_market(raw, D, state["prior_rate"])
    ticker = state["selection"]["market"]["ticker"]
    if kind in BOOKS:
        return get_book(raw, ticker, kind)
    return get_settlement(raw, ticker)


def accept(state, kind, result):
    if not result:
        return False
    begin, end = WINDOWS[kind]
    received = result.get("received")
    if (
        not isinstance(received, (int, float))
        or not begin <= received <= end
        or (kind == "selection" and received >= D)
    ):
        return False
    if kind in BOOKS and (
        not begin <= result.get("sent", 0) <= received
        or result.get("book_status") == "transport_error"
    ):
        return False
    if kind == "settled_market":
        state["settled_market"] = result["market"]
        state["settlement_receipt"] = result
    else:
        state[kind] = result
    stop_stage(state, kind, "observed", "timely response saved")
    return True


def saved_receipt(state, raw, kind):
    study = raw / "study"
    if kind in BOOKS:
        from research.next_edges.mortgage_week_exchange import recover_book

        return recover_book(study, state["selection"]["market"]["ticker"], kind)
    if kind in ("freddie", "mba"):
        day = "2026-12-09" if kind == "mba" else "2026-12-10"
        path = study / "mortgage-week-sources" / day / kind / "first-observation.json"
        return read(path) if path.is_file() else None
    stage = "selection" if kind == "selection" else "settlement"
    folder = study / "exchange-receipts" / "stages" / stage
    # Only complete and content-addressed stage receipts can survive a child exit.
    receipts = []
    for path in folder.glob("*.json"):
        if path.stem != sha(path):
            continue
        result = read(path)
        if isinstance(result.get("received"), (float, int)) and result.get("market"):
            result["stage_file"] = str(path.relative_to(folder.parent.parent))
            receipts.append(result)
    return min(receipts, key=lambda r: r["received"], default=None)


def recover(state, raw):
    """A completed child receipt can survive a parent restart before state publication."""
    for kind, attempts in state["attempts"].items():
        if kind in state["stages"] or not attempts:
            continue
        last = attempts[-1]
        if "file" not in last:
            continue
        path = raw / "attempts" / last["file"]
        if path.is_file() and accept(state, kind, read(path).get("result")):
            last["status"] = "receipt recovered"
        elif last.get("status") == "started":
            last["status"] = "interrupted; no completed receipt"
            saved = saved_receipt(state, raw, kind)
            if accept(state, kind, saved):
                last["status"] = "raw receipt recovered"
            elif kind in BOOKS:
                stop_stage(
                    state,
                    kind,
                    "missing",
                    "interrupted attempted book read without completed receipt",
                )


def execute(out, raw, state, kind):
    start = time.time()
    allowed = budget(kind, start)
    attempts = state["attempts"].setdefault(kind, [])
    if allowed < 0.2:
        if kind in BOOKS:
            stop_stage(state, kind, "missing", "too late for a timed read")
        else:
            attempts.append({"status": "deferred for fixed clock", "next": start + 2})
        return
    number = len(attempts) + 1
    filename = f"{kind}-{number}.json"
    path = raw / "attempts" / filename
    attempt = {
        "file": filename,
        "started": iso(start),
        "status": "started",
        "next": start + retry_seconds(kind, start),
    }
    attempts.append(attempt)
    write(out / "observation.json", state)
    cmd = [
        sys.executable,
        "-m",
        "research.next_edges.mortgage_week",
        "_fetch",
        "--kind",
        kind,
        "--raw",
        str(raw),
        "--out",
        str(out),
        "--result",
        str(path),
    ]
    try:
        completed = subprocess.run(
            cmd, cwd=ROOT, timeout=allowed, capture_output=True, text=True, check=False
        )
        if not path.is_file():
            raise ValueError(
                f"child exit {completed.returncode}: {completed.stderr[-400:]}"
            )
        value = read(path)
        if accept(state, kind, value.get("result")):
            attempt["status"] = "observed"
        else:
            attempt["status"] = (
                value.get("error")
                or (value.get("result") or {}).get("book_status")
                or "no eligible response"
            )
    except (subprocess.TimeoutExpired, OSError, ValueError) as e:
        attempt["status"] = str(e)[-500:]
        if path.is_file() and accept(state, kind, read(path).get("result")):
            attempt["status"] = "receipt recovered"
        else:
            saved = saved_receipt(state, raw, kind)
            if accept(state, kind, saved):
                attempt["status"] = "raw receipt recovered"
            elif kind in BOOKS and not saved:
                stop_stage(
                    state,
                    kind,
                    "missing",
                    "interrupted attempt without a completed receipt",
                )
    if (
        kind in BOOKS
        and kind not in state["stages"]
        and (len(attempts) >= 2 or time.time() >= WINDOWS[kind][1] - 0.2)
    ):
        stop_stage(state, kind, "missing", "no timely receipt from attempted book read")


def publish(out, state, now, kind, due):
    from research.next_edges.mortgage_week_review import evaluate, render

    review = evaluate(state)
    intro = [
        "# December 10 mortgage observation",
        f"The prior Freddie Mac rate was {state['prior_rate']}%. The comparison uses the December 9 MBA survey and the unchanged prior rate on the same strike.",
    ]
    if now < D:
        intro.append(
            "The two direct-book reads are scheduled for December 9 at 9:00 and 9:01 a.m. Central. The Freddie Mac release is due December 10 at 11:00 a.m. Central."
        )
    else:
        intro.append(render(review).strip())
    if (out / "preflight.json").exists():
        intro.append("[December 8 rehearsal, excluded from scoring](preflight.json)")
    historical = out.parent.parent / "mortgage-survey-history" / "report.md"
    if historical.is_file():
        intro.append(
            "In the historical replay, 14 weeks had both forecasts and only three had "
            "entry-price estimates. Those three averaged −3.20¢ per week for the MBA rule "
            "and +9.65¢ for the unchanged rate. "
            "[Historical evidence](../../mortgage-survey-history/report.md)"
        )
    intro.append(
        "[Registered rule](protocol.md) · [Observation receipts](observation.json) · [Machine-readable review](review.json)"
    )
    intro.append(
        "Replay offline from the main checkout with "
        "`.venv/bin/python -m research.next_edges.mortgage_week replay`."
    )
    atomic(out / "report.md", ("\n\n".join(intro) + "\n").encode())
    write(out / "review.json", review)
    closed = all(k in state["stages"] for k in BOOKS)
    terminal = all(k in state["stages"] for k in STAGES)
    status = {
        "event": state["event"],
        "checked": iso(now),
        "phase": "graded or expired"
        if terminal
        else "waiting for official grade"
        if closed
        else "collecting",
        "book_windows_closed": closed,
        "terminal": terminal,
        "next_utc": iso(due) if due is not None else None,
        "progress": {k: v["status"] for k, v in state["stages"].items()},
        "current_action": kind,
        "decision_utc": iso(D),
        "arrival_utc": iso(A),
        "scheduled_release_utc": iso(R),
    }
    write(out / "status.json", status)
    if terminal and not (out / "terminal.json").exists():
        write(
            out / "terminal.json",
            {"completed_utc": iso(now), "status": status, "review": review},
        )
    return terminal


def serve(out, raw, once=False):
    out.mkdir(exist_ok=True, parents=True)
    raw.mkdir(exist_ok=True, parents=True)
    with (raw / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if (out / "terminal.json").exists():
            return
        reg = register(out)
        state = (
            read(out / "observation.json")
            if (out / "observation.json").exists()
            else new_state(reg)
        )
        recover(state, raw)
        last_publication = 0
        while True:
            now = time.time()
            before = len(state["stages"])
            kind, due = planned(state, now)
            if kind is not None:
                execute(out, raw, state, kind)
                write(out / "observation.json", state)
                now = time.time()
                kind, due = planned(state, now)
            if (
                len(state["stages"]) != before
                or now - last_publication > 30
                or due is None
                or once
                or kind
            ):
                write(out / "observation.json", state)
                if publish(out, state, now, kind, due):
                    break
                last_publication = now
            if once:
                break
            time.sleep(max(0, min(30, due - time.time())))


def preflight(out, raw):
    from research.next_edges.mortgage_week_exchange import get_book, select_market

    reg = register(out)
    destination = out / "preflight.json"
    if destination.exists():
        return read(destination)
    folder = raw / "rehearsal"
    folder.mkdir(exist_ok=True, parents=True)

    def get_or_set(name, request):
        path = folder / (name + ".json")
        if not path.exists():
            write(path, request())
        return read(path)

    sel = get_or_set(
        "selection",
        lambda: select_market(folder, time.time(), reg["prior"]["rate_percent"]),
    )
    t = sel["market"]["ticker"]
    first = get_or_set("book1", lambda: get_book(folder, t, "preflight_decision"))
    if not (folder / "book2.json").exists():
        wait = first["received"] + 60 - time.time()
        if wait > 0:
            time.sleep(wait)
    second = get_or_set("book2", lambda: get_book(folder, t, "preflight_arrival"))
    data = {
        "eligible_for_study": False,
        "selection": sel,
        "first": first,
        "second": second,
        "seconds_between_receipts": second["received"] - first["received"],
    }
    write(destination, data)
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action",
        choices=["register", "serve", "check", "preflight", "replay", "_fetch"],
    )
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    p.add_argument("--kind", choices=STAGES)
    p.add_argument("--result", type=Path)
    args = p.parse_args()
    if args.action == "register":
        print(json.dumps(register(args.out)))
    elif args.action in ("serve", "check"):
        serve(args.out, args.raw, once=args.action == "check")
    elif args.action == "preflight":
        val = preflight(args.out, args.raw)
        print(val["selection"]["market"]["ticker"], val["seconds_between_receipts"])
    elif args.action == "replay":
        from research.next_edges.mortgage_week_review import evaluate, render

        print(render(evaluate(read(args.out / "observation.json"))))
    else:
        try:
            result = fetch(
                args.kind, args.raw / "study", read(args.out / "observation.json")
            )
            observation = {"result": result}
        except (
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            ArithmeticError,
            TypeError,
        ) as e:
            observation = {"error": f"{type(e).__name__}: {e}"}
        write(args.result, observation)
