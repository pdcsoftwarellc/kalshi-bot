"""Install the isolated login LaunchAgent and a pinned runtime for the forward mentions monitor."""

import argparse
import ast
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
from pathlib import Path

from research.edge_forward.mentions_forward_public import read, write

ROOT = Path(__file__).resolve().parents[2]
MAIN = Path("/Users/hyperionpett/code/kalshi-bot")
OUT = MAIN / "research/results/edge-forward/mentions-forward"
MIRROR = ROOT / "research/results/edge-forward/mentions-forward"
LABEL = "com.kalshibot.research-mentions-forward"
RUNTIME = MAIN / "data/raw/edge-forward-mentions-runtime"
RAW = MAIN / "data/raw/edge-forward-mentions"
WORKER = MAIN / ".venv/bin/python"
FREEZE = ROOT / "research/results/edge-forward/mentions-forward/freeze.json"


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def functions(filename, names):
    path = ROOT / filename
    source = path.read_text()
    tree = ast.parse(source)
    selected = {
        n.name: ast.get_source_segment(source, n)
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name in names
    }
    return "\n\n\n".join(selected[name] for name in names) + "\n"


def install():
    OUT.mkdir(parents=True, exist_ok=True)
    RAW.mkdir(parents=True, exist_ok=True)
    for sub in ("edge_discovery", "edge_forward"):
        (RUNTIME / "research" / sub).mkdir(parents=True, exist_ok=True)
    for name in ("mentions_forward.py", "mentions_forward_public.py"):
        shutil.copy2(
            ROOT / "research/edge_forward" / name,
            RUNTIME / "research/edge_forward" / name,
        )
    # The exact original pure functions run without importing historic applications or trading clients.
    rules = (
        "from collections import defaultdict\nfrom datetime import datetime\nfrom decimal import Decimal, ROUND_CEILING\n\n"
        + functions("research/edge_discovery/inventory.py", ["dt"])
        + "\n"
        + functions("research/edge_discovery/rules.py", ["fee", "flow"])
    )
    replay = (
        "import math\nfrom collections import Counter,defaultdict\nfrom statistics import NormalDist\nimport numpy as np\n\n"
        + functions(
            "research/edge_discovery/replay.py", ["arm", "zero", "sum_arms", "describe"]
        )
    )
    (RUNTIME / "research/edge_discovery/rules.py").write_text(rules)
    (RUNTIME / "research/edge_discovery/replay.py").write_text(replay)
    if (OUT / "freeze.json").exists() and read(OUT / "freeze.json") != read(FREEZE):
        raise RuntimeError("Installed freeze differs; preserve completed enrollment")
    if (
        digest(ROOT / "research/edge_forward/mentions_forward_protocol.md")
        != read(FREEZE)["protocol_sha256"]
    ):
        raise ValueError("Protocol hash differs from frozen enrollment")
    shutil.copy2(FREEZE, OUT / "freeze.json")
    shutil.copy2(
        ROOT / "research/edge_forward/mentions_forward_protocol.md", OUT / "protocol.md"
    )
    if (MIRROR / "baseline-placement-keys.json.gz").exists():
        shutil.copy2(
            MIRROR / "baseline-placement-keys.json.gz",
            OUT / "baseline-placement-keys.json.gz",
        )
    manifest = {
        "label": LABEL,
        "source_hashes": {
            str(p.relative_to(ROOT)): digest(p)
            for p in (
                ROOT / "research/edge_forward/mentions_forward.py",
                ROOT / "research/edge_forward/mentions_forward_public.py",
                ROOT / "research/edge_discovery/inventory.py",
                ROOT / "research/edge_discovery/replay.py",
                ROOT / "research/edge_discovery/rules.py",
            )
        },
        "runtime_hashes": {
            str(p.relative_to(RUNTIME)): digest(p)
            for p in (RUNTIME / "research").rglob("*.py")
        },
        "interval_seconds": 900,
        "runtime": str(RUNTIME),
        "canonical_results": str(OUT),
    }
    plist = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    plist.parent.mkdir(exist_ok=True, parents=True)
    spec = {
        "Label": LABEL,
        "WorkingDirectory": str(RUNTIME),
        "ProgramArguments": [
            str(WORKER),
            "-m",
            "research.edge_forward.mentions_forward",
            "run",
            "--out",
            str(OUT),
            "--raw",
            str(RAW),
            "--mirror",
            str(MIRROR),
        ],
        "RunAtLoad": True,
        "StartInterval": 900,
        "ProcessType": "Background",
        "StandardOutPath": str(RAW / "monitor.log"),
        "StandardErrorPath": str(RAW / "errors.log"),
    }
    plist_bytes = plistlib.dumps(spec)
    target = f"gui/{os.getuid()}/{LABEL}"
    exists = (
        subprocess.run(
            ["launchctl", "print", target], check=False, capture_output=True
        ).returncode
        == 0
    )
    if exists and (not plist.exists() or plist.read_bytes() != plist_bytes):
        raise RuntimeError("Existing research agent has a different specification")
    plist.write_bytes(plist_bytes)
    subprocess.run(["plutil", "-lint", str(plist)], check=True)
    if not exists:
        subprocess.run(
            ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)], check=True
        )
    else:
        subprocess.run(["launchctl", "kickstart", target], check=True)
    manifest.update(plist=str(plist), plist_sha256=digest(plist), launchd_target=target)
    write(OUT / "deployment.json", manifest)
    write(MIRROR / "deployment.json", manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    install()
