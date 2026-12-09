"""Rebuild this research report's score files from local, pinned source extracts."""

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/edge-search-120"
STAGES = [
    ("a_replay", ()),
    ("a_verify", ()),
    ("a_calibration_report", ("--final",)),
    ("b_replay", ()),
    ("b_earlier_development", ("replay",)),
    ("c_replay", ("both",)),
    ("d_replay", ()),
    ("d_crosscheck", ()),
    ("e_replay", ()),
    ("e_timing_bound", ()),
    ("execution_audit", ()),
    ("order_clock", ()),
    ("execution_economics", ()),
    ("b_external_audit", ()),
    ("original_extension", ()),
    ("original_mentions", ()),
    ("original_closeout", ()),
    ("mention_spread_audit", ()),
    ("mention_paper_quantity", ()),
    ("mention_spread_exit", ()),
    ("mention_spread_audit_verify", ()),
    ("mention_live_execution", ("score",)),
    ("c_depth_calibration", ("score",)),
    ("c_signal_calibration", ("score",)),
    ("depth_calibration_replay", ()),
    ("live_depth_replay", ()),
    ("f_replay", ()),
    ("f_history_replay", ()),
    ("f_history_verify", ()),
    ("depth_sensitivity", ()),
    ("wcbb_execution_score", ()),
    ("wcbb_execution_verify", ()),
    ("c_markout", ()),
    ("c_ercot_live", ("score",)),
    ("c_ercot_revision", ("score",)),
    ("ranking", ()),
    ("manifest", ()),
    ("report", ()),
]


def verify():
    mismatches = []
    for directory in (OUT, OUT.parent / "edge-discovery-2026-12-07"):
        for line in (directory / "SHA256SUMS").read_text().splitlines():
            expected, rel = line.split("  ", 1)
            path = directory / rel
            actual = (
                hashlib.sha256(path.read_bytes()).hexdigest()
                if path.is_file()
                else None
            )
            if expected != actual:
                mismatches.append(f"{directory.name}/{rel}")
    if mismatches:
        raise SystemExit("Checksum mismatch: " + ", ".join(mismatches))
    from research.edge_search_120.seal import verify_sources

    verify_sources()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--verify",
        action="store_true",
        help="verify published artifacts and source hashes before and after replay",
    )
    p.add_argument(
        "--verbose",
        action="store_true",
        help="show each individual replay's detailed output",
    )
    args = p.parse_args()
    if args.verify:
        verify()
    stages = [("research.edge_discovery.replay", ())] + [
        ("research.edge_search_120." + name, args_) for name, args_ in STAGES
    ]
    for module, extra in stages:
        result = subprocess.run(
            [sys.executable, "-m", module, *extra],
            cwd=ROOT,
            text=True,
            check=False,
            stdout=None if args.verbose else subprocess.PIPE,
            stderr=None if args.verbose else subprocess.STDOUT,
        )
        if result.returncode and result.stdout:
            print(result.stdout, file=sys.stderr)
        result.check_returncode()
    if args.verify:
        verify()
        print("All published artifact and source checksums match.")
    print(f"Rebuilt {len(stages)} study stages. Results in {OUT}")


if __name__ == "__main__":
    main()
