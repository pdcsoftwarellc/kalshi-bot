from datetime import date
import json
import time

import pytest

from research.edge_forward import ercot_recorder as rec
from research.edge_forward.ercot_sources import (
    Store,
    event_for,
    utc,
    choose,
    parse_display,
)


DAY = date(2026, 12, 9)
T = rec.stamp(DAY, 2, 20)
MARKET = {
    "ticker": event_for(DAY) + "-T54000",
    "event_ticker": event_for(DAY),
    "floor_strike": 54000,
    "status": "active",
    "open_time": utc(T - 86000),
    "close_time": utc(T + 86000),
}


def row():
    return {
        "day": str(DAY),
        "event": event_for(DAY),
        "diagnostic": False,
        "editions": {},
        "final": None,
        "exchange": None,
        "selection": None,
    }


def source_html(day, h, vals):
    header = day.strftime("%b %d, %Y") + f" {h:02}:20"
    return (
        f"<p>Last Date and Time: {header}</p><table>"
        + "".join(
            "<tr>"
            + "".join(
                f"<td>{v}</td>" for v in (day.strftime("%m/%d/%Y"), k, 1, 2, 3, 4, val)
            )
            + "</tr>"
            for k, val in vals.items()
        )
        + "</table>"
    ).encode()


class Fake:
    def get(self, stage, url, deadline=None):
        return source_html(DAY, 2, {"0100": 52500, "0200": 54731.93}), {
            "id": 100,
            "received": time.time(),
        }

    def json(self, stage, path, deadline=None):
        return {"market": {**MARKET, "status": "active"}}, {"id": 20}


def test_select_original_board_before_looking_at_depth():
    m = {**MARKET, "floor_strike": 53500, "ticker": event_for(DAY) + "-T53500"}
    assert choose([m, MARKET], {"0100": "54500.00"}, T) == MARKET
    assert choose([m, MARKET], {"0100": "54499.99"}, T) == m
    assert choose([m, MARKET], {"0100": "53999.99"}, T) is None
    assert parse_display(source_html(DAY, 2, {"0100": 3.4, "0200": 4.1}), DAY)[1] == {
        "0100": "3.4",
        "0200": "4.1",
    }


@pytest.mark.parametrize(
    "prior,identified",
    [("no crossing", True), ("missing edition", False), ("missing listing", False)],
)
def test_full_signal_and_fractional_final(tmp_path, monkeypatch, prior, identified):
    now = [T]
    monkeypatch.setattr(time, "time", lambda: now[0])
    st = Store(tmp_path)
    r = row()
    r["editions"]["1"] = {"state": prior}
    r["listing"] = {"markets": [MARKET], "requests": [24], "received": T - 200}
    st.put(r)

    def book(api, market, fees, deadline):
        assert st.events()[0]["selection"]["market"]["ticker"] == MARKET["ticker"]
        return {
            "state": "inside cap",
            "received": now[0],
            "ask_cents": "90",
            "all_in": "90.63",
            "size": "1.00",
            "fee_cents": ".63",
        }

    monkeypatch.setattr(rec, "market_book", book)
    api = Fake()
    rec.capture_edition(st, api, r, DAY, 2, T)
    assert (
        r["selection"]["first_crossing_identified"] == identified
        and r["selection"]["arrival"] is None
    )
    now[0] = T + 59
    rec.obtain_arrival(st, api, r)
    assert r["selection"]["arrival"] is None
    now[0] = T + 60
    rec.obtain_arrival(st, api, r)
    assert r["selection"]["arrival"]["state"] == "inside cap"
    r["exchange"] = {"payout_cents": "94.55", "settled_utc": utc(T + 86400)}
    assert rec.observation(r)["candidate_net_cents"] == ("3.92" if identified else None)
    assert rec.execution(r) == (
        "executable" if identified else "unknown first crossing"
    )


