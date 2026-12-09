"""Boundary, public-route, partial-settlement, checkpoint and pinned accounting regressions."""

import csv
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from research.edge_forward.mentions_forward import (
    events_and_terms,
    observe,
    render,
    replay,
    term,
    through,
)
from research.edge_forward.mentions_forward_public import Public, read, stamp, ts, write

ROOT = Path(__file__).resolve().parents[2]


def trade(tid, time, side="yes", size="1", no=30, block=False):
    return {
        "id": tid,
        "ts": time,
        "side": side,
        "size": size,
        "yes": 100 - no,
        "no": no,
        "block": block,
    }


def test_price_time_direction_quantity_and_missing():
    tape = [
        trade("arrive", 10),
        trade("same-side", 11, "no"),
        trade("unknown-block", 11.2, block=None),
        trade("block", 11.5, block=True),
        trade("touch", 12, no=31),
        trade("small", 13, size="0.62"),
        trade("expiry", 14),
    ]
    partial, full = through(tape, "no", 31, 10, 14)
    assert not full and [r["id"] for r in partial] == ["small"]
    tape.insert(-1, trade("second", 13.5, size="0.55"))
    fullprints, full = through(tape, "no", 31, 10, 14)
    assert full and fullprints[-1]["quantity"] == "0.38"


def test_original_first_five_term_accounting():
    base = ROOT / "research/results/edge-discovery-2026-12-07"
    pub = read(base / "public-inputs.json.gz")
    inv = read(base / "inventory.json")
    now = ts("2026-12-07T23:46:17Z")
    with (base / "mention-terms.csv").open() as f:
        previous = {r["ticker"]: r for r in csv.DictReader(f)}
    checked = 0
    for e, g in inv["mentions"].items():
        for o in g:
            t = o["ticker"]
            o["event"] = e
            m = pub["mentions"][e][t]["market"]
            periods = pub["mentions"][e][t]["trades"]
            end = min(now, ts(m["close_time"]))
            settled = m["settlement_ts"] is not None and ts(m["settlement_ts"]) <= now
            q = {
                "fees": pub["fees"],
                "markets": {t: m},
                "tapes": {
                    t: {
                        "start": o["placed"] - 3600,
                        "end": end,
                        "final": settled and end < now,
                        "trades": periods,
                    }
                },
            }
            r = term(o, q, now)
            old = previous[t]
            if r["complete"]:
                checked += 1
            for role in ("candidate", "control", "mirror"):
                assert r[role]["net"] == (
                    float(old[role + "_net"]) if old[role + "_net"] else None
                )
            for side in ("yes", "no"):
                assert r.get(side + "_completion_id") == (
                    old[side + "_print_id"] or None
                )
            assert r["passed"] == (old["passed"] == "True")
    assert checked == 122


def test_boundary_excludes_whole_and_caps_first_five():
    now = ts("2026-12-08T18:46:36Z")
    base = {
        "family": "earnings calls",
        "rule": "mention_no",
        "spread": 3,
        "side": "no",
        "yes_mid": 50,
        "price": 50,
        "status": "open",
        "day": "2026-12-09",
    }

    def o(name, at, i, mid=50):
        return {
            **base,
            "event": name,
            "ticker": name + "-T" + str(i),
            "id": i,
            "placed": at,
            "yes_mid": mid,
        }

    records = [
        o("S-OLD", now, 1, 95),
        o("S-OLD", now + 1, 2),
        o("S-KNOWN", now + 2, 3),
        o("S-NEW", now + 2, 4, 10),
    ]
    records.extend(o("S-NEW", now + 7, i) for i in range(10, 4, -1))
    source = {"orders": records, "non_sports_series": ["S"], "queue": {}}
    s = {"as_of": now + 10}
    observe(
        s, source, {"boundary": stamp(now), "excluded_events": ["S-KNOWN"]}, now + 10
    )
    ev, tr = events_and_terms(s, now + 10)
    assert len(ev) == 1 and len(tr) == 5 and [r["id"] for r in tr] == [5, 6, 7, 8, 9]
    assert not ev[0]["paired_complete"]
    assert all(r["candidate"]["net"] is None for r in tr)


