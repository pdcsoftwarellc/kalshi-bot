"""Check ledger identities, source response hashes and the raw supplementary quotes."""

import argparse
from collections import Counter
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from hashlib import sha256

from research.edge_search_120.c_public import ROOT, dump, load
from research.edge_search_120.mention_spread_exit import OUT, csv_rows

D = Decimal


def check_ledgers():
    events = [r for r in csv_rows(OUT / "events.csv") if r["complete"] == "True"]
    eligible = {r["event"] for r in events}
    terms = [r for r in csv_rows(OUT / "terms.csv") if r["event"] in eligible]
    allocations = [
        r
        for r in csv_rows(OUT / "supporting-print-allocations.csv")
        if r["event"] in eligible
    ]
    printed_ids = set()
    leg_lots = Counter()
    for piece in allocations:
        tid = piece["trade_id"]
        assert tid not in printed_ids
        printed_ids.add(tid)
        assert piece["aggressor"] != piece["resting_side"]
        assert D(piece["through_px"]) < D(piece["resting_bid"])
        assert D(piece["trade_ts"]) > D(piece["arrival"])
        leg_lots[piece["ticker"], piece["resting_side"]] += D(piece["allocated_qty"])

    cash = Counter()
    cents_in = cents_out = both_net = residual = 0
    for r in terms:
        for side in ("yes", "no"):
            paid, received = D(r[side + "_cost"]), D(r[side + "_payout"])
            fill = r[side + "_filled"] == "True"
            assert fill == (leg_lots[r["ticker"], side] == 1)
            assert D(r[side + "_fee"]) == 0
            assert received == (
                (
                    D(r["yes_settlement_cents"])
                    if side == "yes"
                    else 100 - D(r["yes_settlement_cents"])
                )
                if fill
                else 0
            )
            assert paid == (D(r[side + "_bid"]) if fill else 0)
            cents_in += paid
            cents_out += received
            cash[r["event"]] += received - paid
        if r["category"] == "both":
            both_net += D(r["gross_payout"]) - D(r["gross_cost"])
        else:
            residual += D(r["gross_payout"]) - D(r["gross_cost"])
    assert (len(events), len(terms), cents_in, cents_out, both_net, residual) == (
        27,
        122,
        10937,
        10800,
        409,
        -546,
    )
    assert all(cash[r["event"]] == D(r["combined_net"]) for r in events)
    assert (
        sum(cash.values())
        == sum(D(r["combined_net"]) for r in csv_rows(OUT / "dates.csv"))
        == -137
    )
    return {
        "events": len(events),
        "terms": len(terms),
        "completed_cohort_allocation_ids": len(printed_ids),
        "total_cost_cents": int(cents_in),
        "total_payout_cents": int(cents_out),
        "combined_net_cents": int(sum(cash.values())),
    }


def raw_responses(portable, directory):
    for key, ref in portable["requests"].items():
        path = directory / (key + ".json.gz")
        if ref["path"] == "/historical/cutoff":
            frozen = directory / (key + "." + ref["file_sha256"] + ".json.gz")
            if frozen.exists():
                path = frozen
        assert sha256(path.read_bytes()).hexdigest() == ref["file_sha256"]
        yield ref, load(path)


