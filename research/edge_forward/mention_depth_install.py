"""Install the isolated two-sided depth capture and read-only review jobs."""

import hashlib
import os
import plistlib
import shutil
import subprocess
from pathlib import Path

from research.edge_forward.mention_depth_capture import MAIN, OUT, RAW
from research.edge_forward.mentions_forward_install import functions
from research.edge_forward.mentions_forward_public import read, write

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = MAIN / "data/raw/edge-forward-mention-depth-runtime"
MIRROR = ROOT / "research/results/edge-forward/mention-depth"
CONFIG = [
    ("com.kalshibot.research-mention-depth-books", "mention_depth_capture", [], True),
    (
        "com.kalshibot.research-mention-depth-review",
        "mention_depth_review",
        ["run", "--mirror", str(MIRROR)],
        False,
    ),
]


def install():
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for sub in ["edge_forward", "edge_discovery"]:
        (RUNTIME / "research" / sub).mkdir(parents=True, exist_ok=True)
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    hashes = {}
    for name in [
        "mention_depth_capture",
        "mention_depth_review",
        "mentions_forward",
        "mentions_forward_public",
    ]:
        source = ROOT / "research/edge_forward" / (name + ".py")
        hashes[name] = digest(source)
        shutil.copy2(source, RUNTIME / "research/edge_forward" / source.name)
    # Exact original pure functions. No trading client enters the installed runtime.
    rules = (
        "from collections import defaultdict\nfrom decimal import Decimal, ROUND_CEILING\nfrom datetime import datetime\n"
        + functions("research/edge_discovery/inventory.py", ["dt"])
        + functions("research/edge_discovery/rules.py", ["fee", "flow"])
    )
    replay = (
        "from collections import Counter,defaultdict\nimport math\nimport numpy as np\nfrom statistics import NormalDist\n"
        + functions(
            "research/edge_discovery/replay.py", ["arm", "zero", "sum_arms", "describe"]
        )
    )
    for name, src in [("rules", rules), ("replay", replay)]:
        (RUNTIME / "research/edge_discovery" / (name + ".py")).write_text(src)
    freeze = read(MIRROR / "freeze.json")
    if (OUT / "freeze.json").exists() and read(OUT / "freeze.json") != freeze:
        raise ValueError("Existing depth freeze differs")
    protocol = ROOT / "research/edge_forward/mention_depth_protocol.md"
    assert digest(protocol) == freeze["protocol_sha256"]
    shutil.copy2(MIRROR / "freeze.json", OUT / "freeze.json")
    shutil.copy2(protocol, OUT / "protocol.md")
    jobs = {}
    for label, mod, more, continuous in CONFIG:
        plist = Path.home() / "Library/LaunchAgents" / (label + ".plist")
        target = f"gui/{os.getuid()}/{label}"
        pre = "capture" if continuous else "review"
        spec = {
            "Label": label,
            "ProgramArguments": [
                str(MAIN / ".venv/bin/python"),
                "-m",
                "research.edge_forward." + mod,
                *more,
            ],
            "WorkingDirectory": str(RUNTIME),
            "RunAtLoad": True,
            "ProcessType": "Background",
            "StandardOutPath": str(RAW / (pre + ".log")),
            "StandardErrorPath": str(RAW / (pre + "-errors.log")),
        }
        if continuous:
            spec.update(KeepAlive={"SuccessfulExit": False}, ThrottleInterval=15)
        else:
            spec["StartInterval"] = 900
        if plist.exists() and plistlib.loads(plist.read_bytes()) != spec:
            raise ValueError("Existing service specification differs")
        plist.write_bytes(plistlib.dumps(spec))
        subprocess.run(["plutil", "-lint", str(plist)], check=True)
        exists = (
            subprocess.run(
                ["launchctl", "print", target], capture_output=True, check=False
            ).returncode
            == 0
        )
        if not exists:
            subprocess.run(
                ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)], check=True
            )
        elif not continuous:
            subprocess.run(["launchctl", "kickstart", target], check=True)
        jobs[label] = {
            "plist": str(plist),
            "plist_sha256": digest(plist),
            "continuous": continuous,
            "interval_seconds": None if continuous else 900,
        }
    write(
        OUT / "deployment.json",
        {
            "runtime": str(RUNTIME),
            "source_hashes": hashes,
            "result_directory": str(OUT),
            "raw_directory": str(RAW),
            "jobs": jobs,
        },
    )
    shutil.copy2(OUT / "deployment.json", MIRROR / "deployment.json")


if __name__ == "__main__":
    install()
