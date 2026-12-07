"""Run one public-data, one-contract paper cohort per ledger."""

import argparse
import json
import subprocess
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np

from paper.gasoline import market_details
from paper.ledger import ledger_writer
from paper.trader import OUT, Api, stamp
from paper.vocabulary import posting_book, window_trades
from research.api_cost import save
from research.november_rule_trials import rounded_fee

ET = ZoneInfo("America/New_York")
ENDS = {"injury": date(2027, 2, 28), "forecast": date(2027, 2, 3)}


def day(at):
    return datetime.fromtimestamp(at, ET).date()


def usable(q):
    return (
        q
        and q["bid"] is not None
        and q["ask"] is not None
        and 0 < q["bid"] < q["ask"] < 100
        and q["ask"] - q["bid"] <= 5.00001
    )


def book_batch(api, tickers, side):
    out = {}
    for i in range(0, len(tickers), 50):
        records = api.get("/markets/orderbooks", tickers=tickers[i : i + 50], depth=1)["orderbooks"]
        received = time.time()
        for b in records:
            if "orderbook_fp" in b:
                out[b["ticker"]] = dict(posting_book(b, side), received=received)
    return out


def submit(row, cap, gate, now, expiry):
    row.update(cap=cap, candidate=bool(gate), placed=now, expires=expiry, status="depth")


def miss(row, reason):
    row.update(status="done", reason=reason)


def advance(api, row):
    now = time.time()
    phase = row["status"]
    if phase == "depth":
        if now >= row["expires"]:
            miss(row, "no timely post-arrival depth")
        elif now >= row["placed"] + 2:
            q = book_batch(api, [row["ticker"]], row["side"]).get(row["ticker"])
            if (
                q
                and q["received"] < row["expires"]
                and q["ask"] is not None
                and q["ask"] <= row["cap"]
                and q["ask_size"] >= 1
            ):
                row.update(depth=q, status="tape")
    elif phase == "tape" and now >= row["expires"] + 60:
        start = row["depth"]["received"]
        end = min(row["expires"], stamp(market_details(api, row["ticker"])["close_time"]))
        side = row["side"]
        for t in (
            sorted(window_trades(api, row["ticker"], start, end, now), key=lambda t: t["created_time"])
            if start < end
            else ()
        ):
            price = float(t[side + "_price_dollars"]) * 100
            if (
                t["ticker"] == row["ticker"]
                and start <= stamp(t["created_time"]) < end
                and (t.get("taker_outcome_side") or t.get("taker_side")) == ("no" if side == "yes" else "yes")
                and not t.get("is_block_trade")
                and float(t["count_fp"]) >= 1
                and price < row["cap"] - 1e-7
            ):
                row.update(
                    fill={
                        k: t.get(k)
                        for k in (
                            "trade_id",
                            "created_time",
                            "count_fp",
                            "taker_side",
                            "taker_outcome_side",
                            "yes_price_dollars",
                            "no_price_dollars",
                        )
                    },
                    status="settle",
                    due=now,
                )
                break
        else:
            miss(row, "no opposing trade through limit")
    elif phase == "settle" and now >= row["due"]:
        m = market_details(api, row["ticker"])
        if m.get("settlement_ts") and m.get("settlement_value_dollars") is not None:
            yes = float(m["settlement_value_dollars"]) * 100
            if not 0 <= yes <= 100:
                raise ValueError("Invalid settlement")
            row.update(
                status="done",
                payout=yes if row["side"] == "yes" else 100 - yes,
                fee=rounded_fee(row["cap"]),
                settled=m["settlement_ts"],
            )
        else:
            row["due"] = now + 1800


