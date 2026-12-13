"""Explain the calendar replay and check the 2025 ATP/WTA listings."""

import argparse
import gzip
import hashlib
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import re
from statistics import median

import numpy as np

from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import SNAP, dt, dump, sha
from research.tennis_calendar import (
    CACHE,
    OUT,
    OUTPUTS,
    SERIES,
    day,
    evaluate_with_retry,
    player_history,
    recent_winner_side,
    roster,
    state_at,
)

OUTDIR = OUT / "summer-attribution"
PRIOR = OUTDIR / "matches-2025.jsonl.gz"
START25 = dt("2025-07-01T00:00:00Z")
END25 = dt("2025-12-10T00:00:00Z")


class FrozenListings(Public):
    """Read only the market requests from the original study's manifest."""

    def __init__(self):
        self.manifest = json.loads((CACHE / "request-manifest.json").read_bytes())
        self.cut = self.get("/historical/cutoff")

    def get(self, path, **params):
        key = hashlib.sha256(json.dumps([path, params], sort_keys=True).encode()).hexdigest()
        record = self.manifest[key]
        root = CACHE if record["source"] == "public" else SNAP / "raw/cost-research-v1"
        content = (root / (key + ".json")).read_bytes()
        assert hashlib.sha256(content).hexdigest() == record["sha256"]
        return json.loads(content)


def collect_prior():
    OUTDIR.mkdir(parents=True, exist_ok=True)
    listings = FrozenListings()
    rows = [r for s in SERIES[:2] for r in roster(listings, s) if r["opened"] < END25]
    history = player_history(rows)
    candidates = []
    for r in sorted(rows, key=lambda x: (x["opened"], x["event"])):
        gate = r["opened"] + 1800
        if not START25 <= r["opened"] or gate >= min(r["closed"], END25):
            continue
        side = recent_winner_side([state_at(history, p, gate) for p in r["ids"]], gate)
        if side:
            candidates.append(dict(r, gate_side=side))
    cache = CACHE.parent / "tennis-summer-attribution-20261210"
    api = Public(cache, min_interval=0.32)
    try:
        fees = json.loads((OUT / "coverage.json").read_bytes())["fees"]
        events = {r["event"] for r in candidates}
        fees["overrides"] = [
            r
            for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
            if r["event_ticker"] in events
        ]
        print(f"{len(candidates)} qualifying openings in July–December 9, 2025", flush=True)
        tmp = PRIOR.with_suffix(".tmp")
        with ThreadPoolExecutor(max_workers=4) as pool, gzip.open(tmp, "wt") as file:
            for i, row in enumerate(
                pool.map(lambda r: evaluate_with_retry(api, r, history, fees), candidates), 1
            ):
                assert "at" not in row or row["at"] < END25
                file.write(json.dumps(row, sort_keys=True) + "\n")
                if i % 75 == 0:
                    print(f"{i}/{len(candidates)} matches", flush=True)
        tmp.replace(PRIOR)
        dump(
            OUTDIR / "coverage-2025.json",
            dict(
                sample=len(candidates),
                matches_sha256=sha(PRIOR),
                all_openings=sum(START25 <= r["opened"] < END25 for r in rows),
                fees=fees,
            ),
        )
        dump(cache / "requests.json", api.requests)
    finally:
        api.client.close()


def fixture_metadata(listings):
    """Index both contracts; player history timestamps are the later settlement of the pair."""
    events = defaultdict(dict)
    for req in listings.manifest.values():
        if req["path"] not in ("/markets", "/historical/markets"):
            continue
        for m in listings.get(req["path"], **req["params"])["markets"]:
            player = (m.get("custom_strike") or {}).get("tennis_competitor")
            if player:
                events[m["event_ticker"]][player] = (
                    m["yes_sub_title"],
                    m["rules_primary"],
                    m.get("settlement_ts"),
                )
    last = defaultdict(list)
    for event, players in events.items():
        if len(players) == 2 and all(p[2] for p in players.values()):
            t = max(dt(p[2]) for p in players.values())
            for player in players:
                last[player, t].append(event)
    return events, last


