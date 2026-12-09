"""Book timing, unrounded depth boundaries, dated fees and 30-event missing-data coverage."""

from datetime import UTC, datetime
from types import SimpleNamespace

from research.edge_forward.mention_depth_capture import database, pick
from research.edge_forward.mention_depth_capture import summarize as book_levels
from research.edge_forward.mention_depth_review import execute, rows, summarize
from research.edge_forward.mentions_forward_public import stamp, write


def observation(db, t, at, reason="usable", y="54.0", n="39.0", ys="10", ns="10"):
    with db:
        key = db.execute(
            "insert into request(sent,received,status) values(?,?,?)",
            (at - 0.1, at, 200),
        ).lastrowid
        db.execute(
            "insert into observation values(?,?,?,?,?,?,?,?)",
            (t, key, at, reason, y, n, ys, ns),
        )


def test_strict_preplacement_newest_attempt_and_queue_lag(tmp_path):
    con = database(tmp_path)
    con.execute("insert into queue values('T','E',100,0)")
    observation(con, "T", 104)
    observation(con, "T", 105, "HTTP 429")
    observation(con, "T", 106)
    # Strictly at placement excludes the otherwise usable 106 response. The 105
    # error cannot be silently bypassed using the 104 book.
    d = pick(con, "T", 106, 106, 55, 40)
    assert d["quality"] == "HTTP 429" and "postable" not in d
    assert pick(con, "T", 115.999, 117, 55, 40)["depth_pass"]
    assert "older than" in pick(con, "T", 116.01, 117, 55, 40)["quality"]
    assert "disagree" in pick(con, "T", 107, 107, 55, 42)["quality"]
    assert (
        pick(con, "T", 103, 103, 55, 40)["quality"]
        == "queue observed; no completed pre-placement GET"
    )


def test_size_spread_precision_and_feasibility(tmp_path):
    con = database(tmp_path)
    b = {
        "orderbook_fp": {
            "yes_dollars": [[".5200", "99"], [".5400", "4.75"], [".5400", "5.25"]],
            "no_dollars": [[".4200", "10"]],
        }
    }
    q = book_levels(b)
    assert q == ("54.0000", "42.0000", "10.00", "10")
    observation(con, "T", 10, "usable", *q)
    row = pick(con, "T", 11, 11, 55, 43)
    assert row["postable"] and row["depth_pass"] and row["raw_spread"] == 4
    observation(con, "T", 12, "usable", "54.01", "42", "10", "10")
    assert not pick(con, "T", 13, 13, 55, 43)["depth_pass"]
    observation(con, "T", 14, "usable", "54", "42", "9.99", "10")
    assert not pick(con, "T", 15, 15, 55, 43)["depth_pass"]
    observation(con, "T", 16, "usable", "54", "44", "10", "10")
    assert not pick(con, "T", 17, 17, 55, 45)["postable"]
    b["orderbook_fp"]["no_dollars"] = [[".46", "10"]]
    assert book_levels(b) is None


def synthetic(n=30):
    state = {"placements": {}, "public": {}, "queue_events": []}
    books = {}
    base = datetime(2026, 12, 9, tzinfo=UTC).timestamp()
    for i in range(n):
        e = f"TEST-E{i}"
        t = e + "-WORD"
        p = base + i * 86400
        close = p + 300
        o = {
            "event": e,
            "date": stamp(p)[:10],
            "ticker": t,
            "id": i,
            "placed": p,
            "mirror_placed": p + 0.1,
            "no": 40,
            "yes": 55,
            "spread": 7,
            "mid": 57.5,
            "actual_filled": 1,
            "actual_checked": p + 26,
            "actual_cost": 0.4,
            "actual_fees": 0,
        }
        state["placements"][e] = {t: o}
        tape = [
            {
                "id": f"{i}-small",
                "ts": p + 2.25,
                "side": "yes",
                "block": False,
                "size": "0.60",
                "no": 39,
                "yes": 61,
            },
            {
                "id": f"{i}-full",
                "ts": p + 4,
                "side": "yes",
                "block": False,
                "size": "0.50",
                "no": 39,
                "yes": 61,
            },
        ]
        if i % 2 == 0:
            tape.append(
                {
                    "id": f"{i}-other",
                    "ts": p + 25,
                    "side": "no",
                    "block": False,
                    "size": "1",
                    "no": 46,
                    "yes": 54,
                }
            )
        if i % 3 == 0:
            payout = "0.2750"
        else:
            payout = "1.0000"
        m = {
            "ticker": t,
            "market_type": "binary",
            "close_time": stamp(close),
            "settlement_ts": stamp(close + 1),
            "settlement_value_dollars": payout,
        }
        f = {
            "TEST": {"fee_multiplier": 1, "fee_type": "quadratic", "changes": []},
            "overrides": [
                {
                    "event_ticker": e,
                    "scheduled_ts": stamp(p + 15),
                    "fee_type_override": "quadratic_with_maker_fees",
                    "fee_multiplier_override": 1,
                }
            ],
        }
        state["public"][e] = {
            "markets": {t: m},
            "listing_at": close + 10,
            "fees": f,
            "tapes": {t: {"start": p + 2, "end": close, "trades": tape}},
        }
        books[t] = {
            "postable": True,
            "depth_pass": i % 2 == 0,
            "quality": "usable",
            "first_queue_seen": p - 3,
            "request_in_flight_at_placement": False,
        }
    state["as_of"] = base + n * 86400
    state["books"] = books
    return state


