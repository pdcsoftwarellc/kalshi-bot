from pathlib import Path
from types import SimpleNamespace

from research.next_edges import mortgage_week as recorder
from research.next_edges.test_mortgage_week_review import fixture


def fresh():
    return recorder.new_state(
        {"event": "KX30YMORTW-26DEC10", "prior": {"rate_percent": "7.21"}}
    )


def test_frozen_clocks_and_full_local_replay(tmp_path, monkeypatch):
    state = fresh()
    values = fixture()
    values["mba"]["received"] = recorder.D - 3599.75
    values["settled_market"] = {
        "received": recorder.R + 1,
        "market": values["settled_market"],
    }
    now = [recorder.D - 3600]
    monkeypatch.setattr(recorder.time, "time", lambda: now[0])

    def child(argv, **kwargs):
        kind = argv[argv.index("--kind") + 1]
        assert kwargs["timeout"] > 0
        recorder.write(Path(argv[-1]), {"result": values[kind]})
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(recorder.subprocess, "run", child)
    for stamp, expected in (
        (recorder.D - 3600, "mba"),
        (recorder.D - 2, "selection"),
        (recorder.D, "decision_book"),
        (recorder.A, "arrival_book"),
        (recorder.R, "freddie"),
        (recorder.R + 1, "settled_market"),
    ):
        now[0] = stamp
        kind, due = recorder.planned(state, stamp)
        assert kind == expected and due == stamp
        recorder.execute(tmp_path / "out", tmp_path / "raw", state, kind)
        assert state["stages"][kind]["status"] == "observed"
    assert recorder.planned(state, now[0]) == (None, None)
    out = tmp_path / "out"
    assert recorder.publish(out, state, now[0], None, None)
    terminal = recorder.read(out / "terminal.json")
    assert terminal["review"]["paired_net_improvement_cents"] == -91.04
    assert terminal["status"]["book_windows_closed"]

    def unexpected_registration(*args):
        raise AssertionError("A finished observation must stay frozen")

    monkeypatch.setattr(recorder, "register", unexpected_registration)
    recorder.serve(out, tmp_path / "raw", once=True)
    assert terminal == recorder.read(out / "terminal.json")


def test_missing_mba_does_not_cancel_books_and_late_start_cannot_reselect():
    state = fresh()
    assert recorder.accept(state, "selection", fixture()["selection"])
    assert recorder.planned(state, recorder.D) == ("decision_book", recorder.D)
    assert state["stages"]["mba"]["status"] == "missing"
    assert recorder.planned(state, recorder.A) == ("arrival_book", recorder.A)
    assert state["stages"]["decision_book"]["status"] == "missing"
    late = fresh()
    assert recorder.planned(late, recorder.A + 20) == (None, recorder.R)
    assert all(
        late["stages"][kind]["status"] == "missing"
        for kind in (*recorder.BOOKS, "selection", "mba")
    )
    assert recorder.planned(late, recorder.END) == (None, None)
    assert len(late["stages"]) == len(recorder.STAGES)


def test_restart_preserves_the_timed_response_and_cannot_requery_a_missed_read(
    tmp_path,
):
    state = fresh()
    assert recorder.accept(state, "selection", fixture()["selection"])
    for kind in (*sorted(recorder.BOOKS), "mba"):
        state["attempts"][kind] = [{"file": kind + "-1.json", "status": "started"}]
    recorder.write(
        tmp_path / "attempts/decision_book-1.json",
        {"result": fixture()["decision_book"]},
    )
    pinned = (
        tmp_path / "study/mortgage-week-sources/2026-12-09/mba/first-observation.json"
    )
    recorder.write(pinned, fixture()["mba"])
    recorder.recover(state, tmp_path)
    assert state["stages"]["arrival_book"]["status"] == "missing"
    assert state["attempts"]["decision_book"][0]["status"] == "receipt recovered"
    assert state["attempts"]["mba"][0]["status"] == "raw receipt recovered"
    assert recorder.planned(state, recorder.A) == (None, recorder.R)


def test_single_transport_retry_and_time_boundary(tmp_path, monkeypatch):
    state = fresh()
    assert recorder.accept(state, "selection", fixture()["selection"])
    monkeypatch.setattr(recorder.time, "time", lambda: recorder.D + 0.5)

    def transport(argv, **kwargs):
        recorder.write(
            Path(argv[-1]),
            {
                "result": {
                    "received": recorder.D + 0.55,
                    "sent": recorder.D + 0.5,
                    "book_status": "transport_error",
                }
            },
        )
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(recorder.subprocess, "run", transport)
    recorder.execute(tmp_path / "out", tmp_path / "raw", state, "decision_book")
    assert "decision_book" not in state["stages"]
    recorder.execute(tmp_path / "out", tmp_path / "raw", state, "decision_book")
    assert state["stages"]["decision_book"]["status"] == "missing"
    assert len(state["attempts"]["decision_book"]) == 2
    empty = {"sent": recorder.A, "received": recorder.A + 10, "book_status": "empty"}
    assert not recorder.accept(
        state, "arrival_book", empty | {"received": recorder.A + 10.00001}
    )
    assert recorder.accept(state, "arrival_book", empty)
    assert state["arrival_book"]["book_status"] == "empty"
