"""Check known earlier crypto-study windows and retained snapshot ticker evidence."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path

from research.edge_search_120.c1_backfill import CUT, iso
from research.edge_search_120.c_public import ROOT, dump, load

SNAP = "169e1c8db167fb7114aba203e3b16e5b1bebaedd8d513d512298265482c65ab0"
SNAPROOT = ROOT / "data/raw/edge-169e1c8d"
OUT = ROOT / "research/results/edge-search-120/c_inventory"
TERMS = "KXBTCD-|KXBTC15M-|KXETH15M-"


def release(repo):
    raw = subprocess.run(
        [
            "restic",
            "--repo",
            str(repo),
            "--insecure-no-password",
            "--no-lock",
            "ls",
            "--json",
            SNAP,
        ],
        check=True,
        capture_output=True,
    ).stdout
    data = [json.loads(line) for line in raw.splitlines()]
    files = sorted(x["path"] for x in data if x.get("type") == "file")
    crypto = [
        p
        for p in files
        if any(
            w in p.lower()
            for w in (
                "crypto",
                "short-dated",
                "short_dated",
                "btc15",
                "eth15",
                "kxbtcd",
                "bitcoin",
                "ether",
            )
        )
    ]
    mentions = Counter()
    found = []
    for dir in [SNAPROOT / "data/raw/cost-research-v1", SNAPROOT / "data/paper"]:
        probe = subprocess.run(
            [
                "rg",
                "--no-ignore",
                "--files-with-matches",
                "--max-count",
                "1",
                TERMS,
                str(dir),
            ],
            capture_output=True,
            check=False,
        )
        assert probe.returncode in (0, 1)
        names = probe.stdout.decode().splitlines()
        found.extend(names)
        mentions[str(dir.relative_to(SNAPROOT))] = len(names)
    cache = SNAPROOT / "data/raw/cost-research-v1"
    restore = sorted(f.name for f in cache.glob("*.json"))
    listed = sorted(
        Path(p).name for p in files if p.startswith("/data/raw/cost-research-v1/")
    )
    assert restore == listed
    past = {
        "short_dated.py": {
            "latest_named_date": "2026-11-19",
            "exclusive_close": "2026-11-19T00:00:00+00:00",
            "source": "research/short_dated.py:445",
        },
        "crypto_pocket.py": {
            "later_bound_exclusive": "2026-11-19T21:00:00+00:00",
            "source": "research/crypto_pocket.py:463",
            "last_commit": "f28d929",
            "commit_utc": "2026-11-20T02:27:22+00:00",
        },
        "crypto_forward.py": {
            "source": "research/crypto_forward.py",
            "unbounded_live_recorder": True,
            "retained_data_files": 0,
        },
    }
    summary = {}
    for name, roles in [("c1", ["quarter", "lower", "higher"]), ("c2", ["btc", "eth"])]:
        u = load(ROOT / f"research/results/edge-search-120/{name}/markets.json.gz")
        selected = [r for r in u.values() if r["close"] >= CUT]
        tickers = sorted(
            {r[k]["ticker"] for r in selected if r["eligible"] for k in roles}
        )
        ids = sorted(
            {r[k]["event_ticker"] for r in selected if r["eligible"] for k in roles}
        )
        summary[name] = {
            "from": iso(min(r["close"] for r in selected)),
            "through": iso(max(r["close"] for r in selected)),
            "dates": len({iso(r["close"])[:10] for r in selected}),
            "scheduled_slots": len(selected),
            "matched_slots": sum(r["eligible"] for r in selected),
            "unique_tickers": len(tickers),
            "distinct_series_event_ids": len(ids),
            "target_tickers": tickers,
            "target_event_ids": ids,
        }
    dump(OUT / "holdout_id_inventory.json.gz", summary)
    report = {
        "snapshot": SNAP,
        "file_count": len(files),
        "retained_named_crypto_paths": crypto,
        "snapshot_filename_sha256": hashlib.sha256(
            ("\n".join(files) + "\n").encode()
        ).hexdigest(),
        "restored_cost_cache_files": len(restore),
        "matching_raw_or_account_files": mentions,
        "matches": found,
        "past": past,
        "holdout": {
            name: {
                k: v
                for k, v in g.items()
                if k not in ("target_tickers", "target_event_ids")
            }
            for name, g in summary.items()
        },
        "documented_repeat_event_ids": 0 if not found else None,
        "interpretation": "No documented overlap with retained crypto studies. Removed files and unpreserved live recording or analyst exposure cannot be ruled out.",
    }
    dump(OUT / "holdout_provenance.json", report)
    print(report["holdout"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--repo", type=Path, default=Path("/Volumes/Extreme Pro/KalshiBackup")
    )
    args = p.parse_args()
    release(args.repo)
