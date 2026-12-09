from copy import deepcopy
from itertools import islice
import json
import time

import numpy as np
import pytest

from research.edge_forward import nba_recorder as recorder
from research.edge_forward.nba_review import date_indices, review
from research.edge_forward.nba_rules import taker_fee
from research.edge_forward.nba_store import Store, utc, ts


EVENT = "KXNBAPTS-26DEC08BOSATL"
D = ts("2026-12-08T23:30:00Z")
FEE = {
    "KXNBAPTS": {"changes": [], "fee_type": "quadratic", "fee_multiplier": 1},
    "overrides": [],
}


class FakePublic:
    def __init__(self):
        self.n = 0
        self.tip = D + 1800
        self.partial = False

    def ref(self):
        self.n += 1
        return {"id": self.n, "sent": time.time(), "received": time.time() + 0.01}

    def pages(self, stage, path, params, field, deadline=None):
        ref = self.ref()
        if path == "/events":
            w = EVENT.replace("KXNBAPTS", "KXNBAGAME")
            out = {
                "events": [{"event_ticker": w}],
                "milestones": [
                    {
                        "type": "basketball_game",
                        "start_date": utc(self.tip),
                        "id": "abc",
                        "primary_event_tickers": [w],
                    }
                ],
            }
        else:
            assert path == "/markets"
            out = {"markets": []}
            for p in ("A", "B"):
                for strike in (10, 15, 20):
                    out["markets"].append(
                        dict(
                            ticker=f"{EVENT}-{p}-{strike}",
                            event_ticker=EVENT,
                            market_type="binary",
                            custom_strike={"basketball_player": p},
                            floor_strike=strike - 0.5,
                            strike_type="greater",
                            rules_primary=f"If {p} scores {strike}+ points, settle Yes.",
                            rules_secondary="NBA players in the game.",
                            volume_fp="0.0" if time.time() < D - 30 else "1.0",
                            open_time=utc(D - 86400),
                            close_time=utc(D + 86400),
                            status="active",
                        )
                    )
        return out[field], [ref], [out]

    def get(self, stage, path, params=(), deadline=None):
        ref = self.ref()
        if path == "/markets/orderbooks":
            quotes = []
            for _, ticker in params:
                p, s = ticker.rsplit("-", 2)[-2:]
                bid = {
                    "A": {"10": 80, "15": 56, "20": 50},
                    "B": {"10": 62, "15": 56, "20": 40},
                }[p][s]
                sz = 0.4 if time.time() >= D + 60 and p == "B" else 10
                quotes.append(
                    {
                        "ticker": ticker,
                        "orderbook_fp": {
                            "yes_dollars": [[str(bid / 100), "3.00"]],
                            "no_dollars": [[str((98 - bid) / 100), str(sz)]],
                        },
                    }
                )
            return {"orderbooks": quotes[:-1] if self.partial else quotes}, ref
        if path == "/historical/cutoff":
            return {"market_settled_ts": utc(D - 80 * 86400)}, ref
        ticker = path.removeprefix("/markets/")
        assert ticker.startswith(EVENT)
        return {
            "market": {
                "ticker": ticker,
                "settlement_ts": utc(D + 7900),
                "settlement_value_dollars": ".6672",
            }
        }, ref


def init(root):
    st = Store(root)
    st.set("started", D - 600)
    st.set("fees", {"values": FEE, "received": D - 600, "refs": [123]})
    st.set("probe", {"counted": False})
    return st