def fixture(contract):
    m = re.search(r"match in the (.+?)(?: after a ball|, then the market)", contract, re.I)
    return m.group(1) if m else None


def read_signals(path, events, last):
    output = []
    with gzip.open(path, "rt") as f:
        for line in f:
            r = json.loads(line)
            side = r.get("choices", {}).get("recent_winner")
            if side is None:
                continue
            index = int(side == "no")
            player = r["ids"][index]
            payout = r["payout"]
            if payout is not None and index:
                payout = 1 - payout
            date = day(r["at"])
            last_time = r["players"][index]["last"]
            name, terms, _ = events[r["event"]][player]
            previous = last.get((player, last_time), [])
            prior = fixture(events[previous[0]][player][1]) if len(previous) == 1 else None
            current = fixture(terms)
            classification = "unclassified"
            if current and prior:
                stage = re.search(r"\s(?:qualification|qualifying)\b", prior, re.I)
                if stage and current.casefold().startswith(prior[: stage.start()].casefold() + " round of "):
                    classification = "qualifying to main draw at same tournament"
                else:
                    classification = "other labeled transition"
            mid = (r["bid"] + r["ask"]) / 2
            mid = 100 - mid if index else mid
            legs = r["legs"][side]
            entry = legs.get("maker")
            gross = 100 * payout - entry["price"] if entry and payout is not None else None
            fee = entry["fee"] if entry else None
            output.append(
                dict(
                    date=date,
                    quarter=(int(date[5:7]) - 1) // 3 + 1,
                    selected=name,
                    series=r["series"],
                    event=r["event"],
                    midpoint=mid,
                    payout=payout,
                    mark=100 * payout - mid if payout is not None else None,
                    fill=bool(entry),
                    price=entry["price"] if entry else None,
                    fee=fee,
                    gross=gross,
                    net=gross - fee if gross is not None and fee is not None else None,
                    taker="taker" in legs,
                    prior_fixture=prior,
                    fixture=current,
                    transition=classification,
                    recent_hours=(r["at"] - last_time) / 3600,
                    opponent_hours=(r["at"] - r["players"][1 - index]["last"]) / 3600,
                )
            )
    return output


def average(rows, key):
    xs = [r[key] for r in rows if r[key] is not None]
    return sum(xs) / len(xs) if xs else None


def describe(rows):
    fills = [r for r in rows if r["fill"]]
    gross = [r for r in fills if r["gross"] is not None]
    net = [r for r in gross if r["net"] is not None]

    def pnl(group, key):
        return sum(r[key] for r in group) / 100 if group else None

    return dict(
        signals=len(rows),
        known_settlements=sum(r["payout"] is not None for r in rows),
        fills=len(fills),
        full_wins=sum(r["payout"] == 1 for r in gross),
        partial_payouts=[r["payout"] for r in gross if 0 < r["payout"] < 1],
        settled_fills=len(gross),
        fee_known_fills=len(net),
        mean_outcome=average(gross, "payout"),
        mean_price=average(gross, "price"),
        mean_fee=average(net, "fee"),
        all_mark=average(rows, "mark"),
        fill_mark=average(gross, "mark"),
        mean_net_cents=average(net, "net"),
        net_dollars=pnl(net, "net"),
        gross_dollars=pnl(gross, "gross"),
        cost_before_fees_dollars=sum(r["price"] for r in gross) / 100,
        paid_dollars=sum(r["price"] + r["fee"] for r in net) / 100 if len(net) == len(gross) else None,
        signal_recent_hours=median(r["recent_hours"] for r in rows) if rows else None,
        signal_opponent_hours=median(r["opponent_hours"] for r in rows) if rows else None,
    )