def report(state, kind, today):
    rows = list(state["events"].values())
    print(
        kind,
        "started",
        datetime.fromtimestamp(state["started"], ET).isoformat(),
        "heartbeat",
        datetime.fromtimestamp(state["heartbeat"], ET).isoformat(),
    )
    print("Feed", state.get("feed", {}), "last error", state.get("error"))
    held = kind == "injury" and (
        today <= ENDS[kind] or any(r["status"] != "done" and r["day"] >= "2027-01-01" for r in rows)
    )
    samples = (
        {"validation": [r for r in rows if r["day"] < "2027-01-01"]}
        if kind == "injury"
        else {"forward": rows}
    )
    if kind == "injury" and not held:
        samples["January-February holdout"] = [r for r in rows if r["day"] >= "2027-01-01"]
    for name, sample in samples.items():
        done = [r for r in sample if r["status"] == "done" and r.get("eligible")]
        print(
            name,
            len(sample),
            "records,",
            len(done),
            "finished eligible events,",
            sum(r["status"] != "done" for r in sample),
            "pending",
        )
        print("Misses and coverage", dict(Counter(r["reason"] for r in sample if r.get("reason"))))
        groups = defaultdict(lambda: np.zeros(4))
        arm_net = {}
        passes_stresses = False
        first = day(state["started"])
        if kind == "forecast":
            first = max(first, date(2026, 12, 6))
        elif name != "validation":
            first = date(2027, 1, 1)
        end = date(2026, 12, 31) if name == "validation" else ENDS[kind]
        elapsed = max(0, (min(today, end) - first).days + 1)
        for arm in ("candidate", "control"):
            signals = [r for r in done if r.get(arm)]
            fills = [r for r in signals if "payout" in r]
            costs = [r["cap"] + r["fee"] for r in fills]
            profits = [r["payout"] - c for r, c in zip(fills, costs)]
            cost, payout = sum(costs), sum(r["payout"] for r in fills)
            stressed = sum(r["cap"] + 1 + rounded_fee(min(100, r["cap"] + 1)) for r in fills)

            def lift(c, p):
                return round(100 * (p / c - 1), 2) if c else None

            best = max(range(len(profits)), key=profits.__getitem__) if profits else None
            arm_net[arm] = sum(profits)
            if arm == "candidate" and best is not None:
                passes_stresses = len(fills) >= 16 and payout > stressed and sum(profits) - profits[best] > 0
            print(
                arm,
                {
                    "signals": len(signals),
                    "fills": len(fills),
                    "fills_per_month": round(30.44 * len(fills) / elapsed, 2) if elapsed else None,
                    "fill_pct": round(100 * len(fills) / len(signals), 2) if signals else None,
                    "lift": lift(cost, payout),
                    "net_cents_per_signal": sum(profits) / len(signals) if signals else None,
                    "cents_per_eligible": sum(profits) / len(done) if done else None,
                    "plus_one": lift(stressed, payout),
                    "without_best": lift(cost - costs[best], payout - fills[best]["payout"])
                    if best is not None
                    else None,
                },
            )
        delta_net = arm_net["candidate"] - arm_net["control"]
        print("Paired net cents per eligible event", delta_net / len(done) if done else None)
        if name != "validation" and today > end and all(r["status"] == "done" for r in sample):
            print(
                "Final decision",
                "qualifies for further paper testing"
                if passes_stresses and delta_net > 0
                else "end experiment",
            )
        for r in done:
            c = r["cap"] + r["fee"] if "payout" in r else 0
            p = r.get("payout", 0)
            take = bool(r.get("candidate"))
            groups[r["day"]] += (1, c * take, p * take, (p - c) * (take - bool(r.get("control"))))
        if groups:
            a = np.stack(list(groups.values()))
            n, c, p, delta = (
                a[np.random.default_rng(1205).integers(len(a), size=(5000, len(a)))].sum(axis=1).T
            )
            print(
                "Day-bootstrap 95% lift",
                np.percentile(100 * (p[c > 0] / c[c > 0] - 1), [2.5, 97.5]) if any(c > 0) else None,
                "paired cents/eligible",
                np.percentile(delta / n, [2.5, 97.5]),
            )
    if held:
        print("January–February holdout sealed until March and final settlement.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=ENDS)
    parser.add_argument("action", choices=("run", "report"))
    parser.add_argument("--dir", type=Path, default=OUT)
    args = parser.parse_args()
    path = args.dir / (args.kind + "-paper.json")
    if args.action == "report":
        if path.exists():
            report(json.loads(path.read_text()), args.kind, day(time.time()))
        else:
            print("No ledger yet.")
        return
    from paper.forecast_trial import Forecast
    from paper.injury_trial import Injury

    with ledger_writer(path), httpx.Client(timeout=12, follow_redirects=True) as client:
        api = Api(per_second=2)
        now = time.time()
        state = (
            json.loads(path.read_text())
            if path.exists()
            else {"started": now, "heartbeat": now, "events": {}}
        )
        save(path, state)
        worker = (Injury if args.kind == "injury" else Forecast)(api, client, args.dir)
        previous = ""
        while True:
            try:
                now = time.time()
                for row in state["events"].values():
                    advance(api, row)
                    if day(now) > ENDS[args.kind] and row["status"] == "decision":
                        miss(row, "decision window expired during downtime")
                if day(now) <= ENDS[args.kind]:
                    worker.step(state, now)
                state.pop("error", None)
                if day(now) > ENDS[args.kind] and all(
                    r["status"] == "done" for r in state["events"].values()
                ):
                    save(path, state)
                    break
            except (
                httpx.HTTPError,
                OSError,
                RuntimeError,
                ValueError,
                KeyError,
                TypeError,
                StopIteration,
                subprocess.SubprocessError,
            ) as exc:
                state["error"] = {"at": time.time(), "message": str(exc)[:250]}
                print(state["error"], flush=True)
                time.sleep(2)
            if time.time() - state["heartbeat"] > 60:
                state["heartbeat"] = time.time()
            signature = json.dumps(state, sort_keys=True)
            if signature != previous:
                save(path, state)
                previous = signature
            time.sleep(0.65)


if __name__ == "__main__":
    main()
