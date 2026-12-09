"""Inventory the immutable recorder, paper ledger and owned response cache before backfill."""

import hashlib
import itertools
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from research.current_rule_audit import metrics

ROOT = Path(__file__).resolve().parents[2]
SNAP = ROOT / "data/raw/edge-169e1c8d/data"
OUT = ROOT / "research/results/edge-discovery-2026-12-07"
ASOF = datetime.fromisoformat("2026-12-07T23:46:17+00:00").timestamp()


def dt(s):
    return datetime.fromisoformat(s).timestamp()


def event_date(e):
    return datetime.strptime(e.split("-")[1][:7], "%y%b%d").date().isoformat()


def read(p):
    return json.loads(p.read_bytes())


def dump(p, obj):
    p.parent.mkdir(exist_ok=True, parents=True)
    p.write_text(json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + "\n")


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def benchmark():
    p = SNAP / "processed/2026-12-06-promotion-review-112835"
    skips = {
        j["id"] for line in (p / "journal.jsonl").open() if (j := json.loads(line))["kind"] == "live_skip"
    }
    rows = []
    for o in read(p / "state.json")["orders"]:
        if o["rule"] != "wcbb_low_rel15":
            continue
        live = o.get("live", {})
        if "order_id" in live and "pnl" not in live:
            continue
        if "pnl" not in live and "error" not in live and o["id"] not in skips:
            continue
        count = live.get("filled", 0)
        cost = 100 * (live["cost"] + live["fees"]) / count if count else 0
        rows.append((o["event"], event_date(o["event"]), cost, 100 * o["payout"] if count else 0))
    result = metrics(rows)
    assert (
        result["fills"],
        result["signals"],
        round(result["lift"], 2),
        *[round(v, 2) for v in result["ci95"]],
    ) == (12, 38, 18.20, -22.98, 43.04), result
    return rows, result


def mentions():
    s = read(SNAP / "paper/mentions.json")
    allowed = set(s["non_sports_series"])
    mirror = {o["ticker"]: o for o in s["orders"] if o["rule"] == "mention_mirror"}
    groups = defaultdict(list)
    for o in sorted(s["orders"], key=lambda o: (o["placed"], o["id"], o["ticker"])):
        series = o["ticker"].partition("-")[0]
        if o["rule"] != "mention_no" or o["family"] == "sports broadcasts" or series not in allowed:
            continue
        mid = o.get("yes_mid", 101 - o["price"] - o["spread"] / 2)
        group = groups[o["event"]]
        if (
            not (20 <= mid <= 80 and o["placed"] <= ASOF)
            or len(group) >= 5
            or any(x["ticker"] == o["ticker"] for x in group)
        ):
            continue
        m = mirror.get(o["ticker"], {})
        live = o.get("live", {})
        group.append(
            {
                "ticker": o["ticker"],
                "id": o["id"],
                "placed": o["placed"],
                "mid": mid,
                "spread": o["spread"],
                "no": o["price"],
                "yes": m.get("price"),
                "mirror_placed": m.get("placed"),
                "paper_no": o["status"],
                "paper_yes": m.get("status"),
                "paper_yes_payout": m.get("payout"),
                "paper_yes_net": m.get("net"),
                "actual_filled": live.get("filled") if "order_id" in live else None,
                "actual_final": "pnl" in live,
                "actual_checked": o.get("polled"),
                "actual_cost": live.get("cost"),
                "actual_fees": live.get("fees"),
            }
        )
    return {e: g for e, g in groups.items() if g}


