"""Build a narrow, offline historical NBA decision-only extract from pinned local inputs."""

import csv
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/edge-forward/nba-margin-audit"
OLD = ROOT / "research/results/edge-discovery-2026-12-07"
EXT = ROOT / "research/results/edge-search-120/original_extension"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(p):
    return json.loads(
        gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
    )


def main():
    recorded = {}

    def load(p):
        recorded[str(p.relative_to(ROOT))] = sha(p)
        return read(p)

    public = load(OLD / "public-inputs.json.gz")
    inventory = load(OLD / "inventory.json")
    refs = load(OLD / "requests.json")
    evp = OLD / "events.csv"
    recorded[str(evp.relative_to(ROOT))] = sha(evp)
    with evp.open() as f:
        orig = {
            r["event"]: r for r in csv.DictReader(f) if r["hypothesis"] == "NBA ladder"
        }
    new = load(EXT / "public_inputs.json.gz")
    dec = load(EXT / "new_decisions.json")
    se = load(EXT / "schedule_extract.json")
    newrows = {r["event"]: r for r in dec["rows"]}
    assert (
        len(orig) == 103 and len(newrows) == 3 and all("26DEC07" in e for e in newrows)
    )
    assert public["fees"]["KXNBAPTS"] == new["fees"]["KXNBAPTS"]
    assert not any(
        x["event_ticker"].startswith("KXNBAPTS-")
        for x in public["fees"]["overrides"] + new["fees"]["overrides"]
    )
    games = {}
    raw_refs = {}
    for prov, rs in (("original", orig), ("extension", newrows)):
        for e, r in rs.items():
            if r["status"] != "no discount":
                continue
            if prov == "original":
                g = public["nba"][e]
                markets = g["markets"]
                bars = g["decision"]
                sched = inventory["nba"][e]
            else:
                g = new["data"][e]
                markets = g["markets"].values()
                bars = g["bars"]
                a = se["nba"][e]
                sched = {
                    "decision": a["decision"],
                    "tip": a["schedule_observation"][1],
                    "heartbeat": a["heartbeat"],
                    "listing_quote_ts": a["schedule_observation"][2],
                    "schedule_seen": a["schedule_observation"][0],
                }
            assert (
                e not in games
                and sched["decision"] == sched["tip"] - 1800
                and sched["schedule_seen"] <= sched["decision"]
            )
            kept = (
                "ticker",
                "market_type",
                "strike_type",
                "floor_strike",
                "rules_primary",
                "rules_secondary",
                "custom_strike",
                "open_time",
                "close_time",
            )
            market = {m["ticker"]: {k: m.get(k) for k in kept} for m in markets}
            games[e] = {
                "provenance": prov,
                "schedule": {
                    k: sched[k]
                    for k in (
                        "decision",
                        "tip",
                        "heartbeat",
                        "listing_quote_ts",
                        "schedule_seen",
                    )
                },
                "markets": market,
                "bars": bars,
                "published": {
                    k: float(r[k])
                    for k in (
                        "rule_consistent_triples",
                        "three_fresh_books",
                        "comparable_triples",
                        "best_discount_cents",
                    )
                },
            }
        for key, req in (refs if prov == "original" else new["requests"]).items():
            if req["path"] != "/markets/candlesticks":
                continue
            par = req["params"]
            tickers = par["market_tickers"].split(",")
            e = tickers[0].rsplit("-", 2)[0]
            if e not in games or games[e]["provenance"] != prov:
                continue
            at = games[e]["schedule"]["decision"]
            if par["end_ts"] != at or par["period_interval"] != 1:
                continue
            if prov == "original":
                cache = (
                    "data/raw/edge-public-2026-12-07"
                    if req["source"] == "public"
                    else "data/raw/edge-169e1c8d/data/raw/cost-research-v1"
                )
                path = ROOT / cache / (key + ".json")
                expected = req["sha256"]
            else:
                path = (
                    ROOT / "data/raw/edge-search-120-nba-extension" / (key + ".json.gz")
                )
                expected = req["file_sha256"]
            assert sha(path) == expected
            raw_refs[key] = {
                "file": str(path.relative_to(ROOT)),
                "sha256": expected,
                "event": e,
                "start": par["start_ts"],
                "end": par["end_ts"],
                "tickers": len(tickers),
            }
            data = read(path)
            for group in data["markets"]:
                t = group["market_ticker"]
                for b in group["candlesticks"]:
                    if b["end_period_ts"] != at:
                        continue
                    assert t in games[e]["bars"]

                    def pick(side, which, bar):
                        z = bar.get("yes_" + side, {})
                        return z.get(which + "_dollars", z.get(which))

                    raw = {
                        side: {k: pick(side, k, b) for k in ("close", "low", "high")}
                        for side in ("bid", "ask")
                    }
                    raw["volume"] = b.get("volume_fp", b.get("volume", 0))
                    raw["key"] = key
                    games[e]["bars"][t]["raw"] = raw
    assert len(games) == 33 and all(
        "raw" in b for g in games.values() for b in g["bars"].values()
    )
    manifest = {
        "pinned_source_files": recorded,
        "raw_request_manifest": raw_refs,
        "original_statuses": Counter(r["status"] for r in orig.values()),
        "extension_statuses": Counter(r["status"] for r in newrows.values()),
        "unique_listed_events": len(set(orig) | set(newrows)),
        "fee": public["fees"]["KXNBAPTS"],
        "overrides": [],
        "source_selection": "Original 31 and previously published two priceable December 7 extension decisions. No outcomes or arrival data.",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "decision-inputs.json.gz"
    raw = gzip.compress(
        json.dumps(
            {"manifest": manifest, "games": games},
            sort_keys=True,
            separators=(",", ":"),
        ).encode(),
        mtime=0,
    )
    if path.exists() and path.read_bytes() != raw:
        raise ValueError("Existing immutable input differs")
    if not path.exists():
        path.write_bytes(raw)
    print(sha(path), len(games), len(raw_refs), len(raw))


if __name__ == "__main__":
    main()
