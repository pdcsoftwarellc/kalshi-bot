"""Economic effect of the delayed tape confirmation on already executed IOC orders."""

import argparse
import csv
import hashlib

import numpy as np

from research.edge_search_120.c_public import ROOT, dump, load
from research.edge_search_120.execution_audit import COLLEGE, OUT


def read_csv(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def pin_settlements():
    original = COLLEGE / "events.csv"
    known = load(OUT / "pinned_orders.json.gz")["sha256"][
        str(original.relative_to(ROOT))
    ]
    assert hashlib.sha256(original.read_bytes()).hexdigest() == known
    included = {r["event"] for r in read_csv(OUT / "taker_events.csv")}
    fields = ("event", "date", "ticker", "payout", "taker_net", "disposition")
    records = {
        r["event"]: {k: r[k] for k in fields}
        for r in read_csv(original)
        if r["event"] in included
    }
    assert set(records) == included
    dump(
        OUT / "economic_settlements.json.gz",
        {"rows": records, "original_sha256": known},
    )


def audit():
    records = load(OUT / "economic_settlements.json.gz")["rows"]
    submitted = read_csv(OUT / "taker_events.csv")
    rows = []
    for order in submitted:
        r = records[order["event"]]
        assert r["ticker"] == order["ticker"] and r["disposition"] == "accepted settled"
        cost = float(order["actual_avg_price"]) + float(order["dated_fee"])
        net = float(r["payout"]) - cost
        assert abs(net - float(r["taker_net"])) < 1e-7
        included = bool(int(order["tape_positive"]))
        qty = float(order["actual_fill_qty"])
        rows.append(
            {
                "event": r["event"],
                "date": r["date"],
                "quantity": qty,
                "delayed_proxy": included,
                "cost_cents_per_contract": cost,
                "payout_cents_per_contract": float(r["payout"]),
                "actual_net": net,
                "admitted_net": net if included else 0,
            }
        )
    assert len(rows) == len({r["event"] for r in rows}) == 235
    with (OUT / "economic_effect.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    result = {}
    for label, subset in (
        ("all", rows),
        ("tape_positive", [r for r in rows if r["delayed_proxy"]]),
        ("tape_negative", [r for r in rows if not r["delayed_proxy"]]),
    ):
        net = sum(r["actual_net"] for r in subset)
        cost = sum(r["cost_cents_per_contract"] for r in subset)
        result[label] = {
            "orders": len(subset),
            "dates": len({r["date"] for r in subset}),
            "one_contract_net_cents": net,
            "one_contract_cost_cents": cost,
            "cents_per_filled_order": net / len(subset),
            "return_on_one_contract_cost_pct": 100 * net / cost,
            "actual_contracts": sum(r["quantity"] for r in subset),
            "actual_quantity_net_cents": round(
                sum(r["quantity"] * r["actual_net"] for r in subset), 6
            ),
            "actual_quantity_cost_cents": round(
                sum(r["quantity"] * r["cost_cents_per_contract"] for r in subset), 6
            ),
        }
    days = sorted({r["date"] for r in rows})
    by_date = np.zeros((len(days), 4))
    for r in rows:
        by_date[days.index(r["date"])] += [
            1,
            r["actual_net"],
            r["admitted_net"],
            r["admitted_net"] - r["actual_net"],
        ]
    picks = np.random.default_rng(20261208).integers(0, len(days), (20000, len(days)))
    chosen = by_date[picks].sum(axis=1)
    means = by_date.sum(axis=0)[1:] / len(rows)
    bands = np.percentile(chosen[:, 1:] / chosen[:, :1], [2.5, 97.5], axis=0)
    for name, mean, band in zip(
        ("actual", "late_tape", "late_minus_actual"), means, bands.T, strict=True
    ):
        result[name + "_per_submitted_order"] = {
            "cents": float(mean),
            "exploratory_95_date_band": band.tolist(),
        }
    dump(OUT / "economic_effect.json", result)
    print(result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--pin", action="store_true")
    if cli.parse_args().pin:
        pin_settlements()
    audit()
