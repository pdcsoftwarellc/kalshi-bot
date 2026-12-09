"""Compare paper execution proxies and public direct depth at the same clocks."""

import csv
from collections import Counter
from decimal import Decimal
from statistics import median

from research.edge_search_120.c_public import dump, load, timestamp
from research.edge_search_120.d_quotes import good, summarize
from research.edge_search_120.depth_calibration import END, OUT, START, read_top


def clipped_tape(raw, arrival):
    tape = {}
    for p in raw:
        for t in p["body"]["trades"]:
            when = timestamp(t["created_time"])
            if not arrival < when <= arrival + 15:
                continue
            parsed = (
                t.get("taker_outcome_side") or t.get("taker_side"),
                float(t["yes_price_dollars"]) * 100,
                float(t["no_price_dollars"]) * 100,
                float(t["count_fp"]),
                t.get("is_block_trade"),
            )
            k = t["trade_id"]
            if k in tape and tape[k] != parsed:
                raise ValueError("conflicting trade ID")
            tape[k] = parsed
    return list(tape.values())


def accessible(book, side, cap):
    name = "no_dollars" if side == "yes" else "yes_dollars"
    levels = sorted(
        (100 - 100 * Decimal(p), Decimal(q))
        for p, q in book["body"]["orderbook_fp"][name]
        if Decimal(q) > 0
    )
    remaining = Decimal(1)
    cost = Decimal(0)
    for p, q in levels:
        if p > Decimal(str(cap)):
            break
        x = min(q, remaining)
        cost += p * x
        remaining -= x
        if not remaining:
            return float(cost)
    return None


def summarize_samples():
    file = OUT / "observations.json.gz"
    observations = load(file)
    rows = []
    for at in range(START + 60, END + 1, 60):
        if at % 900 == 0:
            continue
        obs = observations.get(str(at))
        if obs is None:
            rows.append(
                {"utc_minute": at, "ticker": None, "status": "planned book missing"}
            )
            continue
        r = {"utc_minute": at, "ticker": obs["ticker"]}
        rows.append(r)
        prior = observations.get(str(at - 60))
        if (
            not prior
            or "book" not in obs
            or "book" not in prior
            or prior["ticker"] != obs["ticker"]
        ):
            r["status"] = "missing same-market depth"
            continue
        p, a = read_top(prior["book"]), read_top(obs["book"])
        r.update(
            signal_lag=prior["book"]["received"] - at + 60,
            arrival_lag=obs["book"]["received"] - at,
        )
        if (
            max(r["signal_lag"], r["arrival_lag"]) > 2
            or min(r["signal_lag"], r["arrival_lag"]) < 0
        ):
            r["status"] = "book timing"
            continue
        if any(
            x is None
            for x in [
                p["yes_ask"],
                a["yes_ask"],
                a["yes_ask_size"],
                p["no_ask"],
                a["no_ask"],
            ]
        ):
            r["status"] = "missing positive direct quote"
            continue
        r.update(
            cap=p["yes_ask"],
            direct_ask=a["yes_ask"],
            top_size=a["yes_ask_size"],
            direct_available=int(
                a["yes_ask"] <= p["yes_ask"] and a["yes_ask_size"] >= 1
            ),
            depth_vwap=accessible(obs["book"], "yes", p["yes_ask"]),
            hypothetical_no_bid=p["no_ask"] - 1,
            postonly_would_cross=int(p["no_ask"] - 1 >= a["no_ask"]),
        )
        if "trades" not in obs or "bars" not in obs:
            r["status"] = "tape or candle response missing"
            continue
        ts = clipped_tape(obs["trades"], at)
        r["nonblock_yes_size_to_direct_ask"] = sum(
            q
            for side, yes, no, q, block in ts
            if block is False and side == "yes" and yes <= a["yes_ask"] + 1e-7
        )
        r["opposite_size_strict_through_no_bid"] = sum(
            q
            for side, yes, no, q, block in ts
            if block is False and side == "yes" and no < r["hypothetical_no_bid"] - 1e-7
        )
        qs = {
            q["end_period_ts"]: summarize(q)
            for q in obs["bars"]["body"]["candlesticks"]
        }
        if not all(good(qs.get(t)) for t in (at - 60, at)):
            r["status"] = "fresh archive quote missing"
            continue
        cap, arr = qs[at - 60]["ask"], qs[at]["ask"]
        v = sum(
            q
            for side, yes, no, q, block in ts
            if block is False and side == "yes" and yes <= arr + 1e-7
        )
        r.update(
            status="comparable",
            archive_signal_ask=cap,
            archive_arrival_ask=arr,
            archive_size_support=v,
            archive_proxy=int(arr <= cap and v >= 1 - 1e-9),
        )
    return rows


def main():
    rows = summarize_samples()
    fields = sorted({k for r in rows for k in r})
    with (OUT / "matched_minutes.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    rr = [r for r in rows if r["status"] == "comparable"]

    def cells(name, subset):
        c = Counter((r[name], r["archive_proxy"]) for r in subset)
        return {f"direct_{d}_proxy_{p}": c[d, p] for d in (0, 1) for p in (0, 1)}

    for r in rr:
        r["any_within_cap"] = int(r["depth_vwap"] is not None)
    sizes = [abs(r["archive_arrival_ask"] - r["direct_ask"]) for r in rr]
    out = {
        "planned_clocks": [START, END],
        "planned_within_contract_minutes": len(rows),
        "observed": sum(r["status"] != "planned book missing" for r in rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "at_top": cells("direct_available", rr),
        "with_depth_within_cap": cells("any_within_cap", rr),
        "at_top_by_market": {
            ticker: cells("direct_available", [r for r in rr if r["ticker"] == ticker])
            for ticker in sorted({r["ticker"] for r in rr})
        },
        "quarter_hours": len({r["ticker"] for r in rr}),
        "arrival_ask_abs_diff_median": median(sizes) if sizes else None,
        "arrival_ask_abs_diff_max": max(sizes, default=None),
        "would_cross_on_submit_and_later_printed_through": sum(
            r["postonly_would_cross"] and r["opposite_size_strict_through_no_bid"] >= 1
            for r in rr
        ),
        "postonly_crossed_total": sum(r["postonly_would_cross"] for r in rr),
    }
    dump(OUT / "metrics.json", out)
    print(out)


if __name__ == "__main__":
    main()