def check_sources():
    data = load(OUT / "exit-inputs.json.gz")
    directory = ROOT / "data/raw/edge-search-mention-exit"
    events = csv_rows(OUT / "exit-checkpoints.csv")
    lookup = {r["ticker"]: r for r in events}
    quotes, tapes = {}, {}
    for request, raw in raw_responses(data, directory):
        route, params = request["path"], request["params"]
        if route == "/historical/cutoff":
            assert raw == data["cutoff"]
            continue
        if route == "/markets/candlesticks":
            assert (
                params["period_interval"] == 1
                and params["end_ts"] - params["start_ts"] == 60
            )
            for ticker in params["market_tickers"].split(","):
                bar = [
                    q
                    for group in raw["markets"]
                    if group["market_ticker"] == ticker
                    for q in group["candlesticks"]
                    if q["end_period_ts"] == int(lookup[ticker]["D"])
                ]
                assert len(bar) <= 1 and ticker not in quotes
                quotes[ticker] = bar[0] if bar else None
        elif route == "/markets/trades":
            ticker = params["ticker"]
            assert not raw["cursor"] and ticker not in tapes
            start = int(lookup[ticker]["D"])
            assert params["min_ts"] <= start and params["max_ts"] >= start + 15
            tapes[ticker] = [
                q
                for q in raw["trades"]
                if start
                < datetime.fromisoformat(q["created_time"]).timestamp()
                <= start + 15
            ]
        else:
            raise ValueError(route)
    assert set(tapes) == set(quotes) == set(lookup)
    assert sum(map(len, tapes.values())) == 0
    states = Counter()
    total_mark, total_fee = D(0), D(0)
    for ticker, candle in quotes.items():
        r = lookup[ticker]
        if candle is None:
            assert r["quote_status"] == "missing minute"
        else:
            bid = D(candle["yes_bid"]["close_dollars"]) * 100
            ask = D(candle["yes_ask"]["close_dollars"]) * 100
            assert 0 < bid < ask < 100
            active = D(candle["volume_fp"]) > 0 or any(
                D(candle[s]["high_dollars"]) != D(candle[s]["low_dollars"])
                for s in ("yes_bid", "yes_ask")
            )
            assert r["quote_status"] == (
                "fresh two-sided" if active else "inactive quote"
            )
            if active:
                exit_price = bid if r["side"] == "yes" else 100 - ask
                f = (D(".07") * exit_price * (100 - exit_price) / 100).quantize(
                    D(".01"), rounding=ROUND_CEILING
                )
                assert f == D(r["dated_taker_fee"])
                mark = exit_price - D(r["entry"]) - f - D(r["dated_entry_fee"])
                assert mark == D(r["displayed_quote_roundtrip_cents"])
                total_mark += mark
                total_fee += f
        states[r["quote_status"]] += 1
    assert states == {"fresh two-sided": 50, "inactive quote": 20, "missing minute": 52}
    assert (total_mark, total_fee) == (D("-344.68"), D("73.68"))
    quantity = load(OUT / "quantity-flag-inputs.json.gz")
    qraw = list(raw_responses(quantity, ROOT / "data/raw/edge-search-mention-quantity"))
    assert len(qraw) == 4
    for ref, raw in qraw:
        if ref["path"] == "/historical/cutoff":
            assert raw == quantity["cutoff"]
            continue
        assert ref["path"] == "/markets/trades" and not raw["cursor"]
        ticker = ref["params"]["ticker"]
        item = next(x for x in quantity["flagged"] if x["order"]["ticker"] == ticker)
        ids = {
            r["trade_id"]
            for r in raw["trades"]
            if item["order"]["placed"]
            < datetime.fromisoformat(r["created_time"]).timestamp()
            <= min(
                datetime.fromisoformat(item["market"]["close_time"]).timestamp(),
                datetime.fromisoformat("2026-12-07T23:46:17+00:00").timestamp(),
            )
        }
        assert ids == {r["id"] for r in item["tape"]}
    return {
        "exit_cache_hashes": len(data["requests"]),
        "quantity_cache_hashes": len(qraw),
        "exit_tickers": len(tapes),
        "exit_all_15s_prints": sum(map(len, tapes.values())),
        "exit_state_counts": states,
        "fee_cents_fresh": str(total_fee),
        "total_net_quote_marks_cents": str(total_mark),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--raw",
        action="store_true",
        help="verify original compressed supplemental GET responses as well",
    )
    result = {"portfolio": check_ledgers()}
    if p.parse_args().raw:
        result["raw_supplemental_inputs"] = check_sources()
        dump(OUT / "independent-verification.json", result)
    print(result)
