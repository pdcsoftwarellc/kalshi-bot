"""Identify previously examined league fixtures without reading portfolio or sealed-trial outcomes."""

from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import re
import subprocess

from research.edge_search_120.a_catalog import ROOT, RESULT
from research.edge_search_120.a_source import save

PATTERN = rb"KX(?:EPL|LALIGA)[A-Z0-9]*-(26(?:AUG|SEP|OCT|NOV|DEC)[0-9]{2}[A-Z0-9]+)"
PAT = re.compile(PATTERN)
SNAP = ROOT / "data/raw/edge-169e1c8d/data"


def scan():
    roots = [
        (SNAP / "raw/cost-research-v1", "request"),
        (SNAP / "raw/web-ideas-2026-12-02", "request"),
        (SNAP / "raw/live-games", "recorder"),
        (SNAP / "paper", "paper"),
        (ROOT / "research/results", "analysis"),
    ]
    hits = defaultdict(lambda: defaultdict(set))
    checked = {}
    kinds = Counter()
    for root, category in roots:
        if not root.exists():
            continue
        exclude = [
            "!edge-search-120/**",
            "!**/edge-search-120/**",
            "!*injury*",
            "!*weather*",
            "!forecast*",
            "!injury-sources/**",
            "!**/injury-sources/**",
        ]
        if category == "paper":
            paths = [
                str(root / filename)
                for filename in (
                    "state.json",
                    "mentions.json",
                    "journal.jsonl",
                    "journal.json",
                )
                if (root / filename).exists()
            ]
        else:
            paths = [str(root)]
        args = ["rg", "--no-ignore", "-l", "--text"]
        for ex in exclude:
            args.extend(["-g", ex])
        args.extend([PATTERN.decode(), *paths])
        found = subprocess.run(args, capture_output=True, check=False)
        if found.returncode not in (0, 1):
            raise RuntimeError(found.stderr.decode())
        for line in found.stdout.decode().splitlines():
            from pathlib import Path

            path = Path(line)
            if "edge-search-120" in path.parts:
                continue
            data = path.read_bytes()
            status = category
            if status == "request":
                if b'"candlesticks"' in data or b'"trades"' in data:
                    status = "price_history"
                elif b'"markets"' in data or b'"events"' in data:
                    status = "catalogue"
                else:
                    status = "other_request"
            relative = "/".join(path.relative_to(root).parts)
            ref = category + "/" + relative
            checked[ref] = hashlib.sha256(data).hexdigest()
            for game in set(m.decode() for m in PAT.findall(data)):
                hits[game][status].add(ref)
            kinds[status] += 1
    result = {
        game: {kind: sorted(values) for kind, values in refs.items()}
        for game, refs in hits.items()
    }
    save(
        RESULT / "a_inventory" / "previously_seen.json.gz",
        {
            "fixtures": result,
            "file_hashes": checked,
            "categories": kinds,
            "scope": "Frozen 169e1c8d cost cost/web requests, live game recorder, paper state/mentions/journal, and committed/earlier research results. Single-market anonymous candles lack an identity; provenance does not prove no person saw a result.",
        },
    )
    print(
        "source hashes",
        len(checked),
        "recorded fixtures",
        len(result),
        "categories",
        dict(kinds),
        flush=True,
    )


if __name__ == "__main__":
    scan()
