"""Independent arithmetic, eligibility and grouped uncertainty checks on D's results."""

import csv
from collections import Counter, defaultdict
from datetime import date
from decimal import ROUND_CEILING, Decimal

import numpy as np

from research.edge_search_120.c_public import ROOT, dump, load, timestamp

D = Decimal
BASE = ROOT / "research/results/edge-search-120"


def cash_basis(cents, multiplier):
    price = D(str(cents))
    raw = price + D(".07") * multiplier * price * (1 - price / 100)
    return raw.quantize(D(".01"), rounding=ROUND_CEILING)


def forecast(fixtures, match, branch):
    if branch == "D2":
        try:
            odds = [D(x) for x in match["odds"]]
            if any(not v.is_finite() or v <= 1 for v in odds):
                return None
        except (ArithmeticError, ValueError, TypeError):
            return None
        implied = [1 / x for x in odds]
        return 100 * implied[1] / sum(implied)
    history = sorted(
        (
            x
            for x in fixtures
            if x["result"] in ("H", "A", "D") and x["dt"] <= match["dt"] - 604800
        ),
        key=lambda x: x["dt"],
    )
    league = [
        x["result"] == "D" for x in history if x["dt"] >= match["dt"] - 365 * 86400
    ]
    clubs = [
        [x["result"] == "D" for x in history if club in (x["home"], x["away"])][-20:]
        for club in (match["home"], match["away"])
    ]
    if not league or min(map(len, clubs)) < 10:
        return None
    draws = sum(sum(vals) for vals in clubs)
    return (
        100 * (draws + 40 * D(sum(league)) / len(league)) / (sum(map(len, clubs)) + 40)
    )


