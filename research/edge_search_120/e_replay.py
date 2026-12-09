"""Replay the California release lead with explicit first-source receipt bounds."""

import argparse
import csv
import math
from collections import Counter
from datetime import timedelta
from decimal import Decimal

from research.edge_discovery.rules import fee
from research.edge_search_120.c1_backfill import candles, trades
from research.edge_search_120.c_public import ASOF, Public, dump, load, timestamp
from research.edge_search_120.d_data import fixture_day
from research.edge_search_120.d_quotes import good
from research.edge_search_120.e_gas import DATA, OUT

RULE_WORDS = {
    "LI": "greater than or equal to 1.5",
    "SI": "greater than or equal to 0.5 and less than 1.5",
    "MC": "greater than -0.5 and less than 0.5",
    "SD": "greater than -1.5 and less than or equal to -0.5",
    "LD": "less than or equal to -1.5",
}


def label(change):
    if change >= Decimal("1.5"):
        return "LI"
    if change >= Decimal("0.5"):
        return "SI"
    if change > Decimal("-0.5"):
        return "MC"
    if change > Decimal("-1.5"):
        return "SD"
    return "LD"


def plan():
    rec = load(OUT / "receipts_v3.json.gz")["by_date"]
    inv = load(OUT / "markets.json.gz")
    result = []
    for e, ms in sorted(inv["markets"].items(), key=lambda kv: fixture_day(kv[0])):
        date_ = fixture_day(e)
        day = date_.isoformat()
        facts = rec.get(day, {})
        row = {"event": e, "date": day}
        result.append(row)
        records = [
            (timestamp(x["receipt_utc"]), key, x)
            for key in ("chronological_official",)
            if (x := facts.get(key)) and x.get("same_et_day")
        ]
        if not records:
            row["status"] = "source missing or conflicting"
            continue
        ts, kind, r = min(records, key=lambda p: (p[0], p[1]))
        current, previous = r["current"], r["previous"]
        assert (
            current["value_date"] == day
            and previous["value_date"] == (date_ - timedelta(days=1)).isoformat()
        )
        change = (Decimal(current["value"]) - Decimal(previous["value"])) * 100
        assert change == Decimal(r["change_cents"])
        contracts = {m["ticker"].rsplit("-", 1)[-1]: m for m in ms}
        if set(contracts) != set(RULE_WORDS) or any(
            "is " + RULE_WORDS[k] + " cents per gallon" not in m["rules_primary"]
            for k, m in contracts.items()
        ):
            row["status"] = "unverified written intervals"
            continue
        m = contracts[label(change)]
        decision = math.ceil((ts + 60) / 60) * 60
        row.update(
            source_kind=kind,
            known_by=ts,
            current=current["value"],
            previous=previous["value"],
            change=str(change),
            source_url=current["source"],
            prior_url=previous["source"],
            ticker=m["ticker"],
            decision=decision,
            open_time=m["open_time"],
            close_time=m["close_time"],
            settlement_time=m["settlement_ts"],
            payout=float(m["settlement_value_dollars"]) * 100
            if m["settlement_value_dollars"] is not None
            else None,
        )
        if decision + 75 > ASOF:
            row["status"] = "beyond snapshot"
            continue
        if not timestamp(m["open_time"]) <= decision < decision + 75 < timestamp(m["close_time"]):
            row["status"] = "closed before decision or arrival"
            continue
        row["status"] = "clock eligible"
    return result, inv["fees"]


def acquire():
    rows, _ = plan()
    api = Public(DATA / "requests")
    tape = {}
    bars = {}
    for r in rows:
        if r["status"] != "clock eligible":
            continue
        t = r["ticker"]
        at = r["decision"]
        vals = candles(api, [{"ticker": t, "settlement_ts": r["settlement_time"]}], at, at + 60).get(t, {})
        bars[t] = vals
        q = vals.get(str(at))
        a = vals.get(str(at + 60))
        if good(q) and good(a) and a["ask"] <= q["ask"]:
            tape[t] = trades(api, t, at + 60, at + 75)
    dump(
        OUT / "windows.json.gz",
        {"rows": rows, "bars": bars, "tape": tape, "cutoff": api.cut, "requests": api.refs},
    )


def replay():
    rows, fees = plan()
    bundle = load(OUT / "windows.json.gz")
    if rows != bundle["rows"]:
        raise ValueError("Receipt or listing inputs changed; regenerate windows before scoring")
    for r in rows:
        if r["status"] != "clock eligible":
            continue
        t = r["ticker"]
        e = r["event"]
        at = r["decision"]
        bars = bundle["bars"][t]
        q = bars.get(str(at))
        a = bars.get(str(at + 60))
        if not good(q):
            r["status"] = "missing fresh decision quote"
            continue
        f = fee(fees, e, at, q["ask"], False)
        if f is None:
            r["status"] = "missing fee"
            continue
        r.update(signal_ask=q["ask"], signal_bid=q["bid"], trigger=100 - q["ask"] - f >= 2 - 1e-8)
        if not r["trigger"]:
            r.update(candidate=0.0, candidate_fills=0)
        if not good(a):
            r["status"] = "missing fresh arrival quote"
            continue
        r["arrival_ask"] = a["ask"]
        if a["ask"] > q["ask"]:
            r.update(status="cap miss", control=0.0, control_fills=0)
        else:
            prints = bundle["tape"][t]
            r["support_volume"] = sum(
                float(x["size"])
                for x in prints
                if x["block"] is False and x["side"] == "yes" and x["yes"] <= a["ask"] + 1e-7
            )
            if r["support_volume"] >= 1:
                if r["payout"] is None:
                    r["status"] = "settlement missing"
                    continue
                f = fee(fees, e, at + 60, a["ask"], False)
                cost = a["ask"] + f
                r.update(
                    status="supported fill", control_fills=1, control_cost=cost, control=r["payout"] - cost
                )
            else:
                r.update(status="observed tape miss", control=0.0, control_fills=0)
        if r["trigger"]:
            r.update(candidate=r["control"], candidate_fills=r["control_fills"])
    with (OUT / "events.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=sorted({k for r in rows for k in r}))
        w.writeheader()
        w.writerows(rows)
    paired = [r for r in rows if "control" in r and "candidate" in r]
    n = len(paired)
    out = {
        "events": len(rows),
        "source_backed": sum("known_by" in r for r in rows),
        "source_value_matches_payout": sum(r.get("payout") == 100 for r in rows),
        "decision_quotes": sum("signal_ask" in r for r in rows),
        "qualified": sum(bool(r.get("trigger")) for r in rows),
        "statuses": dict(Counter(r["status"] for r in rows)),
        "paired_events": n,
        "supported_fills": sum(r.get("candidate_fills", 0) for r in paired),
        "candidate_net": sum(r["candidate"] for r in paired),
        "net_cents_per_pair": sum(r["candidate"] for r in paired) / n if n else None,
        "improvement_per_pair": sum(r["candidate"] - r["control"] for r in paired) / n if n else None,
    }
    dump(OUT / "metrics.json", out)
    print(out)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--acquire", action="store_true")
    a = cli.parse_args()
    if a.acquire:
        acquire()
    replay()
