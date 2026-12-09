"""Outcomes-blind activity and rules inventory for additional financial families."""

import argparse
import hashlib
import sqlite3
import subprocess
from collections import Counter
from pathlib import Path

from research.edge_search_120.c1_backfill import START, iso
from research.edge_search_120.c_public import ASOF, ROOT, Public, dump

OUT = ROOT / "research/results/edge-search-120/c_inventory"
SERIES = (
    "KXBTC15M",
    "KXBTCD",
    "KXETH15M",
    "KXBTC5M",
    "KXBTCTHRESHOLD",
    "KXINX15M",
    "KXINXU",
    "KXUST10AD",
    "KX10YRRATEH",
    "KXSOFRD",
    "KXJOBLESS",
    "KXJOBLESSCLAIMS",
    "KXEURUSDAD",
    "KXEURUSDHA",
    "KXEURUSD15M",
    "KXUSDJPYAD",
    "KXUSDJPYH",
    "KXUSDJPY15M",
    "KXAAAGASDCA",
    "KXAAAGASCDCA",
)


def run():
    api = Public()
    families = {}
    for s in SERIES:
        # One exchange-reported event catalog page establishes active/inactive samples;
        # the full registered C1/C2 market inventories live in their branch directories.
        events = api.get("/events", series_ticker=s, limit=3).get("events", [])
        current = api.get(
            "/markets",
            series_ticker=s,
            min_close_ts=START - 1,
            max_close_ts=int(ASOF),
            limit=1,
        ).get("markets", [])
        sample = {}
        if current:
            row = current[0]
            sample = {
                k: row.get(k)
                for k in (
                    "event_ticker",
                    "ticker",
                    "open_time",
                    "close_time",
                    "rules_primary",
                    "rules_secondary",
                    "strike_type",
                    "custom_strike",
                )
            }
        families[s] = {
            "listed_event_sample": [r["event_ticker"] for r in events],
            "sample_within_window": sample,
        }
    categories = {}
    for cat in ["Crypto", "Financials", "Economics"]:
        rows = api.get("/series", category=cat)["series"]
        categories[cat] = {
            "listed": len(rows),
            "frequencies": Counter(r.get("frequency", "missing") for r in rows),
        }
    dump(
        OUT / "series_rules.json",
        {
            "as_of": iso(ASOF),
            "window_start": iso(START),
            "categories": categories,
            "families": families,
            "requests": api.refs,
        },
    )


def owned(main):
    cache = main / "data/raw/cost-research-v1"
    files = [p.name for p in cache.glob("*.json")]
    pattern = "KXBTCD-|KXBTC15M-|KXETH15M-"

    def matching(paths):
        args = [
            "rg",
            "--no-ignore",
            "--files-with-matches",
            "--max-count",
            "1",
            pattern,
            *map(str, paths),
        ]
        x = subprocess.run(args, stdout=subprocess.PIPE, check=False)
        assert x.returncode in [0, 1]
        return x.stdout.decode().splitlines()

    snap = ROOT / "data/raw/edge-169e1c8d/data/paper"
    pins = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in snap.glob("*.json*")
    }
    db = main / "data/trading.db"
    conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    tables = {}
    for tbl in ("trades", "signals", "match_state"):
        found, matching_rows = conn.execute(
            f"select count(*), coalesce(sum(ticker like 'KXBTCD-%' or ticker like 'KXBTC15M-%' or ticker like 'KXETH15M-%'),0) from {tbl}"
        ).fetchone()
        tables[tbl] = {"records": found, "target_ticker_records": matching_rows}
    r = {
        "snapshot": "169e1c8db167fb7114aba203e3b16e5b1bebaedd8d513d512298265482c65ab0",
        "target_ticker_pattern": pattern,
        "cost_cache": {
            "local_path": str(cache),
            "json_files": len(files),
            "filename_sha256": hashlib.sha256(
                ("\n".join(sorted(files)) + "\n").encode()
            ).hexdigest(),
            "files_containing_target_tickers": matching([cache]),
        },
        "snapshot_paper": {
            "sha256": pins,
            "files_containing_target_tickers": matching([snap]),
        },
        "legacy_trading_db": {
            "sha256": hashlib.sha256(db.read_bytes()).hexdigest(),
            "source": str(db),
            "tables": tables,
        },
        "main_raw_crypto_forward_exists": (main / "data/raw/crypto-forward").exists(),
    }
    dump(OUT / "owned.json", r)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--owned",
        type=Path,
        help="Run owned snapshot and local cache overlap inventory only",
    )
    args = p.parse_args()
    if args.owned:
        owned(args.owned)
    else:
        run()
