"""Independent, read-only audit of the fixed after-Q3 pairs and two minute closes."""

import argparse
import base64
from functools import lru_cache
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent
ROOT = HERE.parents[3]
RAW = ROOT / "data/raw/nba-threes-history-quotes"
MODES = ("active_two_sided", "two_sided_including_stationary", "valid_asks_only")
EXCLUDED = {"1628398", "1631170"}


@lru_cache(maxsize=1)
def original_evidence():
    return json.loads(gzip.decompress((HERE / "source-evidence.json.gz").read_bytes()))


def original_bytes(path):
    return base64.b64decode(
        original_evidence()[str(path.relative_to(ROOT))], validate=True
    )


def load(p):
    return json.loads(
        gzip.decompress(original_bytes(p)) if p.suffix == ".gz" else original_bytes(p),
        parse_float=Decimal,
    )


def save(p, data):
    raw = (
        json.dumps(
            data, indent=None if p.suffix == ".gz" else 2, sort_keys=True, default=str
        )
        + "\n"
    ).encode()
    p.write_bytes(gzip.compress(raw, mtime=0) if p.suffix == ".gz" else raw)


def verify_batch(plans, bars):
    req = load(STUDY / "candles-requests.json.gz")["requests"]
    reconstructed = {g: {t: {} for t in rows} for g, rows in bars.items()}
    all_slots = {
        g: {p[k] for p in v["pairs"] for k in ("points", "threes")}
        for g, v in plans.items()
    }
    requested = defaultdict(set)
    n = 0
    for key, r in req.items():
        f = RAW / (key + ".json.gz")
        raw = gzip.decompress(original_bytes(f))
        assert hashlib.sha256(raw).hexdigest() == r["sha256"]
        if r["path"] != "/markets/candlesticks":
            assert r["path"] == "/historical/cutoff"
            continue
        n += 1
        params = r["params"]
        targets = params["market_tickers"].split(",")
        games = {t.split("-")[1] for t in targets}
        assert len(games) == 1
        g = next(iter(games))
        requested[g].update(targets)
        body = json.loads(raw, parse_float=Decimal)
        t0 = plans[g]["decision"]
        t1 = plans[g]["arrival"]
        assert params["period_interval"] == 1 and params["end_ts"] == t1
        for row in body["markets"]:
            ticker = row["market_ticker"]
            assert ticker in targets
            for bar in row["candlesticks"]:
                end = bar["end_period_ts"]
                if end not in (t0, t1):
                    continue
                values = [end]
                for side in ("yes_bid", "yes_ask"):
                    block = bar.get(side) or {}
                    for field in ("close", "low", "high"):
                        dollar = block.get(field + "_dollars")
                        legacy = block.get(field)
                        value = (
                            100 * Decimal(dollar)
                            if dollar is not None
                            else (
                                100 * Decimal(legacy)
                                if isinstance(legacy, str)
                                else legacy
                            )
                        )
                        values.append(value)
                values.append(
                    Decimal(str(bar.get("volume_fp", bar.get("volume", 0)) or 0))
                )
                existing = reconstructed[g][ticker].setdefault(end, values)
                assert existing == values
    for g, tickers in all_slots.items():
        assert requested.get(g, set()) == tickers
        assert set(bars[g]) == tickers
        for t in tickers:
            assert sorted(reconstructed[g][t].values()) == sorted(bars[g][t])
    return dict(
        batch_pages=n,
        hashed_requests=len(req),
        distinct_tickers=sum(len(v) for v in all_slots.values()),
        compact_bars=sum(len(v) for g in reconstructed.values() for v in g.values()),
    )


def fee(market, terms, at, cents):
    waived = market["fee_waiver_expiration_time"]
    if waived and datetime.fromisoformat(waived).timestamp() > at:
        return Decimal(0)
    # Both complete series histories and their applicable event overrides are explicitly empty in this dataset.
    event = market["event_ticker"]
    series = event.split("-")[0]
    f = terms[series]
    assert (
        f["changes"] == [] and terms["overrides"] == [] and f["fee_type"] == "quadratic"
    )
    dollars = cents / 100
    fee_dollars = (
        Decimal(".07") * Decimal(str(f["fee_multiplier"])) * dollars * (1 - dollars)
    )
    return (fee_dollars * 100).quantize(Decimal(".01"), rounding=ROUND_CEILING)


