"""Install an isolated, versioned read-only ERCOT user LaunchAgent; no existing trader is touched."""

from __future__ import annotations
import argparse, hashlib, json, os, plistlib, subprocess, sys
from pathlib import Path

if __package__:
    from .ercot_sources import DEFAULT
    from .nba_store import atomic
else:
    from ercot_sources import DEFAULT
    from nba_store import atomic

LABEL = "com.kalshibot.edge-forward-ercot"
SRC = Path(__file__).parent
FILES = (
    "ercot_recorder.py",
    "ercot_sources.py",
    "nba_store.py",
    "nba_rules.py",
    "ercot_protocol.md",
    "ercot_amendments.md",
    "nba_review.py",
)
RUNTIME = (
    Path.home() / "Library/Application Support/kalshi-bot/edge-forward-ercot/runtime"
)
PLIST = Path.home() / f"Library/LaunchAgents/{LABEL}.plist"


def install(data):
    target_digest = hashlib.sha256()
    for f in FILES:
        target_digest.update(f.encode() + b"\0" + (SRC / f).read_bytes())
    release = RUNTIME / target_digest.hexdigest()[:20]
    for f in FILES:
        dest = release / f
        payload = (SRC / f).read_bytes()
        if dest.exists() and dest.read_bytes() != payload:
            raise ValueError("installed immutable release mismatch")
        if not dest.exists():
            atomic(dest, payload)
    py = Path("/opt/homebrew/opt/python@3.12/bin/python3.12")
    if not py.exists():
        py = Path(sys.executable).resolve()
    data = Path(data).resolve()
    data.mkdir(parents=True, exist_ok=True)
    # Isolated Python (-I) does not add the script directory to sys.path. Supply the pinned module directory only.
    args = [
        str(py),
        "-I",
        "-u",
        "-c",
        "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('ercot_recorder',run_name='__main__')",
        str(release),
        "run",
        "--data-dir",
        str(data),
    ]
    spec = {
        "Label": LABEL,
        "ProgramArguments": args,
        "WorkingDirectory": str(release),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 15,
        "StandardOutPath": str(data / "launch.stdout.log"),
        "StandardErrorPath": str(data / "launch.stderr.log"),
        "ProcessType": "Background",
    }
    domain = "gui/" + str(os.getuid())
    full = domain + "/" + LABEL
    previous = plistlib.loads(PLIST.read_bytes()) if PLIST.exists() else None
    if previous and previous.get("Label") != LABEL:
        raise RuntimeError("unrelated existing plist")
    active = (
        subprocess.run(
            ["launchctl", "print", full],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )
    if active and previous == spec:
        print("already installed", full, release)
        return
    if active:
        if not previous or "edge-forward-ercot" not in previous.get(
            "WorkingDirectory", ""
        ):
            raise RuntimeError("unknown existing service with this label")
        subprocess.run(["launchctl", "bootout", full], check=True)
    atomic(PLIST, plistlib.dumps(spec))
    subprocess.run(["launchctl", "enable", full], check=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], check=True)
    print(
        json.dumps(
            {
                "label": LABEL,
                "runtime": str(release),
                "plist": str(PLIST),
                "data": str(data),
            }
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["install", "status"])
    p.add_argument("--data-dir", type=Path, default=DEFAULT)
    a = p.parse_args()
    if a.action == "install":
        install(a.data_dir)
    else:
        subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LABEL}"], check=True)