@pytest.mark.parametrize(
    "finish,expected", [(61, "inside cap"), (64, "missing arrival market status")]
)
def test_arrival_depth_is_frozen_across_status_failure_and_restart(
    tmp_path, monkeypatch, finish, expected
):
    now = [T + 60]
    monkeypatch.setattr(time, "time", lambda: now[0])
    st = Store(tmp_path)
    r = row()
    r["selection"] = {
        "first_crossing_identified": True,
        "market": MARKET,
        "decision": {"received": T, "ask_cents": "80", "state": "inside cap"},
        "arrival": None,
    }
    counter = []

    def book(*args):
        counter.append(1)
        return {
            "state": "inside cap",
            "received": now[0],
            "ask_cents": "80",
            "all_in": "81.12",
        }

    monkeypatch.setattr(rec, "market_book", book)

    class Fail:
        def json(self, *a, **kw):
            raise TimeoutError("status missing")

    rec.obtain_arrival(st, Fail(), r)
    assert r["selection"]["arrival"] is None
    loaded = st.events()[0]
    assert loaded["selection"]["first_arrival_book"]["ask_cents"] == "80"
    now[0] = T + finish
    rec.obtain_arrival(st, Fake(), loaded)
    assert len(counter) == 1 and loaded["selection"]["arrival"]["state"] == expected
    assert rec.execution(loaded) == (
        "executable" if finish == 61 else "unknown execution"
    )


def test_missed_deadlines_and_compulsory_final_deadline(tmp_path, monkeypatch):
    st = Store(tmp_path / "data")
    out = tmp_path / "out"
    now = [T + 71]
    monkeypatch.setattr(time, "time", lambda: now[0])
    r = row()
    r["selection"] = {
        "source": {"received": T},
        "decision": None,
        "arrival": None,
        "market": MARKET,
        "first_crossing_identified": True,
    }
    rec.obtain_decision(st, None, r)
    assert rec.execution(r) == "unknown execution"
    r["selection"]["decision"] = {"received": T, "state": "inside cap"}
    r["selection"]["arrival"] = None
    rec.obtain_arrival(st, None, r)
    assert r["selection"]["arrival"]["state"] == "missing arrival clock"
    st.put(r)
    now[0] = rec.stamp(date(2027, 1, 15), 6, 1)
    rec.initialize(st)
    x = rec.tick(st, None, out)
    assert x["collection_complete"] and x["completed_days"] == 0
    review = json.loads((out / "review.json").read_bytes())
    assert (
        review["missing_first_complete_csv_days"] == 30
        and review["decision"] == "collect more data"
    )


def test_known_miss_and_missing_payout_are_separate():
    r = row()
    r["selection"] = {
        "source": {},
        "market": MARKET,
        "first_crossing_identified": True,
        "decision": {"state": "no YES offer"},
        "arrival": {"state": "missing arrival clock"},
    }
    assert rec.observation(r)["candidate_net_cents"] == "0"
    r["selection"]["decision"]["state"] = "inside cap"
    r["selection"]["arrival"].update(
        state="inside cap", all_in="91.60", fee_cents="1.60"
    )
    assert (
        rec.execution(r) == "executable"
        and rec.observation(r)["candidate_net_cents"] is None
    )


def test_clustered_review_power_and_cash_control(tmp_path):
    import math, statistics

    rows = []
    for ix in range(10):
        r = row()
        day = date(2026, 12, ix + 9)
        r["day"] = str(day)
        r["event"] = event_for(day)
        if ix < 2:
            r["selection"] = {
                "source": {},
                "market": MARKET,
                "first_crossing_identified": True,
                "decision": {"state": "inside cap"},
                "arrival": {"state": "inside cap", "all_in": "90", "fee_cents": "1"},
            }
            r["exchange"] = {"payout_cents": "100" if ix == 0 else "0"}
        else:
            r["editions"] = {str(h): {"state": "no crossing"} for h in range(1, 24)}
        rows.append(r)
    data = rec.review(tmp_path, rows)
    assert (
        data["known_pnl_days"] == 10 and data["net_cents_per_known_operating_day"] == -8
    )
    assert (
        data["paired_improvement_vs_cash_per_known_day"] == -8
        and data["known_net_after_one_cent_worse"] == -8.2
    )
    assert (
        data["supported_days_by_month"] == {"2026-12": 2}
        and data["mean_net_without_best_day"] == -10
    )
    assert (
        data["net_and_improvement_ci97_5"][0]
        < 0
        < data["net_and_improvement_ci97_5"][1]
    )
    assert data["power_events_80pct_for_1c"] == math.ceil(
        (
            (
                statistics.NormalDist().inv_cdf(0.9875)
                + statistics.NormalDist().inv_cdf(0.8)
            )
            * statistics.stdev([10, -90] + [0] * 8)
        )
        ** 2
    )