def arm(market, terms, at, row):
    if row is None:
        return dict(
            present=False,
            price=None,
            bid=None,
            fee=None,
            cost=None,
            two=False,
            motion=False,
            active=False,
        )
    assert at == row[0]
    _, bid, low_bid, high_bid, ask, low_ask, high_ask, vol = row
    valid = ask is not None and 0 < ask < 100
    c = Decimal(ask) if valid else None
    two = bool(valid and bid is not None and 0 < bid < ask)
    changes = any(
        lo is not None and hi is not None and hi != lo
        for lo, hi in ((low_bid, high_bid), (low_ask, high_ask))
    )
    f = fee(market, terms, at, c) if valid else None
    return dict(
        present=True,
        price=c,
        bid=bid,
        fee=f,
        cost=c + f if valid else None,
        two=two,
        motion=bool(vol > 0 or changes),
        active=bool(two and (vol > 0 or changes)),
    )


def both(left, right):
    priced = left["cost"] is not None and right["cost"] is not None
    return dict(
        both_candles=left["present"] and right["present"],
        points_ask=left["price"],
        three_ask=right["price"],
        points_bid=left["bid"],
        three_bid=right["bid"],
        points_fee=left["fee"],
        three_fee=right["fee"],
        both_motion=left["motion"] and right["motion"],
        active_two_sided=left["active"] and right["active"],
        two_sided_including_stationary=left["two"] and right["two"],
        valid_asks_only=priced,
        saving=right["cost"] - left["cost"] if priced else None,
    )


def describe(rows):
    out = {}
    for mode in MODES:
        section = {}
        for timekey in ("decision", "arrival"):
            quoted = [r for r in rows if r[timekey][mode]]
            signals = [r for r in quoted if r[timekey]["saving"] >= 3]
            ordered = sorted(
                quoted, key=lambda r: (-r[timekey]["saving"], r["points"], r["threes"])
            )
            section[timekey] = dict(
                quoted_pairs=len(quoted),
                quoted_games=len({r["game"] for r in quoted}),
                signals=len(signals),
                signal_games=len({r["game"] for r in signals}),
                best_examples=[
                    dict(
                        game=r["game"],
                        player=r["player"],
                        points=r["points"],
                        threes=r["threes"],
                        quote=r[timekey],
                    )
                    for r in ordered[:3]
                ],
            )
        dec = [r for r in rows if r["decision"][mode] and r["decision"]["saving"] >= 3]
        ranked = sorted(
            dec, key=lambda r: (-r["decision"]["saving"], r["points"], r["threes"])
        )
        selected = {}
        for r in ranked:
            selected.setdefault(r["game"], r)
        same = lambda r: r["arrival"][mode] and r["arrival"]["saving"] >= 3
        section.update(
            same_pair_repeat_any=sum(same(r) for r in dec),
            picks_at_decision=len(selected),
            same_selected_repeat=sum(same(r) for r in selected.values()),
        )
        out[mode] = section
    out["unquoted_bid_diagnostic"] = {}
    for kind in ("decision", "arrival"):
        counts = Counter()
        for r in rows:
            q = r[kind]
            if not q["valid_asks_only"] or q["two_sided_including_stationary"]:
                continue
            missing = any(
                b is None or b <= 0 for b in (q["points_bid"], q["three_bid"])
            )
            crossed = any(
                b is not None and b >= a
                for b, a in (
                    (q["points_bid"], q["points_ask"]),
                    (q["three_bid"], q["three_ask"]),
                )
            )
            counts["valid_asks_without_valid_bids"] += 1
            if q["saving"] >= 3:
                counts["extra_signals_relative_to_all_two_sided"] += 1
                reason = (
                    "missing_or_zero_bid"
                    if missing and not crossed
                    else "crossed_or_locked_bid"
                    if crossed and not missing
                    else "missing_and_crossed_bids"
                )
                counts["signals_" + reason] += 1
                if missing and not crossed and q["both_motion"]:
                    counts["signals_missing_bid_only_with_both_arms_moving"] += 1
        out["unquoted_bid_diagnostic"][kind] = dict(counts)
    pay = Counter()
    for r in rows:
        a, b = r["points_payout"], r["threes_payout"]
        if a is None or b is None:
            pay["unknown"] += 1
            continue
        pay["graded"] += 1
        pay["points_greater" if a > b else "points_smaller" if a < b else "equal"] += 1
        pay["any_fractional"] += a not in (0, 100) or b not in (0, 100)
        pay["both_100"] += a == 100 and b == 100
        pay["both_0"] += a == 0 and b == 0
    out["settlements"] = dict(pay)
    out["rows"] = len(rows)
    out["game_denominator"] = len({r["game"] for r in rows})
    out["both_candles_by_time"] = {
        k: sum(r[k]["both_candles"] for r in rows) for k in ("decision", "arrival")
    }
    return out


