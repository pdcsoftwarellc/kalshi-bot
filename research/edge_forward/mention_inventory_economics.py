"""Offline descriptive inventory economics and fixed out-of-date spread predictions."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import tarfile
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "research/results/edge-forward/mentions-accounting-169e1c8d.tar.gz"
BUNDLE_SHA256 = "56cee13057a31dcc5fca915490c302c8f2bda00d4d668c5b9bcddf4367b88bab"
OUT = ROOT / "research/results/edge-forward/mention-inventory-economics"
HASHES = {
    "order-ledger.csv": "260e404149271e6de2d4de2c61dc54168c9cccf75c371c4525383da0ee87e9c5",
    "orders.json.gz": "2a29a5d794707b0726287373ab876105c66f4bad5df0053d9cec520e5d7688a1",
}
D = Decimal
MAX_DAY = "2026-12-06"


def inputs(bundle):
    if hashlib.sha256(bundle.read_bytes()).hexdigest() != BUNDLE_SHA256:
        raise ValueError("Historical accounting bundle SHA-256 mismatch")
    raw = {}
    with tarfile.open(bundle, "r:gz") as archive:
        for name, expected in HASHES.items():
            path = (
                "mentions-accounting/research/results/edge-forward/mentions-audit/"
                + name
            )
            with archive.extractfile(path) as member:
                raw[name] = member.read()
            if hashlib.sha256(raw[name]).hexdigest() != expected:
                raise ValueError(f"Historical member SHA-256 mismatch for {name}")
    rows = [
        r
        for r in csv.DictReader(io.StringIO(raw["order-ledger.csv"].decode()))
        if r["day"] <= MAX_DAY and r["whole_net"] != ""
    ]
    ids = {int(r["id"]) for r in rows}
    o = {
        r["id"]: r
        for r in json.loads(gzip.decompress(raw["orders.json.gz"]))
        if r["id"] in ids
    }
    assert len(ids) == 712
    groups = defaultdict(dict)
    for r in rows:
        groups[r["ticker"]][r["side"]] = r
    pairs = []
    for ticker, g in sorted(groups.items()):
        yes, no = g["yes"], g["no"]
        ys, ns = o[int(yes["id"])], o[int(no["id"])]
        assert yes["placed"] == no["placed"] and ys["spread"] == ns["spread"]
        assert yes["event"] == no["event"] and yes["day"] == no["day"]
        spread = ns["spread"]
        bid_y, bid_n = ys["price"], ns["price"]
        locked = 100 - bid_y - bid_n
        assert locked == spread - 2
        yt, nt = [
            D(r["supported_ts"]) if r["supported_ts"] else None for r in (yes, no)
        ]
        both = yt is not None and nt is not None
        first = (
            "same timestamp"
            if both and yt == nt
            else "yes"
            if yt is not None and (nt is None or yt < nt)
            else "no"
            if nt is not None
            else "neither"
        )
        net = sum(D(r["whole_net"]) for r in (no, yes))
        assert net == int(net)
        if both:
            assert net == locked and yes["support_id"] != no["support_id"]
        cost = sum(D(r["whole_entry_debit_cents"] or 0) for r in (yes, no))
        pay = sum(D(r["whole_payout_cents"] or 0) for r in (yes, no))
        assert net == pay - cost
        pairs.append(
            {
                "ticker": ticker,
                "event": no["event"],
                "day": no["day"],
                "placed": no["placed"],
                "capped": no["capped"] == "True",
                "original_rank": no["cap_rank"],
                "yes_bid": bid_y,
                "no_bid": bid_n,
                "quoted_spread": spread,
                "locked_margin": locked,
                "noncrossing": locked > 0,
                "both": both,
                "one_sided": (nt is None) != (yt is None),
                "first_side": first,
                "first_delay_sec": str(
                    min(t for t in (yt, nt) if t is not None) - D(no["arrival"])
                )
                if first != "neither"
                else None,
                "interleg_gap_sec": str(abs(yt - nt)) if both else None,
                "yes_supported_at": yes["supported_ts"],
                "no_supported_at": no["supported_ts"],
                "no_completing_print": no["support_id"],
                "yes_completing_print": yes["support_id"],
                "cost_cents": int(cost),
                "pay_cents": int(pay),
                "net_cents": int(net),
            }
        )
    assert all(p["both"] or p["one_sided"] for p in pairs) and len(pairs) == 356
    return pairs


def compact(group):
    return {
        "terms": len(group),
        "events": len({p["event"] for p in group}),
        "dates": len({p["day"] for p in group}),
        "positive": sum(p["net_cents"] > 0 for p in group),
        "zero": sum(p["net_cents"] == 0 for p in group),
        "negative": sum(p["net_cents"] < 0 for p in group),
        "dual": sum(p["both"] for p in group),
        "dual_net": sum(p["net_cents"] for p in group if p["both"]),
        "single": sum(p["one_sided"] for p in group),
        "single_net": sum(p["net_cents"] for p in group if p["one_sided"]),
        "single_gains": sum(max(p["net_cents"], 0) for p in group if p["one_sided"]),
        "single_losses": sum(-min(p["net_cents"], 0) for p in group if p["one_sided"]),
        "total_cost": sum(p["cost_cents"] for p in group),
        "net": sum(p["net_cents"] for p in group),
    }


def timing(group):
    gaps = [float(p["interleg_gap_sec"]) for p in group if p["both"]]
    return {
        "first_side": Counter(p["first_side"] for p in group),
        "dual_first_side": Counter(p["first_side"] for p in group if p["both"]),
        "adverse_first_side": Counter(
            p["first_side"] for p in group if p["one_sided"] and p["net_cents"] < 0
        ),
        "profitable_single": [
            {"ticker": p["ticker"], "side": p["first_side"], "net": p["net_cents"]}
            for p in group
            if p["one_sided"] and p["net_cents"] > 0
        ],
        "min_gap_seconds": min(gaps),
        "median_gap_seconds": median(gaps),
        "max_gap_seconds": max(gaps),
        "dual_gaps_under_2s": sum(g <= 2 for g in gaps),
    }


def target(s):
    """Ex-post number of losses needed to clear each amount, preserving any profitable single."""
    losses = sorted(-p["net_cents"] for p in s if p["one_sided"] and p["net_cents"] < 0)
    q = compact(s)
    out = []
    profitable_duals = sum(p["both"] and p["net_cents"] > 0 for p in s)
    for pct in (0, 5, 10, 20, 30):
        gross = q["dual_net"] * D(pct) / 100
        need = max(0, -q["net"] + gross)

        def crossing(xs, needed):
            run = 0
            for i, x in enumerate(xs):
                run += x
                if run >= needed:
                    return i + 1
            return None

        out.append(
            {
                "lost_dual_gross_pct": pct,
                "positive_dual_pairs": profitable_duals,
                "expected_random_profitable_pairs_skipped": pct
                * profitable_duals
                / 100,
                "foregone_dual_profit": float(gross),
                "required_adverse_cash": float(need),
                "available_adverse": len(losses),
                "gross_adverse_loss": sum(losses),
                "min_ex_post_cases": crossing(reversed(losses), need),
                "guaranteed_cases": crossing(losses, need),
                "mean_loss_cases": math.ceil(need * len(losses) / sum(losses)),
                "percentage_adverse_losses_to_avoid": float(100 * need / sum(losses)),
                "random_single_cases": math.ceil(
                    need * q["single"] / (-q["single_net"])
                ),
                "random_single_pct": float(100 * need / (-q["single_net"])),
            }
        )
    return out


def resamples(n):
    def compositions(k, total):
        if k == 1:
            yield [total]
        else:
            for i in range(total + 1):
                for tail in compositions(k - 1, total - i):
                    yield [i, *tail]

    w = np.array(list(compositions(n, n)), dtype=int)
    mass = np.array(
        [
            math.factorial(n) / math.prod(math.factorial(int(x)) for x in v) / n**n
            for v in w
        ]
    )
    assert math.isclose(sum(mass), 1)
    return w, mass


def quantile(x, prob, m):
    ranks = np.argsort(x)
    cdf = np.cumsum(m[ranks])
    return float(x[ranks[min(len(x) - 1, np.searchsorted(cdf, prob * cdf[-1]))]])


def fit_eval(pairs):
    dates = sorted({p["day"] for p in pairs})
    n = len(dates)
    groups = [[p for p in pairs if p["noncrossing"] and p["day"] == d] for d in dates]
    events = np.array(
        [len({p["event"] for p in pairs if p["day"] == d}) for d in dates]
    )
    assert n == 8

    # Each training fit needs only sums of x, y, x*x, x*y and single-sided cash.
    def sums(g):
        return [
            len(g),
            sum(p["quoted_spread"] for p in g),
            sum(p["one_sided"] for p in g),
            sum(p["quoted_spread"] ** 2 for p in g),
            sum(p["quoted_spread"] * p["one_sided"] for p in g),
            sum(p["net_cents"] for p in g if p["one_sided"]),
        ]

    byday = np.array([sums(g) for g in groups], dtype=float)
    w, mass = resamples(n)
    m = len(w)
    all_w = np.flatnonzero(np.all(w == 1, axis=1))[0]
    sufficient = w @ byday
    gain = np.zeros(m)
    economic = np.zeros(m)
    constant_economic = np.zeros(m)
    kept = np.zeros(m)
    constant_kept = np.zeros(m)
    good = np.ones(m, dtype=bool)
    predrows = []
    for j, (when, g) in enumerate(zip(dates, groups, strict=True)):
        train = sufficient - w[:, [j]] * byday[j]
        nn, sx, sy, sxx, sxy, loss = train.T
        has_variation = (nn * sxx - sx * sx) > 0
        valid = (nn > 0) & (sy > 0) & has_variation
        good &= valid | (w[:, j] == 0)
        # Values on inactive or degenerate folds are discarded before quantiles.
        safe_nn = np.maximum(nn, 1)
        slope = (nn * sxy - sx * sy) / np.where(has_variation, nn * sxx - sx * sx, 1)
        mean_y = sy / safe_nn
        mean_x = sx / safe_nn
        conditional = loss / np.maximum(sy, 1)
        x = np.array([p["quoted_spread"] for p in g])
        y = np.array([p["one_sided"] for p in g], dtype=float)
        cash = np.array([p["net_cents"] for p in g])
        margin = x - 2
        prob = np.clip(mean_y[:, None] + slope[:, None] * (x - mean_x[:, None]), 0, 1)
        brier = (mean_y[:, None] - y) ** 2 - (prob - y) ** 2
        expected = (1 - prob) * margin + prob * conditional[:, None]
        const = (1 - mean_y[:, None]) * margin + mean_y[:, None] * conditional[:, None]
        keep = expected > 0
        keep_c = const > 0
        gain += w[:, j] * brier.sum(axis=1)
        economic += w[:, j] * ((-cash) * (~keep)).sum(axis=1)
        constant_economic += w[:, j] * ((-cash) * (~keep_c)).sum(axis=1)
        kept += w[:, j] * keep.sum(axis=1)
        constant_kept += w[:, j] * keep_c.sum(axis=1)
        for i, p in enumerate(g):
            predrows.append(
                {
                    "ticker": p["ticker"],
                    "event": p["event"],
                    "day": when,
                    "spread": p["quoted_spread"],
                    "one_sided": p["one_sided"],
                    "net_cents": p["net_cents"],
                    "training_terms": int(nn[all_w]),
                    "training_risk": float(mean_y[all_w]),
                    "training_single_net": float(conditional[all_w]),
                    "slope_per_cent": float(slope[all_w]),
                    "predicted_risk": float(prob[all_w, i]),
                    "brier_gain": float(brier[all_w, i]),
                    "predicted_net": float(expected[all_w, i]),
                    "take": bool(keep[all_w, i]),
                    "cash_gain_vs_all": int(-cash[i]) if not keep[all_w, i] else 0,
                    "constant_expected_net": float(const[all_w, i]),
                    "constant_take": bool(keep_c[all_w, i]),
                }
            )
    gain /= w @ byday[:, 0]
    economic /= w @ events
    constant_economic /= w @ events
    idx = good
    assert idx[all_w]

    def metric(a):
        return {
            "estimate": float(a[all_w]),
            "simultaneous_interval": [
                quantile(a[idx], z, mass[idx]) for z in (0.00625, 0.99375)
            ],
        }

    metrics = {
        "ood_brier_gain": metric(gain),
        "ood_net_improvement_per_event": metric(economic),
        "descriptive_constant_net_improvement_per_event": float(
            constant_economic[all_w]
        ),
        "model_retained": int(kept[all_w]),
        "constant_retained": int(constant_kept[all_w]),
        "date_resamples_total": m,
        "discarded_mass": float(mass[~idx].sum()),
        "retained_resample_count": int(sum(idx)),
        "brier_model": float(
            np.mean([(p["predicted_risk"] - p["one_sided"]) ** 2 for p in predrows])
        ),
        "brier_null": float(
            np.mean([(p["training_risk"] - p["one_sided"]) ** 2 for p in predrows])
        ),
    }
    # Independently rebuild the eight point-estimate folds from raw rows without cached sufficient statistics.
    for day in dates:
        train = [p for p in pairs if p["noncrossing"] and p["day"] != day]
        tx = np.array([p["quoted_spread"] for p in train])
        ty = np.array([p["one_sided"] for p in train])
        intercept, coef = np.linalg.lstsq(
            np.c_[np.ones(len(train)), tx], ty, rcond=None
        )[0]
        single_mean = np.mean([p["net_cents"] for p in train if p["one_sided"]])
        for p in predrows:
            if p["day"] != day:
                continue
            risk = float(np.clip(intercept + coef * p["spread"], 0, 1))
            assert math.isclose(risk, p["predicted_risk"], rel_tol=1e-11, abs_tol=1e-12)
            expected = (1 - risk) * (p["spread"] - 2) + risk * single_mean
            assert math.isclose(expected, p["predicted_net"], abs_tol=1e-10)
            assert p["take"] == (expected > 0)
    assert math.isclose(
        sum(p["cash_gain_vs_all"] for p in predrows) / sum(events),
        metrics["ood_net_improvement_per_event"]["estimate"],
    )
    return metrics, predrows


def save_csv(directory, name, rows):
    with (directory / name).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(bundle=BUNDLE, output=OUT):
    pairs = inputs(bundle)
    output.mkdir(parents=True, exist_ok=True)
    summary = {
        "source_sha256": HASHES,
        "asof": "2026-12-07T23:46:17Z",
        "max_event_day_included": max(p["day"] for p in pairs),
        "excluded_new_events": True,
        "source": "mentions-accounting-169e1c8d.tar.gz",
        "source_bundle_sha256": BUNDLE_SHA256,
        "dates": sorted({p["day"] for p in pairs}),
    }
    summary["protocol_sha256"] = hashlib.sha256(
        Path(__file__).with_name("mention_inventory_economics_protocol.md").read_bytes()
    ).hexdigest()
    events = []
    days = []
    widths = []
    pred = []
    targets = []
    for name, arr in (
        ("all", pairs),
        ("first_five", [p for p in pairs if p["capped"]]),
    ):
        eligible = [p for p in arr if p["noncrossing"]]
        metrics, predrows = fit_eval(arr)
        pred.extend([dict(cohort=name, **p) for p in predrows])
        summary[name] = {
            "all_terms": compact(arr),
            "noncrossing": compact(eligible),
            "self_crossing": compact([p for p in arr if not p["noncrossing"]]),
            "timing": timing(arr),
            "model": metrics,
        }
        targets.extend([dict(cohort=name, **r) for r in target(arr)])
        for field, out in (("day", days), ("event", events), ("quoted_spread", widths)):
            for val in sorted({p[field] for p in arr}):
                g = [p for p in arr if p[field] == val]
                predictions = [
                    r
                    for r in predrows
                    if (r[field] if field in r else r["spread"]) == val
                ]
                out.append(
                    dict(
                        cohort=name,
                        group=val,
                        date=g[0]["day"] if field == "event" else "",
                        **compact(g),
                        noncrossing_terms=len(predictions),
                        noncrossing_control_net=sum(
                            r["net_cents"] for r in predictions
                        ),
                        model_net=sum(r["net_cents"] for r in predictions if r["take"]),
                        model_gain=sum(r["cash_gain_vs_all"] for r in predictions),
                    )
                )
    save_csv(output, "terms.csv", pairs)
    save_csv(output, "events.csv", events)
    save_csv(output, "dates.csv", days)
    save_csv(output, "spreads.csv", widths)
    save_csv(output, "leave-date-out.csv", pred)
    save_csv(output, "break-even.csv", targets)
    (output / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-bundle",
        type=Path,
        default=BUNDLE,
        help="pinned historical accounting archive",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUT,
        help="directory for the seven computed ledgers and summary",
    )
    args = parser.parse_args()
    main(args.source_bundle, args.output)