def bootstrap_gap(summer, autumn):
    rng = np.random.default_rng(20261210)

    def sample(rows):
        by_date = defaultdict(lambda: np.zeros(4))
        for r in rows:
            assert r["mark"] is not None
            by_date[r["date"]] += [r["mark"], 1, r["net"] or 0, int(r["net"] is not None)]
        a = np.stack(list(by_date.values()))
        out = a[rng.integers(len(a), size=(20000, len(a)))].sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.column_stack((out[:, 0] / out[:, 1], out[:, 2] / out[:, 3]))

    delta = sample(summer) - sample(autumn)
    return dict(
        zip(("all_mark_cents", "net_per_fill_cents"), np.nanpercentile(delta, [2.5, 97.5], axis=0).T.tolist())
    )


def matched_signals(summer, autumn):
    """Compare fills to randomly sampled signals in their tour and 10-cent midpoint band."""
    rng = np.random.default_rng(71210)
    simulations = 20000
    models = []
    for rows in (summer, autumn):
        strata = defaultdict(list)
        for r in rows:
            strata[r["series"], int(r["midpoint"] // 10)].append(r)
        sums = np.zeros(simulations)
        expected = 0.0
        fills = sum(r["fill"] for r in rows)
        for key in sorted(strata):
            group = strata[key]
            count = sum(r["fill"] for r in group)
            if not count:
                continue
            marks = np.array([r["mark"] for r in group])
            expected += count * marks.mean()
            order = rng.random((simulations, len(group))).argpartition(count - 1, axis=1)[:, :count]
            sums += marks[order].sum(axis=1)
        models.append((sums / fills, expected / fills))
    delta = models[0][0] - models[1][0]
    return dict(
        expected_mark_cents=[a[1] for a in models],
        random_gap_interval_cents=np.percentile(delta, [2.5, 97.5]).tolist(),
    )


def post_fill_prices():
    manifest = json.loads((CACHE / "focused-requests.json").read_bytes())
    trade_pages = defaultdict(list)
    for key, req in manifest.items():
        if req["path"] in ("/historical/trades", "/markets/trades"):
            root = CACHE if req["source"] == "public" else SNAP / "raw/cost-research-v1"
            trade_pages[req["params"]["ticker"]].append((root / (key + ".json"), req["sha256"]))
    quarters = defaultdict(list)
    with gzip.open(OUTPUTS["focused"] / "matches.jsonl.gz", "rt") as file:
        for line in file:
            row = json.loads(line)
            side = row.get("choices", {}).get("recent_winner")
            entry = row["legs"][side].get("maker") if side else None
            if not entry:
                continue
            trades = {}
            for path, digest in trade_pages[row["ticker"]]:
                content = path.read_bytes()
                assert hashlib.sha256(content).hexdigest() == digest
                for trade in json.loads(content)["trades"]:
                    if not trade["is_block_trade"]:
                        trades[trade["trade_id"]] = trade
            at = entry["time"]
            through, later = [], []
            for trade in trades.values():
                when = dt(trade["created_time"])
                delta = round(100 * float(trade[side + "_price_dollars"]) - entry["price"], 6)
                if when == at and trade["taker_outcome_side"] != side and delta < 0:
                    through.append(delta)
                if at + 120 <= when <= at + 300:
                    later.append(delta)
            assert through
            complete = at + 300 <= min(row["closed"], row["at"] + 1800)
            quarter = (int(day(row["at"])[5:7]) - 1) // 3 + 1
            quarters[quarter].append((min(through), complete, median(later) if complete and later else None))
    result = {}
    for quarter, obs in quarters.items():
        later = [p for _, _, p in obs if p is not None]
        result[quarter] = dict(
            fills=len(obs),
            median_through_bid_cents=median(p for p, _, _ in obs),
            complete_five_minute_windows=sum(whole for _, whole, _ in obs),
            windows_with_later_trade=len(later),
            median_later_trade_minus_bid_cents=median(later) if later else None,
        )
    return result


def analyze():
    events, last = fixture_metadata(FrozenListings())
    analysis = {}
    cohorts = {name: path / "matches.jsonl.gz" for name, path in OUTPUTS.items()}
    cohorts["2025"] = PRIOR
    for name, path in cohorts.items():
        folder = path.parent
        coverage = json.loads(
            (folder / ("coverage-2025.json" if name == "2025" else "coverage.json")).read_bytes()
        )
        assert sha(path) == coverage["matches_sha256"]
        rows = read_signals(path, events, last)
        assert len({r["event"] for r in rows}) == len(rows)
        groups = [[r for r in rows if r["quarter"] == q] for q in range(1, 5)]
        summary = {str(i): describe(g) for i, g in enumerate(groups, 1)}
        analysis[name] = {"quarters": summary}
        if name != "2025":
            metrics = json.loads((folder / "metrics.json").read_bytes())["rules"]["recent_winner"]["maker"]
            for q, label in ((3, "jul_sep"), (4, "oct_dec")):
                part = summary[str(q)]
                assert (
                    part["signals"] == metrics[label]["signals"] and part["fills"] == metrics[label]["fills"]
                )
                assert abs((part["net_dollars"] or 0) - metrics[label]["net"]) < 1e-6
        if name != "focused":
            continue
        summer, autumn = groups[2:]
        detail = analysis[name]
        detail["fills"] = [r for r in rows if r["fill"]]
        detail["major_tours"] = {
            str(i): describe([r for r in g if r["series"] in SERIES[:2]]) for i, g in enumerate(groups, 1)
        }
        detail["by_tour"] = {
            s: [describe([r for r in g if r["series"] == s]) for g in (summer, autumn)] for s in SERIES
        }
        # Symmetric two-group decomposition of the summer minus autumn mean net cents per fill.
        mix = within = 0.0
        for a, b in detail["by_tour"].values():
            pa = a["fills"] / summary["3"]["fills"]
            pb = b["fills"] / summary["4"]["fills"]
            na = a["mean_net_cents"]
            nb = b["mean_net_cents"]
            mix += (pa - pb) * (na + nb) / 2
            within += (pa + pb) * (na - nb)
        within /= 2
        assert abs(mix + within - summary["3"]["mean_net_cents"] + summary["4"]["mean_net_cents"]) < 1e-8
        detail["tour_mix_cents"] = {"composition": mix, "within_tour": within}
        detail["transitions"] = {
            key: [describe([r for r in g if r["transition"] == key]) for g in (summer, autumn)]
            for key in sorted({r["transition"] for r in rows})
        }
        detail["opponent_days_since_settlement"] = {
            label: [
                describe([r for r in g if low <= r["opponent_hours"] / 24 < high]) for g in (summer, autumn)
            ]
            for label, low, high in (
                ("3 to under 7", 3, 7),
                ("7 to under 14", 7, 14),
                ("14 or more", 14, float("inf")),
            )
        }
        detail["overlap_maker_taker"] = [sum(r["fill"] and r["taker"] for r in g) for g in (summer, autumn)]
        by_date = defaultdict(float)
        for r in summer:
            by_date[r["date"]] += r["net"] or 0
        best_date = max(by_date, key=by_date.get)
        detail["best_summer_date"] = best_date
        detail["without_best_date"] = describe([r for r in summer if r["date"] != best_date])
        detail["without_september"] = describe([r for r in summer if not r["date"].startswith("2026-09")])
        ranked = sorted((r for r in summer if r["net"] is not None), key=lambda r: -r["net"])
        top_events = {r["event"] for r in ranked[:2]}
        detail["without_two_largest_wins"] = describe([r for r in summer if r["event"] not in top_events])
        detail["gap_95"] = bootstrap_gap(summer, autumn)
        detail["matched_signals"] = matched_signals(summer, autumn)
        detail["post_fill_prices"] = post_fill_prices()
    dump(OUTDIR / "attribution.json", analysis)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect-2025", action="store_true")
    args = parser.parse_args()
    if args.collect_2025:
        collect_prior()
    else:
        analyze()