def test_candidate_control_preserve_skips_reconcile_and_missing():
    s = synthetic()
    first = next(iter(s["books"]))
    del s["books"][first]["postable"]
    ev, terms = rows(s, s["books"], s["as_of"])
    out = summarize(ev, terms)
    assert (
        len(ev) == 30
        and all(r["final_windows"] for r in ev)
        and out["paired_events"] == 29
        and out["unobserved_events"] == 1
    )
    assert (
        out["candidate_mean_on_all_registered"] is None
        and out["standalone_control_events"] == 30
    )
    assert (
        terms[0]["no_leg"]["payout"] == 72.5 and terms[0]["yes_leg"]["payout"] == 27.5
    )
    assert terms[0]["no_details"]["fee"] == 0 and terms[0]["yes_details"]["fee"] == 0.44
    assert terms[0]["no_details"]["proof"][-1]["quantity"] == "0.40"
    assert terms[1]["candidate"]["net"] == 0 and terms[1]["control"]["net"] == -40
    assert out["outcome_counts"]["candidate"] == {"depth/spread skip": 15, "both": 14}
    assert (
        out["metrics"]["two_hypothesis_planning_events_for_one_cent"]
        >= out["metrics"]["independent_validation_events_for_one_cent"]
    )
    assert (
        out["metrics"]["net_ci97_5_two_hypothesis_planning"][0]
        <= out["metrics"]["net_ci95"][0]
    )
    assert out["actual_no_vs_tape"] == {"(True, True)": 29}


def test_offline_checkpoint_replay(tmp_path):
    s = synthetic()
    ev, tr = rows(s, s["books"], s["as_of"])
    out = tmp_path / "out"
    raw = tmp_path / "raw"
    write(out / "freeze.json", {"target": 30})
    write(out / "review-30.json", {"analysis": summarize(ev, tr)})
    write(raw / "checkpoint-inputs.json.gz", s)
    assert execute(SimpleNamespace(mode="replay", raw=raw, out=out))["verified"]


def test_market_window_trigger_preserves_first_30_and_unmatched_book(
    tmp_path, monkeypatch
):
    s = synthetic(31)
    raw = tmp_path / "raw"
    out = tmp_path / "out"
    source = tmp_path / "source.json"
    now = s["as_of"]
    monkeypatch.setattr(
        "research.edge_forward.mention_depth_review.time.time", lambda: now
    )
    freeze = {
        "boundary": "2026-12-08T19:33:05Z",
        "excluded_events": [],
        "target": 30,
        "protocol_sha256": "test",
    }
    write(out / "freeze.json", freeze)
    write(source, {"non_sports_series": ["TEST"], "orders": [], "queue": {}})
    args = SimpleNamespace(mode="run", out=out, raw=raw, source=source, mirror=None)
    db = database(raw)
    for i, (e, g) in enumerate(s["placements"].items()):
        t, o = next(iter(g.items()))
        s["public"][e].update(last_ok=now, tickers=[t])
        if i:
            observation(db, t, o["placed"] - 1, ys="10" if i % 2 == 0 else "9")
    db.close()
    write(raw / "capture-status.json", {"health": "ok", "observed_at": stamp(now)})
    t = "TEST-E4-WORD"
    saved = s["public"]["TEST-E4"]["tapes"].pop(t)
    write(raw / "inputs.json.gz", s)
    status = execute(args)
    assert (
        status["registered_events"] == 30
        and status["completed_market_windows"] == 29
        and not status["milestone_reached"]
    )
    assert status["additional_events_after_first_30"] == 1
    s["public"]["TEST-E4"]["tapes"][t] = saved
    write(raw / "inputs.json.gz", s)
    final = execute(args)
    assert (
        final["remaining_to_30"] == 0
        and final["milestone_reached"]
        and final["complete_paired_events"] == 29
    )
    args.mode = "replay"
    got = execute(args)["checkpoint"]
    assert (
        got["standalone_control_events"] == 30
        and got["all_registered_identification_bounds"] is not None
    )
    assert got["candidate_mean_on_all_registered"] is None