def run(check_raw):
    plan = load(STUDY / "plan.json.gz")
    bars = load(STUDY / "bars.json.gz")
    terms = load(STUDY / "fees.json")
    boards = load(STUDY / "markets/boards.json.gz")
    markets = {r["ticker"]: r for b in boards.values() for r in b["markets"]}
    raw_info = verify_batch(plan, bars) if check_raw else None
    ledger = []
    for game, group in sorted(plan.items()):
        ticks = {t: {r[0]: r for r in rows} for t, rows in bars[game].items()}
        for pair in group["pairs"]:
            p = pair["points"]
            t = pair["threes"]
            included = not (game == "26NOV27MILDET" and str(pair["nba_id"]) in EXCLUDED)
            assert p in ticks and t in ticks
            pm, tm = markets[p], markets[t]
            assert (pm["player_uuid"], pm["team_uuid"]) == (
                tm["player_uuid"],
                tm["team_uuid"],
            )
            strict_open = all(
                datetime.fromisoformat(m["open_time"]).timestamp()
                < group["decision"]
                < datetime.fromisoformat(m["close_time"]).timestamp()
                for m in (pm, tm)
            )
            payout = lambda m: (
                100 * Decimal(m["settlement_value_dollars"])
                if m["settlement_value_dollars"] is not None
                else None
            )
            row = dict(
                game=game,
                player=pair["player"],
                nba_id=pair["nba_id"],
                points=p,
                threes=t,
                source_agreement=included,
                strict_open=strict_open,
                primary=included and strict_open,
                points_payout=payout(pm),
                threes_payout=payout(tm),
            )
            for kind in ("decision", "arrival"):
                at = group[kind]
                pquote = arm(pm, terms, at, ticks[p].get(at))
                tquote = arm(tm, terms, at, ticks[t].get(at))
                row[kind] = both(pquote, tquote)
            ledger.append(row)
    assert (
        len(ledger) == 6075
        and sum(r["source_agreement"] for r in ledger) == 6066
        and sum(r["primary"] for r in ledger) == 6063
    )
    summary = dict(
        all_collected=describe(ledger),
        non_strict_open_sensitivity=describe(
            [r for r in ledger if r["source_agreement"]]
        ),
        primary=describe([r for r in ledger if r["primary"]]),
        excluded_pairs=len(ledger) - sum(r["primary"] for r in ledger),
        source_hashes={
            str(p.relative_to(STUDY)): hashlib.sha256(original_bytes(p)).hexdigest()
            for p in (
                STUDY / "plan.json.gz",
                STUDY / "bars.json.gz",
                STUDY / "fees.json",
                STUDY / "markets/boards.json.gz",
                STUDY / "candles-requests.json.gz",
            )
        },
    )
    save(HERE / "pairs.json.gz", ledger)
    save(HERE / "summary.json", summary)
    if check_raw:
        save(HERE / "raw-batch-check.json", raw_info)
    for mode in MODES:
        sub = summary["primary"][mode]
        print(
            mode,
            *[
                (
                    k,
                    sub[k]["quoted_pairs"],
                    sub[k]["signals"],
                    sub[k]["best_examples"][0]["quote"]["saving"]
                    if sub[k]["best_examples"]
                    else None,
                )
                for k in ("decision", "arrival")
            ],
            sub["same_selected_repeat"],
        )
    print(raw_info)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-raw", action="store_true")
    run(parser.parse_args().verify_raw)