def test_pipeline_clock_and_fractional_settlement(tmp_path, monkeypatch):
    clock = [D - 100]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    api = FakePublic()
    st = init(tmp_path)
    for offset in (-100, -54, -22, -13, 0):
        clock[0] = D + offset
        status = recorder.tick(st, api)
    row = st.events()[0]
    assert row["result"]["reason"] == "selected"
    arms = row["result"]["arms"]
    assert arms["candidate"]["selection"]["ticker"].endswith("A-15")
    assert arms["control"]["selection"]["ticker"].endswith("B-15")
    assert status["priceable_games"] == 1 and status["pending_arrivals"] == 2
    original = deepcopy(row)
    for book in row["head"]["markets"].values():
        book["volume_fp"] = "1.0"
    strict = recorder.decide(row, st.get("fees"), D - 1, D)
    assert not strict["priceable"] and strict["direct_priceable"]
    api.tip += 600
    clock[0] = D + 20
    recorder.schedule(st, api)
    r = st.events()[0]
    assert r["decision"] == D and r["latest_postdecision_revision"]["tip"] == api.tip
    assert r["result"] == original["result"]
    clock[0] = D + 60
    api.partial = True
    recorder.tick(st, api)
    assert st.events()[0]["result"]["arms"]["control"]["arrival"] is None
    api.partial = False
    clock[0] = D + 62
    status = recorder.tick(st, api)
    assert (
        status["pending_arrivals"] == 0
        and status["candidate_direct_ask_observations"] == 1
    )
    clock[0] = D + 9001
    status = recorder.tick(st, api)
    assert status["pending_settlements"] == 0
    out = review(st.events())
    assert out["paired_known_games"] == 1 and out["paired_supported_fills"] == 1
    assert out["arm_states"]["control"] == {"less than one contract at best ask": 1}
    assert out["net_per_paired_game"] == pytest.approx(
        66.72
        - 58
        - taker_fee(
            FEE,
            original["tail"]["markets"][arms["candidate"]["selection"]["ticker"]],
            D + 60,
            58,
        )
    )
    arm = st.events()[0]["result"]["arms"]["candidate"]
    assert arm["settlement"]["payout_cents"] == 66.72


def test_registration_cutoff_and_recovery(tmp_path, monkeypatch):
    clock = [D - 100]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    api = FakePublic()
    st = init(tmp_path)
    recorder.tick(st, api)
    api.partial = True
    clock[0] = D - 54
    recorder.tick(st, api)
    assert not st.events()[0]["head"]["complete"]
    clock[0] = D - 51
    api.partial = False
    recorder.tick(st, api)
    assert st.events()[0]["head"]["complete"]
    clock[0] = D + 100
    rec = recorder.tick(st, api)
    assert rec["priceable_games"] == 0 and rec["selected_games"] == 0
    assert rec["reasons"] == {"decision processing missed before arrival": 1}


def test_gate_and_retirement(tmp_path):
    st = init(tmp_path)
    for i in range(30):
        d = D + i * 600
        st.put(
            {
                "event": f"game{i}",
                "date": f"2026-12-{8 + i // 3:02}",
                "decision": d,
                "tip": d + 1800,
                "schedule_seen": d - 25,
                "result": {"priceable": True, "reason": "no discount", "arms": {}},
            }
        )
        stats = recorder.health_export(st, d + 3)
        assert stats["checkpoint_reached"] == (i == 29)
    assert stats["fixture_dates"] == 10 and stats["collection_complete"]
    assert (tmp_path / "review.md").is_file()
    q = json.loads((tmp_path / "review.json").read_text())
    assert q["decision"] == "retire" and q["power_events_80pct_for_1c"] is None
    assert q["net_ci97_5"] == [0, 0] and q["paired_known_games"] == 30
    assert len(json.loads((tmp_path / "checkpoint.json").read_text())["cohort"]) == 30


def test_fee_model_and_original_bootstrap_draws():
    for n in (2, 3, 7, 10, 12, 29, 30, 47):
        assert (
            list(islice(date_indices(n), 5000))
            == np.random.default_rng(1207).integers(n, size=5000).tolist()
        )
    market = {"event_ticker": EVENT, "fee_waiver_expiration_time": utc(D)}
    assert (
        taker_fee(FEE, market, D - 1, 50) == 0 and taker_fee(FEE, market, D, 50) == 1.75
    )