def summarize(rows, first, last):
    first, last = date.fromisoformat(first), date.fromisoformat(last)
    counts = np.zeros(((last - first).days + 1, 4))
    pairs = [r for r in rows if r["difference"]]
    for r in pairs:
        i = (date.fromisoformat(r["date"]) - first).days
        counts[i] += [
            1,
            float(r["candidate"]),
            float(r["control"]),
            float(r["difference"]),
        ]
    result = {
        "universe": len(rows),
        "eligible": sum(bool(r["trigger"]) for r in rows),
        "paired": len(pairs),
        "date_count": len({r["date"] for r in pairs}),
        "supported_candidate_fills": sum(int(r["candidate_fills"]) for r in pairs),
        "supported_control_fills": sum(int(r["control_fills"]) for r in pairs),
    }
    if not pairs:
        return result
    result["means"] = (counts.sum(0)[1:] / len(pairs)).tolist()
    if result["date_count"] < 2:
        return result
    generator = np.random.default_rng(41196)
    for block_length, name in [(1, "date_99_375"), (3, "three_date_99_375")]:
        n = len(counts)
        starts = generator.integers(
            0, n, (50000, (n + block_length - 1) // block_length)
        )
        ids = (starts[:, :, None] + np.arange(block_length)) % n
        agg = counts[ids.reshape(len(ids), -1)[:, :n]].sum(1)
        agg = agg[agg[:, 0] > 0]
        result[name] = (
            np.quantile(agg[:, 1:] / agg[:, :1], [0.003125, 0.996875], axis=0)
            .round(5)
            .tolist()
        )
    return result


def main():
    work = BASE / "d_soccer"
    with (work / "events.csv").open() as f:
        ledger = list(csv.DictReader(f))
    markets = load(work / "inventory.json.gz")
    fixtures = load(work / "fixtures.json.gz")["divisions"]
    by_club_pair = {
        (div, r["date"], r["home"], r["away"]): r
        for div, season in fixtures.items()
        for r in season
    }
    quotes = load(work / "quotes.json.gz")["rows"]
    trades = load(work / "tape.json.gz")["rows"]
    schedule = load(work / "schedule_evidence.json.gz")["claims"]
    primary = load(work / "metrics.json")
    cases = Counter()
    known = defaultdict(list)
    for r in ledger:
        if not r["home"]:
            continue
        rule, div = r["rule"], r["division"]
        case = by_club_pair[div, r["date"], r["home"], r["away"]]
        mode = forecast(fixtures[div], case, rule)
        if mode is None:
            assert not r["fair_cents"]
            continue
        assert abs(mode - D(r["fair_cents"])) < D("1e-8")
        at = int(r["decision"])
        assert at == int(case["dt"]) // 60 * 60 + (-1800 if rule == "D1" else 300)
        sch = schedule.get("|".join([div, r["home"], r["away"]]), {})
        if r["standalone_grade"] == "True":
            assert (
                rule == "D1"
                and sch["last_commit_ts"] <= at
                and sch["known_start"] == case["dt"]
            )
        if not r["trigger"]:
            continue
        m = markets["markets"][r["event"]]
        key = r["ticker"] + "|" + str(at)
        q = quotes[key]["bars"]
        book = q[str(at)]
        assert book["active"] and 0 < book["bid"] <= book["ask"] < 100
        series = markets["fees"][r["event"].split("-")[0]]
        changes = sorted(
            (c for c in series["changes"] if timestamp(c["scheduled_ts"]) <= at),
            key=lambda c: c["scheduled_ts"],
        )
        schedule_at_time = changes[-1] if changes else series
        assert schedule_at_time["fee_type"] in {
            "quadratic",
            "quadratic_with_maker_fees",
        }
        assert not [
            o for o in markets["fees"]["overrides"] if o["event_ticker"] == r["event"]
        ]
        mult = D(str(schedule_at_time["fee_multiplier"]))

        price = cash_basis(book["ask"], mult)
        chosen = mode - price >= 3
        assert (r["trigger"] == "True") == chosen
        cases["eligible_" + rule] += 1
        if not r["difference"]:
            if not chosen:
                assert D(r["candidate"]) == 0
            continue
        arr = q[str(at + 60)]
        assert arr["active"] and 0 < arr["bid"] <= arr["ask"] < 100
        volume = D(0)
        if arr["ask"] <= book["ask"]:
            ids = {}
            for t in trades[key]:
                assert at + 60 < t["time"] <= at + 75
                if t["id"] in ids:
                    assert ids[t["id"]] == t
                    continue
                ids[t["id"]] = t
                if (
                    t["block"] is False
                    and t["side"] == "yes"
                    and D(str(t["yes"])).quantize(D(".00001")) <= D(str(arr["ask"]))
                ):
                    volume += D(t["size"])
        fill = volume >= 1
        assert int(r["control_fills"]) == fill and int(r["candidate_fills"]) == (
            fill and chosen
        )
        if fill:
            net = 100 * D(m["settlement_value_dollars"]) - cash_basis(arr["ask"], mult)
        else:
            net = D(0)
        candidate = net if chosen else D(0)
        assert abs(D(r["control"]) - net) < D("1e-8")
        assert abs(D(r["candidate"]) - candidate) < D("1e-8")
        assert abs(D(r["difference"]) - (candidate - net)) < D("1e-8")
        known[rule].append(r)
    checked = {}
    for rule in ("D1", "D2"):
        rows = [
            r
            for r in ledger
            if r["rule"] == rule and "2026-11-26" <= r["date"] <= "2026-12-07"
        ]
        for label, group in [
            ("later_temporal", rows),
            (
                "later_source_verified",
                [r for r in rows if r["standalone_grade"] == "True"],
            ),
        ]:
            check = summarize(group, "2026-11-26", "2026-12-07")
            p = primary[rule][label]
            assert (
                check["paired"] == p["paired_events"]
                and check["universe"] == p["universe_events"]
            )
            if check["paired"]:
                assert (
                    check["supported_candidate_fills"] == p["candidate_fills"]
                    and check["supported_control_fills"] == p["control_fills"]
                )
                for n, field in enumerate(
                    ["candidate_mean", "control_mean", "diff_mean"]
                ):
                    assert abs(check["means"][n] - p[field]) < 1e-8
            checked[rule + "_" + label] = check
    dump(
        BASE / "c_inventory/independent_soccer.json",
        {
            "full_rows": len(ledger),
            "checked": checked,
            "eligible": cases,
            "all_scored_rows": {rule: len(v) for rule, v in known.items()},
        },
    )
    print(checked)


if __name__ == "__main__":
    main()
