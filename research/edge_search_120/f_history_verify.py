"""Verify the complete portable extract and optionally original public bodies, entirely offline."""

import argparse
import gzip
import hashlib
from collections import defaultdict
from research.edge_search_120.a_source import load, save
from research.edge_search_120.a_catalog import ROOT
from research.edge_search_120.f_history_source import OUT, ORIGINAL, CACHE


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def manifest():
    primary = load(OUT / "primary_ledger.json.gz")
    clock = load(OUT / "recorder_timing.json.gz")
    official = load(OUT / "official_correction_audit.json.gz")
    group = defaultdict(list)
    for r in primary:
        group[r["date"]].append(r)
    dates = {}
    for dt, g in sorted(group.items()):
        d = {
            "nba_games": len(g),
            "listed_strikes": sum(r["registered_markets"] for r in g),
            "exact_roster_match_strikes": sum(r["exact_matched_markets"] for r in g),
            "team_games_open_at_arrival": sum(r["market_open_at_arrival"] for r in g),
            "observed_both_candles": sum(
                r["decision_bar_status"] != "missing_candle"
                and r["arrival_bar_status"] != "missing_candle"
                for r in g
            ),
            "complete_archive_tape_windows": sum(r["tape_complete"] for r in g),
            "any_archival_tape_print": sum(r["observed_tape_trades"] > 0 for r in g),
            "raw_l2_at_signal_and_arrival": 0,
            "receipt_and_scorer_time_attribution": 0,
            "nba_corroborated_cross": sum(
                official[r["event"]].get("official_confirms_same_buffer_cross", False)
                for r in g
            ),
            "team_score_receipts": sum(
                "first_recorded_team_score" in clock[r["event"]] for r in g
            ),
        }
        dates[dt] = d
    efiles = {
        n: load(OUT / n)
        for n in (
            "market_requests.json.gz",
            "primary_market_requests.json.gz",
            "liquidity_requests.json.gz",
            "intraminute_requests.json.gz",
        )
    }
    combined = {k for f in efiles.values() for k in f}
    files = list(OUT.iterdir())
    files += [
        p for p in (ROOT / "research/edge_search_120").glob("f_history*") if p.is_file()
    ]
    files.extend(
        ROOT / p
        for p in (
            "research/edge_search_120/a_catalog.py",
            "research/edge_search_120/a_source.py",
            "research/edge_search_120/a_replay.py",
            "research/edge_discovery/rules.py",
            "research/edge_discovery/inventory.py",
        )
    )
    return {
        "series": "KXNBAPTS",
        "snapshot": "169e1c8db167fb7114aba203e3b16e5b1bebaedd8d513d512298265482c65ab0",
        "fixture_date_basis": "recorded fixture date in America/New_York, final Dec 6 fixture may complete on Dec 7 UTC. Dec 7 slate excluded.",
        "archive_observation_window": "2026-11-21 to 2026-12-06 inclusive",
        "calendar_days": 16,
        "dates_with_games": dates,
        "november_26_listed_fixture_count": 0,
        "was_used_as_development": True,
        "events_with_unmatched_player_markets": sum(
            r["registered_markets"] != r["exact_matched_markets"] for r in primary
        ),
        "fee_and_cutoff": {
            k: load(OUT / "primary_market_inputs.json.gz")[k]
            for k in ("fees", "cutoff")
        },
        "calibration": {
            "same_owned_points_strategy_orders": load(ORIGINAL / "inventory.json")[
                "actual_points_orders"
            ],
            "historical_direct_books": 0,
            "contemporaneous_named_player_score_receipts": 0,
        },
        "sources": {
            "original_compact_sha256": sha(ORIGINAL / "public-inputs.json.gz"),
            "original_inventory_sha256": sha(ORIGINAL / "inventory.json"),
            "espn_public_requests": len(load(OUT / "espn_requests.json.gz")),
            "unique_kalshi_requests": len(combined),
            "kalshi_request_identities_per_phase": {
                n: len(v) for n, v in efiles.items()
            },
            "nba_official_derived_mirrors": load(OUT / "official_source_manifest.json"),
        },
        "sha256": {
            str(p.relative_to(ROOT)): sha(p)
            for p in sorted(files)
            if p.is_file() and p.name != "coverage_manifest.json.gz"
        },
    }


def verify(raw=False):
    spec = load(OUT / "coverage_manifest.json.gz")
    for rel, digest in spec["sha256"].items():
        if sha(ROOT / rel) != digest:
            raise ValueError("portable digest mismatch for " + rel)
    if raw:
        nseen = set()
        for name, cdir in (
            ("espn_requests", CACHE),
            ("primary_market_requests", CACHE / "kalshi"),
            ("market_requests", CACHE / "kalshi"),
            ("liquidity_requests", CACHE / "kalshi"),
            ("intraminute_requests", CACHE / "kalshi"),
        ):
            for k, v in load(OUT / (name + ".json.gz")).items():
                f = cdir / (k + ".json.gz")
                raw_hash = hashlib.sha256(gzip.decompress(f.read_bytes())).hexdigest()
                if raw_hash != v["sha256"]:
                    raise ValueError("raw response digest mismatch " + k)
                nseen.add(str(f))
        print("verified raw public bodies", len(nseen))
    print("verified portable inputs, outputs and code digests", len(spec["sha256"]))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--pin", action="store_true")
    p.add_argument("--raw", action="store_true")
    a = p.parse_args()
    if a.pin:
        save(OUT / "coverage_manifest.json.gz", manifest())
    verify(a.raw)
