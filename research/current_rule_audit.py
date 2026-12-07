"""Snapshot existing paper ledgers, report exchange-confirmed outcomes and one-contract lift."""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paper.earnings import trial_summary
from research.api_cost import save

CENTRAL = ZoneInfo("America/Chicago")
PRIOR = datetime(2026, 11, 30, 18, 23, tzinfo=CENTRAL).timestamp()
ACTIVE = ("wcbb_low_rel15", "cbb_underdog", "cbb_dip_60")
FILES = ("state", "mentions", "gasoline", "vocabulary", "road-underdog")
OUT = ROOT / "research/results/2026-12-05-rule-audit.json"
RAW = ROOT / "data/processed/2026-12-05-rule-audit"


def lift(c, p):
    return 100 * (p / c - 1) if c else None


def metrics(rows):
    # Each row is (game/call/date, cluster date, entry cost, payout) in cents. Misses cost zero.
    daily = defaultdict(lambda: np.zeros(3))
    events = defaultdict(lambda: np.zeros(2))
    for event, d, c, p in rows:
        daily[d] += (1, c, p)
        events[event] += (c, p)
    c = sum(r[2] for r in rows)
    p = sum(r[3] for r in rows)
    n = sum(r[2] > 0 for r in rows)
    best = max((v for v in events.values() if v[0] > 0), key=lambda v: v[1] - v[0], default=None)
    ci = None
    if n and daily:
        dates = np.stack(list(daily.values()))
        _, cost, proceeds = (
            dates[np.random.default_rng(1205).integers(len(dates), size=(5000, len(dates)))].sum(axis=1).T
        )
        ci = np.percentile(100 * (proceeds[cost > 0] / cost[cost > 0] - 1), [2.5, 97.5]).tolist()
    return {
        "signals": len(rows),
        "events": len(events),
        "days": len(daily),
        "fills": n,
        "wins": sum(r[3] >= 100 for r in rows),
        "paid_cents": c,
        "net_cents": p - c,
        "lift": lift(c, p),
        "ci95": ci,
        "cents_per_signal": (p - c) / len(rows) if rows else None,
        "fill_pct": 100 * n / len(rows) if rows else None,
        "worse": lift(c + n, p),
        "without_best": lift(c - best[0], p - best[1]) if best is not None else None,
    }


def gather(directory):
    data = {f: json.loads((directory / (f + ".json")).read_text()) for f in FILES}
    skips = {}
    for line in (directory / "journal.jsonl").read_text().splitlines():
        j = json.loads(line)
        if j["kind"] == "live_skip":
            skips[j["id"]] = j["why"]
    live = defaultdict(list)
    paper = defaultdict(list)
    reasons = defaultdict(Counter)
    paper_by_disposition = defaultdict(list)
    cash = Counter()
    for o in data["state"]["orders"]:
        rule = o["rule"]
        event = o["event"]
        label = re.match(r"^[^-]+-(\d{2}[A-Z]{3}\d{2})", event)
        d = str(
            datetime.strptime(label[1], "%y%b%d").date()
            if label
            else datetime.fromtimestamp(o["placed"], CENTRAL).date()
        )
        if o["status"] in ("settled", "expired"):
            p = 100 * o["payout"] if o["status"] == "settled" else 0
            c = p - o["net"] if o["status"] == "settled" else 0
            family = rule if rule != "nba_rest" or "expires_at" in o else "nba_rest_legacy"
            paper[family + "/" + o["tier"]].append((event, d, c, p))
        l = o.get("live", {})
        if "order_id" in l and "pnl" not in l:
            reasons[rule]["pending"] += 1
            continue
        if "pnl" in l:
            n = l["filled"]
            c = (l["cost"] + l["fees"]) * 100 / n if n else 0
            p = 100 * o["payout"] if n else 0
            cash[rule] += l["pnl"]
            reason = "filled" if n else "accepted unfilled"
        elif "error" in l or o["id"] in skips:
            c = p = 0
            reason = skips.get(
                o["id"],
                "insufficient balance" if "insufficient_balance" in l.get("error", "") else "exchange error",
            )
        else:
            continue
        reasons[rule][reason] += 1
        if rule in ACTIVE and o["status"] in ("expired", "settled"):
            disposition = "accepted" if "order_id" in l else reason
            paper_payout = 100 * o["payout"] if o["status"] == "settled" else 0
            paper_by_disposition[rule + "/" + disposition].append(
                (event, d, paper_payout - o.get("net", 0), paper_payout)
            )
        live[rule].append((event, d, c, p))
        if o["placed"] > PRIOR:
            live[rule + "/new"].append((event, d, c, p))
    for o in data["mentions"]["orders"]:
        if o["status"] not in ("settled", "expired") or o["family"] == "sports broadcasts":
            continue
        p = 100 * o["payout"] if o["status"] == "settled" else 0
        cost = p - o["net"] if o["status"] == "settled" else 0
        row = (o["event"], o["day"], cost, p)
        paper[o["rule"] + "/all non-sports"].append(row)
        mid = o.get("yes_mid")
        if mid is None:
            s = o["price"] - 1 + o["spread"] / 2
            mid = s if o["side"] == "yes" else 100 - s
        if 20 <= mid <= 80:
            paper[o["rule"] + "/20-80"].append(row)
    gas = data["gasoline"]["days"]
    for event, r in gas.items():
        if r["status"] == "done" and "legs" in r:
            for arm, l in r["legs"].items():
                fill = l["status"] == "settled"
                paper["gas/" + arm].append(
                    (event, event, l["ask"] + l["fee"] if fill else 0, l["payout"] if fill else 0)
                )
    for event, r in data["road-underdog"]["games"].items():
        if r["status"] not in ("done", "miss") or "limit" not in r:
            continue
        fill = bool(r.get("trade"))
        if r["status"] == "done":
            paper["road/all confirmed asks"].append(
                (event, r["day"], r["payout"] - r["quote_net"], r["payout"])
            )
        paper["road underdog"].append(
            (event, r["day"], r["ask"] + r["fee"] if fill else 0, r["payout"] if fill else 0)
        )
    return {
        "as_of": datetime.fromtimestamp((directory / "state.json").stat().st_mtime, CENTRAL).isoformat(),
        "live": {k: metrics(v) for k, v in live.items()},
        "paper": {k: metrics(v) for k, v in paper.items()},
        "live_reasons": dict(reasons),
        "same_game_paper_by_live_disposition": {k: metrics(v) for k, v in paper_by_disposition.items()},
        "actual_pnl_dollars": dict(cash),
        "earnings_repeat": trial_summary(data["mentions"]["orders"]),
        "vocabulary_status": Counter(r["status"] for r in data["vocabulary"]["calls"].values()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "report"))
    args = parser.parse_args()
    if args.command == "build":
        RAW.mkdir(exist_ok=True, parents=True)
        # Pin each atomic source file on first run so the dated report stays reproducible.
        for f in [n + ".json" for n in FILES] + ["journal.jsonl"]:
            if not (RAW / f).exists():
                source = (ROOT / "data/paper" / f).read_bytes()
                if f.endswith(".jsonl"):
                    source = source[: source.rfind(b"\n") + 1]
                (RAW / f).write_bytes(source)
        data = gather(RAW)
        save(OUT, data)
    data = json.loads(OUT.read_text())
    for rule in ACTIVE:
        for key in (rule, rule + "/new"):
            print(key, json.dumps(data["live"].get(key, {})))
        print(data["live_reasons"].get(rule))
