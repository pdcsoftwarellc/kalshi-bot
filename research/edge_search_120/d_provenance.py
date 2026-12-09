"""Document the scope and temporal limits of the search for prior soccer outcomes."""

import hashlib
import subprocess

from research.edge_search_120.c_public import ROOT, dump, load
from research.edge_search_120.d_data import OUT, SERIES, fixture_day


def main():
    series = "|".join(SERIES.values())
    matches = subprocess.run(
        [
            "git",
            "grep",
            "-l",
            "-E",
            series,
            "HEAD",
            "--",
            "research/*.py",
            "research/*.md",
            "research/results",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if matches.returncode not in (0, 1):
        raise RuntimeError(matches.stderr)
    refs = {}
    for line in matches.stdout.splitlines():
        name = line.split(":", 1)[1]
        data = subprocess.check_output(["git", "show", "HEAD:" + name], cwd=ROOT)
        refs[name] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "last_commit": subprocess.check_output(
                ["git", "log", "-1", "--format=%H %cI", "HEAD", "--", name], cwd=ROOT, text=True
            ).strip(),
        }
    events = load(OUT / "inventory.json.gz")["markets"]
    x = load(OUT / "owned.json.gz")
    uses = {
        k: sum(1 for e in records if any(e.startswith(s) for s in SERIES.values()))
        for k, records in x.items()
        if k in ("prior_listing_tickers", "identified_prior_trade_counts")
    }
    dump(
        OUT / "provenance.json",
        {
            "snapshot": "169e1c8d",
            "old_null_inventory": uses,
            "tracked_exact_series_mentions": refs,
            "latest_conservative_nominal_query_bound": "2026-11-25",
            "basis": "dip_other_sports and calibration_map use November 18 plus a seven-day market-listing collar. These source files were committed November 18; retain the entire collar as exploratory.",
            "scope_limit": "Anonymous single-market candles and unretained human or external work cannot establish previously unseen outcomes. Preserved later dates are a temporal cohort.",
            "late_event_count": sum(
                1
                for r in events.values()
                if fixture_day(r["event_ticker"]).isoformat() > "2026-11-25"
            ),
        },
    )


if __name__ == "__main__":
    main()
