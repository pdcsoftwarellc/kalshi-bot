import json

from research.edge_forward import report_checkpoints as publisher


def test_report_publishes_each_finished_checkpoint_once(tmp_path, monkeypatch):
    nba = tmp_path / "data/raw/edge-forward-nba-v1"
    mentions = tmp_path / "research/results/edge-forward/mentions-forward"
    nba.mkdir(parents=True)
    mentions.mkdir(parents=True)
    sent = []
    monkeypatch.delenv("EDGE_CHECKPOINT_JOB", raising=False)
    monkeypatch.setattr(
        publisher.subprocess, "run", lambda argv, **kwargs: sent.append(argv[-1])
    )
    n = {
        "priceable_games": 30,
        "target_games": 30,
        "fixture_dates": 11,
        "target_dates": 10,
        "last_heartbeat_utc": "now",
        "selected_games": 1,
        "matched_control_games": 1,
        "candidate_direct_ask_observations": 1,
        "pending_arrivals": 0,
        "pending_settlements": 1,
        "next_decision_utc": None,
        "checkpoint_reached": True,
        "collection_complete": False,
    }
    m = {
        "complete_paired_events": 29,
        "registered_events": 35,
        "candidate_supported_fills": 8,
        "observed_at": "now",
        "health": "ok",
        "milestone_reached": False,
    }
    (nba / "status.json").write_text(json.dumps(n))
    (mentions / "status.json").write_text(json.dumps(m))
    publisher.report(tmp_path, notify=True)
    publisher.report(tmp_path, notify=True)
    assert len(sent) == 1 and "enrollment complete" in sent[0]
    (mentions / "status.json").write_text(
        json.dumps(m | {"milestone_reached": True, "complete_paired_events": 30})
    )
    (nba / "status.json").write_text(
        json.dumps(n | {"collection_complete": True, "pending_settlements": 0})
    )
    # Receipts can appear separately from their human-readable review during a restart.
    publisher.report(tmp_path, notify=True)
    assert len(sent) == 1
    for file in (nba / "review.md", mentions / "review-30.md"):
        file.write_text("settled")
    output = publisher.report(tmp_path, notify=True)
    publisher.report(tmp_path, notify=True)
    assert len(sent) == 3 and all(
        label in output.read_text() for label in ("review-30.md", "NBA decision")
    )
    depth = mentions.parent / "mention-depth"
    depth.mkdir()
    (depth / "status.json").write_text(
        json.dumps(
            {
                "registered_events": 30,
                "completed_market_windows": 30,
                "complete_paired_events": 18,
                "matched_preplacement_books": 130,
                "missing_preplacement_books": 20,
                "health": "ok",
                "observed_at": "now",
                "milestone_reached": True,
                "review_path": "review-30.md",
            }
        )
    )
    ercot = mentions.parent / "ercot"
    ercot.mkdir()
    (ercot / "status.json").write_text(
        json.dumps(
            {
                "completed_days": 30,
                "target_days": 30,
                "source_paired_days": 29,
                "selected_days": 27,
                "executable_days": 0,
                "missing_days": 1,
                "last_heartbeat_utc": "now",
                "collection_complete": True,
            }
        )
    )
    monkeypatch.setenv("EDGE_CHECKPOINT_JOB", publisher.LABEL)
    stopped = []
    monkeypatch.setattr(
        publisher.subprocess, "Popen", lambda args, **kwargs: stopped.append(args)
    )
    publisher.report(tmp_path, notify=True)
    assert len(sent) == 3 and not stopped
    (depth / "review-30.md").write_text("complete")
    publisher.report(tmp_path, notify=True)
    assert len(sent) == 4 and not stopped
    (ercot / "review.md").write_text("complete")
    publisher.report(tmp_path, notify=True)
    assert len(sent) == 6 and stopped[0][1] == "bootout"
    assert "18 with complete paired data" in output.read_text()
    assert "0 with a qualifying one-contract offer" in output.read_text()


def test_accepted_followthrough_hook_is_bounded(tmp_path, monkeypatch):
    from types import SimpleNamespace

    folder = tmp_path / "research/results/edge-forward/mention-accepted-followthrough"
    folder.mkdir(parents=True)
    calls = []

    def sample(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(publisher.subprocess, "run", sample)
    assert publisher.sample_accepted_orders(tmp_path) is None
    (folder / "registered.json").write_text("{}")
    error = publisher.sample_accepted_orders(tmp_path)
    assert "exited with code 1" in error
    assert calls[0][0][1:] == [
        "-m",
        "research.edge_forward.mention_accepted_followthrough",
        "sample",
    ]
    assert calls[0][1]["timeout"] == 150
    (folder / "terminal.json").write_text("{}")
    assert publisher.sample_accepted_orders(tmp_path) is None
    assert len(calls) == 1
    (folder / "report.md").write_text("terminal")
    output = publisher.report(tmp_path, accepted_error=error)
    assert "Execution and unresolved orders" in output.read_text()


def test_mortgage_book_and_terminal_alerts_match_durable_receipts(
    tmp_path, monkeypatch
):
    folder = tmp_path / "research/results/edge-forward/mortgage-dec10"
    folder.mkdir(parents=True)
    (folder / "registration.json").write_text("{}")
    calls = []
    monkeypatch.delenv("EDGE_CHECKPOINT_JOB", raising=False)
    monkeypatch.setattr(
        publisher.subprocess, "run", lambda args, **kwargs: calls.append(args[-1])
    )
    index = publisher.report(tmp_path, notify=True)
    assert str(folder / "report.md") in index.read_text() and not calls
    (folder / "status.json").write_text(
        json.dumps({"book_windows_closed": True, "terminal": False})
    )
    publisher.report(tmp_path, notify=True)
    publisher.report(tmp_path, notify=True)
    assert len(calls) == 1 and "quote windows" in calls[0]
    (folder / "status.json").write_text(
        json.dumps({"book_windows_closed": True, "terminal": True})
    )
    publisher.report(tmp_path, notify=True)
    assert len(calls) == 1
    (folder / "terminal.json").write_text("{}")
    publisher.report(tmp_path, notify=True)
    publisher.report(tmp_path, notify=True)
    assert len(calls) == 2 and "final review" in calls[1]