def games():
    seen, schedules = defaultdict(int), defaultdict(list)
    beats = []
    file_summary = {}
    for p in sorted((SNAP / "raw/live-games-heartbeat").glob("*.jsonl")):
        times = [
            r["ts"] for line in p.open("rb") if (r := json.loads(line))["ts"] <= ASOF and "open_events" in r
        ]
        beats.extend(times)
        file_summary[p.stem] = {"beats": len(times), "first": min(times), "last": max(times)}
    beats.sort()
    gaps = [[a, b] for a, b in itertools.pairwise(beats) if b - a > 90]
    for p in sorted((SNAP / "raw/live-games").glob("*.jsonl")):
        for line in p.open("rb"):
            if b'"KXNBAGAME-' not in line:
                continue
            r = json.loads(line)
            e = r["event"].replace("KXNBAGAME-", "KXNBAPTS-")
            if r["ts"] > ASOF or not "2026-11-21" <= event_date(e) <= "2026-12-07":
                continue
            seen[e] += 1
            if r.get("start") and r.get("quote_ts"):
                schedules[e].append((r["ts"], dt(r["start"]), r["quote_ts"]))
    out = {}
    for e, n in seen.items():
        rows = sorted(schedules[e])
        # A changed schedule supersedes the previous version before its intended decision.
        options = sorted({s - 1800 for _, s, _ in rows if s - 1800 <= ASOF})
        out[e] = {"rows": n, "decision": None, "reason": "no predecision schedule"}
        if rows and rows[-1][1] - 1800 > ASOF and not options:
            at, tip, q = rows[-1]
            out[e].update(reason="decision after snapshot", schedule_seen=at, tip=tip, listing_quote_ts=q)
        for t in options:
            i = bisect_right(rows, (t, float("inf"), float("inf"))) - 1
            if i < 0 or rows[i][1] - 1800 != t:
                continue
            at, tip, q = rows[i]
            h = bisect_right(beats, t) - 1
            out[e].update(
                decision=t,
                tip=tip,
                schedule_seen=at,
                listing_quote_ts=q,
                heartbeat=beats[h] if h >= 0 else None,
                reason="ok" if h >= 0 and t - beats[h] <= 90 else "heartbeat gap",
            )
            break
    return out, file_summary, gaps


def main():
    benchmark_rows, result = benchmark()
    terms = mentions()
    nba, beats, gaps = games()
    # Anonymous responses are reusable only when their request keys can be identified.
    # Index all self-identifying target market, trade and candle payloads for coverage.
    relevant = defaultdict(lambda: defaultdict(set))
    tickers = {o["ticker"] for g in terms.values() for o in g}
    kinds = Counter()
    for p in sorted((SNAP / "raw/cost-research-v1").glob("*.json")):
        b = p.read_bytes()
        if b"KXNBAPTS-" not in b and b"MENTION" not in b:
            kinds["no target string"] += 1
            continue
        obj = json.loads(b)
        if not isinstance(obj, dict):
            kinds["other"] += 1
            continue
        kinds["potential target"] += 1
        for k in ("markets", "events", "trades", "candlesticks"):
            for r in obj.get(k, []):
                t = (
                    r.get("ticker")
                    or r.get("market_ticker")
                    or r.get("event_ticker")
                    or obj.get("ticker", "")
                )
                if t in tickers or any(t == e or t.startswith(e + "-") for e in nba):
                    relevant[t][k].add(p.name)
    src = [SNAP / "paper" / n for n in ("mentions.json", "state.json", "journal.jsonl")]
    src += list((SNAP / "processed/2026-12-06-promotion-review-112835").glob("*"))
    state = read(src[1])
    src += sorted((SNAP / "raw/live-games").glob("*.jsonl")) + sorted(
        (SNAP / "raw/live-games-heartbeat").glob("*.jsonl")
    )
    manifest = {
        "snapshot": "169e1c8db167fb7114aba203e3b16e5b1bebaedd8d513d512298265482c65ab0",
        "asof_utc": "2026-12-07T23:46:17Z",
        "inputs": {str(p.relative_to(SNAP)): sha(p) for p in src},
        "benchmark": result,
        "benchmark_rows": benchmark_rows,
        "cost_cache_counts": kinds,
        "owned_matches": {t: {k: sorted(v) for k, v in g.items()} for t, g in relevant.items()},
        "nba": nba,
        "heartbeat_by_utc_date": beats,
        "gaps_over_90s": gaps,
        "mentions": terms,
        "actual_points_orders": sum(
            o["ticker"].startswith("KXNBAPTS-") and "order_id" in o.get("live", {}) for o in state["orders"]
        ),
        "journal_kinds": Counter(json.loads(line)["kind"] for line in src[2].open()),
    }
    dump(OUT / "inventory.json", manifest)
    print(
        result,
        "NBA events",
        len(nba),
        Counter(r["reason"] for r in nba.values()),
        "mention events/terms",
        len(terms),
        sum(map(len, terms.values())),
        "owned IDs",
        len(relevant),
    )


if __name__ == "__main__":
    main()
