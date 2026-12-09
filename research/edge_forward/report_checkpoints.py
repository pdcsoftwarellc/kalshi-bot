"""Publish read-only study progress and notify this Mac at each checkpoint."""

import argparse
import fcntl
import json
import os
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

LABEL = "com.kalshibot.research-edge-checkpoints"
FINAL_ALERTS = {"nba-final", "mentions-final", "mention-depth-final", "ercot-final"}


def write_atomic(path, contents):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(contents)
    os.replace(tmp.name, path)


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def sample_accepted_orders(main):
    folder = main / "research/results/edge-forward/mention-accepted-followthrough"
    if (
        not (folder / "registered.json").is_file()
        or (folder / "terminal.json").is_file()
    ):
        return None
    try:
        run = subprocess.run(
            [
                str(main / ".venv/bin/python"),
                "-m",
                "research.edge_forward.mention_accepted_followthrough",
                "sample",
            ],
            cwd=main,
            check=False,
            timeout=150,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "The hourly collection did not finish. The next hourly run will retry."
    if run.returncode:
        return f"The hourly collection exited with code {run.returncode}. The next hourly run will retry."
    return None


def report(main, *, notify=False, accepted_error=None):
    out = main / "research/results/edge-forward"
    out.mkdir(parents=True, exist_ok=True)
    state_dir = main / "data/raw/edge-forward-report"
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / "report.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        npath = main / "data/raw/edge-forward-nba-v1/status.json"
        mpath = out / "mentions-forward/status.json"
        nba, mentions = read(npath), read(mpath)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        lines = ["# Kalshi forward study", f"Checked {now}."]
        execution_review = out / "dec8-execution-review.md"
        if execution_review.is_file():
            lines.append(
                f"[December 8 execution and market-data review]({execution_review})"
            )
        followup = out / "dec8-followup.md"
        if followup.is_file():
            lines.append(f"[December 8 decisions and evidence]({followup})")
        historical = (
            main
            / "data/processed/edge-forward-mentions-169e1c8d/mentions-accounting"
            / "research/results/edge-forward/mentions-audit"
        )
        if (historical / "summary.json").is_file():
            portfolio = read(historical / "summary.json")["portfolio"]
            lines += [
                "## Historical mention accounting",
                (
                    f"On {portfolio['comparable']} completed paper orders, the original ledger earned "
                    f"{float(portfolio['saved_all_known_sum_cents']):+.0f}¢ and the corrected ledger earned "
                    f"{float(portfolio['whole_all_known_sum_cents']):+.0f}¢. "
                    f"[Audit]({historical / 'report.md'}) · [Order ledger]({historical / 'order-ledger.csv'})"
                ),
            ]
        lines += ["## NBA player-points ladder"]
        alerts = {}
        required_alerts = FINAL_ALERTS
        if nba:
            lines.append(
                f"{nba['priceable_games']} of {nba['target_games']} priceable games across "
                f"{nba['fixture_dates']} of at least {nba['target_dates']} fixture dates. "
                f"The recorder last checked in at {nba['last_heartbeat_utc']}."
            )
            lines.append(
                f"{nba['selected_games']} games selected, {nba['matched_control_games']} with controls, "
                f"and {nba['candidate_direct_ask_observations']} candidates with an executable one-contract ask. "
                f"{nba['pending_arrivals']} arrival checks and {nba['pending_settlements']} settlements pending. "
                f"Next scheduled decision is {nba.get('next_decision_utc') or 'unavailable'}."
            )
            lines.append(f"[Recorder status and counts]({npath})")
            if nba["collection_complete"] and (npath.parent / "review.md").is_file():
                alerts["nba-final"] = (
                    f"NBA review complete. {nba['candidate_direct_ask_observations']} executable "
                    f"candidates in {nba['priceable_games']} priceable games."
                )
                lines.append(
                    f"[NBA decision and paired results]({npath.parent / 'review.md'})"
                )
            elif nba["checkpoint_reached"]:
                alerts["nba-enrolled"] = (
                    "NBA enrollment complete. The remaining contracts are being graded."
                )
        else:
            lines.append("Awaiting the first recorder status.")
        lines.extend(["", "## Non-sports mentions", ""])
        if mentions:
            lines.append(
                f"{mentions['complete_paired_events']} of 30 new event pairs complete. "
                f"{mentions['registered_events']} registered events, "
                f"{mentions['candidate_supported_fills']} supported candidate fills. "
                f"The latest collection was {mentions['observed_at']}."
            )
            lines.append(
                f"Collector health is {mentions['health']}. [Coverage and status]({mpath})"
            )
            if mentions["milestone_reached"]:
                review = mpath.parent / "review-30.md"
                if review.is_file():
                    alerts["mentions-final"] = (
                        "The 30-event mentions review and paired results are ready."
                    )
                    lines.append(f"[30-event review]({review})")
        else:
            lines.append("Awaiting the first mentions status.")
        depth_path = out / "mention-depth/status.json"
        depth = read(depth_path)
        lines.append("## Displayed depth on paired mention orders")
        economics = out / "mention-inventory-economics/report.md"
        if economics.is_file():
            lines.append(
                f"[Historical spread and unmatched-inventory results]({economics})"
            )
        if depth:
            lines.append(
                f"{depth['registered_events']} of the first 30 events registered, "
                f"{depth['completed_market_windows']} with closed windows, "
                f"{depth['complete_paired_events']} with complete paired data. "
                f"{depth['matched_preplacement_books']} eligible terms have a matching pre-entry book "
                f"and {depth['missing_preplacement_books']} are missing one. "
                f"Collector health is {depth['health']} as of {depth['observed_at']}. "
                f"[Coverage and status]({depth_path})"
            )
            review_name = depth.get("review_path")
            if depth["milestone_reached"] and review_name:
                review = depth_path.parent / review_name
                if review.is_file():
                    alerts["mention-depth-final"] = (
                        "The first 30 paired-depth mention events have finished their observation window."
                    )
                    lines.append(f"[Paired-depth review]({review})")
        else:
            lines.append("Awaiting the first direct-book collector status.")
        ercot_path = out / "ercot/status.json"
        ercot = read(ercot_path)
        lines.append("## Texas grid demand")
        historical_grid = out / "ercot-settlements/report.md"
        if historical_grid.is_file():
            lines.append(f"[Historical check of 608 strike payouts]({historical_grid})")
        if ercot:
            lines.append(
                f"{ercot['completed_days']} of {ercot['target_days']} operating days complete, "
                f"{ercot['source_paired_days']} with both source editions, "
                f"{ercot['selected_days']} with a selected strike and {ercot['executable_days']} "
                f"with a qualifying one-contract offer. {ercot['missing_days']} days missing data. "
                f"The collector last checked in at {ercot['last_heartbeat_utc']}. "
                f"[Coverage and status]({ercot_path})"
            )
            if ercot.get("next_collection_utc"):
                lines.append(
                    f"The next scheduled check is {ercot['next_collection_utc']} "
                    f"({ercot.get('next_collection_kind') or 'collection'})."
                )
            ercot_review = ercot_path.parent / "review.md"
            if ercot["collection_complete"] and ercot_review.is_file():
                alerts["ercot-final"] = (
                    "The 30-operating-day Texas grid demand review is ready."
                )
                lines.append(f"[Texas grid demand review]({ercot_review})")
        else:
            lines.append("Awaiting the first operating-day collector status.")
        accepted = out / "mention-accepted-followthrough"
        if (accepted / "registered.json").is_file():
            required_alerts = FINAL_ALERTS | {"accepted-final"}
            lines.append("## Settlement follow-through for earlier accepted NO orders")
            state = read(accepted / "status.json")
            if state:
                lines.append(
                    f"{state['completed_terms']} of {state['target_terms']} terms and "
                    f"{state['completed_events']} of {state['target_events']} events complete. "
                    f"Last checked {state['as_of']}. [Coverage and status]({accepted / 'status.json'})"
                )
            if accepted_error:
                lines.append(accepted_error)
            if (accepted / "terminal.json").is_file() and (
                accepted / "report.md"
            ).is_file():
                alerts["accepted-final"] = (
                    "The remaining earlier accepted mention orders have reached their final review."
                )
                lines.append(
                    f"[Execution and unresolved orders]({accepted / 'report.md'})"
                )
        mortgage = out / "mortgage-dec10"
        if (mortgage / "registration.json").exists():
            required_alerts = required_alerts | {"mortgage-dec10-final"}
            lines.append("## December 10 mortgage release")
            m = read(mortgage / "status.json")
            lines.append(
                "Wednesday's December 9 direct-book reads are at 9:00 and 9:01 a.m. Central. "
                "Freddie Mac's scheduled release is Thursday at 11:00 a.m. Central. "
                f"[Observation and result]({mortgage / 'report.md'})"
            )
            if m.get("book_windows_closed"):
                alerts["mortgage-dec10-books"] = (
                    "December 9 mortgage quote windows have closed. The coverage report is ready."
                )
            if m.get("terminal") and (mortgage / "terminal.json").exists():
                alerts["mortgage-dec10-final"] = (
                    "The December 10 mortgage observation has reached its final review."
                )
        if alerts:
            lines.extend(["", "## Reached checkpoints", ""] + list(alerts.values()))
        write_atomic(
            out / "progress.md", "\n\n".join(line for line in lines if line) + "\n"
        )
        delivered_path = state_dir / "notified.json"
        delivered = read(delivered_path)
        if notify:
            for key, message in alerts.items():
                if key in delivered:
                    continue
                subprocess.run(
                    [
                        "/usr/bin/osascript",
                        "-e",
                        "on run argv",
                        "-e",
                        'display notification (item 1 of argv) with title "Kalshi research checkpoint"',
                        "-e",
                        "end run",
                        message
                        + " Details in kalshi-bot/research/results/edge-forward/progress.md.",
                    ],
                    check=True,
                    timeout=20,
                )
                delivered[key] = now
                write_atomic(delivered_path, json.dumps(delivered, indent=2) + "\n")
            if (
                required_alerts <= delivered.keys()
                and os.getenv("EDGE_CHECKPOINT_JOB") == LABEL
            ):
                service = f"gui/{os.getuid()}/{LABEL}"
                subprocess.run(["/bin/launchctl", "disable", service], check=True)
                subprocess.Popen(
                    ["/bin/launchctl", "bootout", service], start_new_session=True
                )
        return out / "progress.md"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--main",
        type=Path,
        required=True,
        help="main checkout holding the live research data",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="request a local macOS notification once per milestone",
    )
    args = parser.parse_args()
    main = args.main.resolve()
    error = (
        sample_accepted_orders(main)
        if args.notify and os.getenv("EDGE_CHECKPOINT_JOB") == LABEL
        else None
    )
    print(report(main, notify=args.notify, accepted_error=error))
