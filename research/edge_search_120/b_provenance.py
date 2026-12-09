"""Check eligible weather identifiers in historical public-research material, using IDs only."""

import gzip
import sqlite3
import subprocess
from collections import Counter

from research.edge_discovery.inventory import ROOT, SNAP
from research.edge_search_120.b_common import (
    CACHE,
    OUT,
    PREFIX,
    SERIES,
    days,
    dump,
    event,
    sha,
)


def run():
    universe = {event(s, d) for s in SERIES for d in days()}
    identifiers = {}
    files = Counter()

    def scan(group, name, blob):
        files[group] += 1
        ids = {m.group().decode() for m in PREFIX.finditer(blob)} & universe
        if ids:
            identifiers[group + "/" + name] = sorted(ids)

    for p in sorted((SNAP / "raw/web-ideas-2026-12-02").glob("*")):
        if p.is_file():
            raw = p.read_bytes()
            scan(
                "owned web-ideas",
                p.name,
                gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw,
            )
    rev = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    names = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", rev, "research/results"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    for n in names:
        if any(
            k in n.lower() for k in ("trial", "forecast", "injury", "edge-search-120")
        ):
            continue
        b = subprocess.check_output(["git", "show", rev + ":" + n], cwd=ROOT)
        scan("tracked results", n, gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)
    p = CACHE / "owned/data/.backup-sqlite/trading.db"
    sql = {}
    if p.exists():
        with sqlite3.connect(
            p.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
        ) as c:
            for (t,) in c.execute("select name from sqlite_master where type='table'"):
                if "ticker" not in {
                    r[1] for r in c.execute('pragma table_info("' + t + '")')
                }:
                    continue
                q = (
                    'SELECT COUNT(*) FROM "'
                    + t
                    + '" WHERE '
                    + " OR ".join("ticker LIKE ?" for _ in SERIES)
                )
                sql[t] = c.execute(q, [s + "-%" for s in SERIES]).fetchone()[0]
    data = {
        "snapshot": "169e1c8d",
        "git_revision": rev,
        "scanned_files": dict(files),
        "event_id_hits": identifiers,
        "owned_sqlite_hash": sha(p) if p.exists() else None,
        "sqlite_target_series_row_counts": sql,
        "scope": "Exact scoped non-NYC event identifiers; all trial/forecast/injury results excluded. Anonymous untickered candles cannot establish absence of prior inspection.",
        "known_prior_high_study": "research/weather_state_download.py through 2026-11-15; weather_state.py used same-city daytime METAR extrema, 54 variants",
        "prior_state": "research/weather_favourite.py used daily weather ladders through the inherited research/overround.py NOW of November 19. research/forecast_band.py was NYC only.",
    }
    dump(OUT / "provenance.json", data)
    print(dict(files), len(identifiers), sql)


if __name__ == "__main__":
    run()