@pytest.mark.parametrize(
    "depth,price,has_clock,expected_status,expected_decision,expected_feasibility,pnl",
    [
        (
            0.0,
            58,
            True,
            "less than one contract at best ask",
            "retire",
            "no executable one-lot",
            0,
        ),
        (
            0.99,
            58,
            True,
            "less than one contract at best ask",
            "retire",
            "no executable one-lot",
            0,
        ),
        (
            None,
            None,
            True,
            "no displayed YES ask",
            "retire",
            "no executable one-lot",
            0,
        ),
        (
            None,
            58,
            True,
            "missing arrival ask size",
            "collect more data",
            "unidentifiable",
            None,
        ),
        (
            2.0,
            58,
            False,
            "missing arrival window",
            "collect more data",
            "unidentifiable",
            None,
        ),
        (
            1.0,
            58,
            True,
            "displayed one-contract ask",
            "collect more data",
            "executable one-lot observed",
            15,
        ),
    ],
)
def test_retirement_matches_arrival_depth_and_ledger(
    tmp_path,
    depth,
    price,
    has_clock,
    expected_status,
    expected_decision,
    expected_feasibility,
    pnl,
):
    import csv

    st = init(tmp_path)
    q = {
        "sent": D + 60 if has_clock else None,
        "received": D + 60.1 if has_clock else None,
        "bid": 56,
        "ask": price,
        "ask_size": depth,
    }
    status = recorder.arrival_disposition(q, D + 60, D + 75)
    assert status == expected_status
    arr = {"status": status, "quote": q}
    if status == "displayed one-contract ask":
        arr.update(cost_cents=60, fee_cents=2)
    candidate = {
        "selection": {"ticker": "A", "ask": 58, "estimate": 66, "discount": 6},
        "arrival": arr,
        "settlement": {"payout_cents": 75},
    }
    r = {
        "event": EVENT,
        "date": "2026-12-08",
        "tip": D + 1800,
        "decision": D,
        "schedule_seen": D - 20,
        "result": {
            "reason": "selected",
            "priceable": True,
            "arms": {"candidate": candidate},
        },
    }
    st.put(r)
    recorder.health_export(st, D + 100)
    ledger = next(csv.DictReader((tmp_path / "event_ledger.csv").open()))
    assert ledger["candidate_net_cents"] == ("" if pnl is None else str(pnl))
    assert ledger["candidate_cost_cents"] == (
        "60" if pnl == 15 else "0" if pnl == 0 else ""
    )
    assert ledger["candidate_fee_cents"] == (
        "2" if pnl == 15 else "0" if pnl == 0 else ""
    )
    assert ledger["candidate_displayed_size"] == (
        "0" if price is None else "" if depth is None else str(depth)
    )
    out = review([r])
    assert (
        out["decision"] == expected_decision
        and out["execution_feasibility"] == expected_feasibility
    )
    assert out["unknown_candidate_arrival_games"] == int(pnl is None)
    assert out["executable_candidate_games"] == int(pnl == 15)
    assert out["observed_unavailable_candidate_games"] == int(pnl == 0)
    assert out["paired_known_games"] == 0 and out["matched_games"] == 0


def test_unidentified_mixed_with_observed_nonfills():
    def game(status):
        return {
            "event": status,
            "date": "2026-12-08",
            "result": {
                "priceable": True,
                "reason": "selected",
                "arms": {
                    "candidate": {
                        "arrival": {"status": status},
                        "settlement": {"payout_cents": 100},
                    }
                },
            },
        }

    out = review([game("missing arrival window"), game("no displayed YES ask")])
    assert (
        out["decision"] == "collect more data"
        and out["execution_feasibility"] == "unidentifiable"
    )
    assert (
        out["unknown_candidate_arrival_games"],
        out["observed_unavailable_candidate_games"],
    ) == (1, 1)


def test_registration_clarification_preserves_cohort_and_is_predecision_only(tmp_path):
    st = init(tmp_path)
    previous = "7f1c2838b070774b2e76b1c3b2d34de8241334eafab792bc872f6a94b3f762eb"
    st.set("registration", previous)
    row = {"event": EVENT, "decision": D, "result": None}
    st.put(row)
    with pytest.raises(RuntimeError):
        recorder.register(st, D - 20)
    assert st.get("registration") == previous
    recorder.register(st, D - 100)
    assert st.get("started") == D - 600 and st.events() == [row]
    assert st.get("retirement_clarification")["previous"] == previous
    recorder.register(st, D + 10)