def synthetic(n):
    events = {}
    public = {}
    base = ts("2026-12-09T00:00:00Z")
    for i in range(n):
        placed = base + i * 86400
        day = datetime.fromtimestamp(placed, UTC).date().isoformat()
        e = f"TEST-{i:03d}"
        t = e + "-TERM"
        close = placed + 200
        o = {
            "event": e,
            "ticker": t,
            "date": day,
            "placed": placed,
            "id": i + 1,
            "mid": 50,
            "no": 37,
            "yes": 58,
            "spread": 7,
            "mirror_placed": placed + 0.25,
            "actual_checked": None,
        }
        events[e] = {t: o}
        tape = [
            trade("prior" + str(i), placed - 200, size="10"),
            trade("n" + str(i), placed + 10, no=36),
            trade("y" + str(i), placed + 40, "no", no=43),
        ]
        m = {
            "ticker": t,
            "market_type": "binary",
            "close_time": stamp(close),
            "settlement_ts": stamp(close + 1),
            "settlement_value_dollars": "0.2750",
        }
        p = {
            "TEST": {"fee_type": "quadratic", "fee_multiplier": 1, "changes": []},
            "overrides": [],
        }
        public[e] = {
            "markets": {t: m},
            "tapes": {
                t: {"start": placed - 3600, "end": close, "final": True, "trades": tape}
            },
            "fees": p,
            "listing_at": close + 60,
        }
    now = base + n * 86400
    return {
        "placements": events,
        "public": public,
        "as_of": now,
        "source_mtime": now,
        "errors": {},
        "excluded_count": 76,
        "all_postboundary_no_events": n,
        "queue_events": [],
    }


def test_thirtieth_complete_keeps_earlier_pending_and_checkpoint_is_immutable(tmp_path):
    state = synthetic(32)
    out = tmp_path / "public"
    out.mkdir()
    raw = tmp_path / "raw"
    raw.mkdir()
    freeze = {
        "boundary": "2026-12-08T18:46:36Z",
        "target": 30,
        "original_power_target": 102530,
    }
    write(out / "freeze.json", freeze)
    saved = deepcopy(state["public"])
    for e in ("TEST-000", "TEST-001", "TEST-002"):
        state["public"][e] = {}
    first = render(state, out, raw, freeze)
    assert first["complete_paired_events"] == 29 and not first["milestone_reached"]
    state["as_of"] += 900
    state["public"]["TEST-002"] = saved["TEST-002"]
    second = render(state, out, raw, freeze)
    assert (
        second["complete_paired_events"] == 30
        and second["registered_events"] == 32
        and second["milestone_reached"]
    )
    before = (out / "review-30.json").read_bytes()
    review = read(out / "review-30.json")
    assert (
        len(review["checkpoint_events"]) == 30
        and "TEST-000" not in review["checkpoint_events"]
        and review["checkpoint_events"][-1] == "TEST-002"
    )
    assert (
        review["metrics"]["candidate_fills"] == 30
        and review["metrics"]["net_per_event"] == 35.5
    )
    assert (
        review["metrics"]["mirror_net"] == 30 * (27.5 - 58)
        and review["metrics"]["paired_improvement"] == 0
    )
    assert (
        review["full_placement_cohort"]["candidate_missing"] == 2
        and review["full_placement_cohort"]["net_per_all_registered"] is None
    )
    assert (
        not review["promotion_gates"]["paired_sample"]
        and not review["promotion_gates"]["positive_adjusted_improvement_lower"]
    )
    assert replay(SimpleNamespace(out=out, raw=raw))["verified"]
    state["as_of"] += 900
    state["public"]["TEST-000"] = saved["TEST-000"]
    later = render(state, out, raw, freeze)
    assert (
        later["complete_paired_events"] == 31
        and (out / "review-30.json").read_bytes() == before
    )


def test_public_cutoff_crossing_dedups_boundary_trade():
    class Fake:
        def __init__(self):
            self.cut = {"trades_created_ts": "1970-01-01T00:01:40Z"}
            self.calls = []

        def pages(self, path, field, **params):
            self.calls.append((path, params))
            return [
                {
                    "trade_id": "same",
                    "created_time": stamp(100),
                    "ticker": "T",
                    "count_fp": "0.75",
                    "taker_side": "yes",
                    "taker_outcome_side": "yes",
                    "taker_book_side": "bid",
                    "is_block_trade": False,
                    "yes_price_dollars": "0.7000",
                    "no_price_dollars": "0.3000",
                }
            ]

    api = Fake()
    result = Public.trades(api, "T", 90, 110)
    assert len(result) == 1 and [r[0] for r in api.calls] == [
        "/historical/trades",
        "/markets/trades",
    ]
