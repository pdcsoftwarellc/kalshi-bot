"""Install the single December mortgage capture from pinned, GET-only research modules."""

import argparse
import hashlib
import json
import os
import plistlib
import subprocess
from pathlib import Path

from research.edge_forward.nba_store import atomic

MAIN = Path(__file__).resolve().parents[2]
LABEL = "com.kalshibot.research-mortgage-dec10"
FILES = (
    "research/next_edges/mortgage_week.py",
    "research/next_edges/mortgage_week_exchange.py",
    "research/next_edges/mortgage_week_sources.py",
    "research/next_edges/mortgage_week_review.py",
    "research/next_edges/mortgage_week_protocol.md",
    "research/next_edges/mortgage_survey_history.py",
    "research/edge_forward/nba_store.py",
    "research/edge_forward/nba_rules.py",
    "research/edge_forward/nba_review.py",
    "research/results/mortgage-survey-history/freddie-first-releases.json",
    "research/results/mortgage-survey-history/manifest.json",
)


def install(main):
    raw = main / "data/raw/mortgage-forward-dec10"
    out = main / "research/results/edge-forward/mortgage-dec10"
    if not (out / "registration.json").exists():
        raise ValueError("Register before installation")
    if (out / "terminal.json").exists():
        raise ValueError("Observation already ended")
    hashes = {f: hashlib.sha256((main / f).read_bytes()).hexdigest() for f in FILES}
    manifest = json.dumps(hashes, sort_keys=True, indent=2).encode() + b"\n"
    root = raw / "runtime" / hashlib.sha256(manifest).hexdigest()[:20]
    for f in FILES:
        target = root / f
        data = (main / f).read_bytes()
        if target.exists() and target.read_bytes() != data:
            raise ValueError("Hash collision in installed runtime")
        if not target.exists():
            atomic(target, data)
    atomic(root / "sources.json", manifest)
    py = main / ".venv/bin/python"
    # Ensure this immutable working directory alone supplies the local package.
    if not py.is_file():
        raise ValueError("Project environment required")
    args = [
        str(py),
        "-u",
        "-m",
        "research.next_edges.mortgage_week",
        "serve",
        "--raw",
        str(raw),
        "--out",
        str(out),
    ]
    spec = {
        "Label": LABEL,
        "ProgramArguments": args,
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 5,
        "EnvironmentVariables": {
            "KALSHI_MORTGAGE_WEEK_JOB": LABEL,
            "PYTHONNOUSERSITE": "1",
        },
        "StandardOutPath": str(raw / "worker.log"),
        "StandardErrorPath": str(raw / "worker-error.log"),
    }
    plist = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    previous = plistlib.loads(plist.read_bytes()) if plist.is_file() else None
    domain = f"gui/{os.getuid()}"
    name = domain + "/" + LABEL
    exists = (
        subprocess.run(
            ["/bin/launchctl", "print", name], capture_output=True, check=False
        ).returncode
        == 0
    )
    if previous != spec or not exists:
        if exists:
            if (
                not previous
                or previous.get("Label") != LABEL
                or not Path(previous["WorkingDirectory"]).is_relative_to(
                    raw / "runtime"
                )
            ):
                raise ValueError("Existing service with different ownership")
            subprocess.run(["/bin/launchctl", "bootout", name], check=True)
        atomic(plist, plistlib.dumps(spec))
        subprocess.run(["/bin/launchctl", "enable", name], check=True)
        subprocess.run(["/bin/launchctl", "bootstrap", domain, str(plist)], check=True)
    saved = {
        "label": LABEL,
        "runtime": str(root),
        "interpreter": str(py),
        "plist": str(plist),
        "source_sha256": hashes,
    }
    atomic(
        out / "installed.json",
        (json.dumps(saved, indent=2, sort_keys=True) + "\n").encode(),
    )
    return saved


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--main", type=Path, default=MAIN)
    print(json.dumps(install(p.parse_args().main.resolve()), sort_keys=True))
