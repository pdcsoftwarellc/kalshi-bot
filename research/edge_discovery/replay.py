"""Offline event-level replay from the pinned snapshot inventory and public response extract."""

import csv
import gzip
import json
import math
from collections import Counter, defaultdict
from statistics import NormalDist

import numpy as np

from research.current_rule_audit import metrics
from research.edge_discovery.inventory import ASOF, OUT, dt, dump, event_date, read, sha
from research.edge_discovery.rules import crossed, fee, flow, quote, selection


def split(d):
    if d <= "2026-11-30":
        return "development"
    if d <= "2026-12-06":
        return "exploratory replication"
    return "partial holdout" if d == "2026-12-07" else "future event"


def arm(status, fills=None, cost=None, pay=None):
    return {
        "status": status,
        "fills": fills,
        "cost": cost,
        "payout": pay,
        "net": round(pay - cost, 6) if pay is not None and cost is not None else None,
    }


def zero(reason):
    return arm(reason, 0, 0, 0)


def eventrow(h, e):
    date_ = event_date(e)
    return {"hypothesis": h, "event": e, "series": e.partition("-")[0], "date": date_, "split": split(date_)}


def payout(m, side):
    if m["settlement_value_dollars"] is None or not m["settlement_ts"] or dt(m["settlement_ts"]) > ASOF:
        return None
    yes = round(100 * float(m["settlement_value_dollars"]), 6)
    assert 0 <= yes <= 100
    return yes if side == "yes" else round(100 - yes, 6)


def sum_arms(arms):
    def total(key):
        values = [a[key] for a in arms]
        return round(sum(values), 6) if all(v is not None for v in values) else None

    return arm(
        ", ".join(f"{k} ({v})" for k, v in sorted(Counter(a["status"] for a in arms).items())),
        total("fills"),
        total("cost"),
        total("payout"),
    )


def nba_event(e, g, input_, fees):
    row = dict(eventrow("NBA ladder", e), **g)
    ms = {m["ticker"]: m for m in input_.get("markets", [])}
    bars = input_.get("decision", {})
    at = g["decision"]
    row.update(
        listed_strikes=len(ms),
        decision_bars=len(bars),
        missing_decision_bars=len(ms) - len(bars),
        inactive_bars=sum(not b["active"] for b in bars.values()),
        invalid_active_books=sum(bool(b["active"] and not quote(b, at)) for b in bars.values()),
        fresh_two_sided=sum(bool(quote(b, at)) for b in bars.values()),
        comparable_triples=0,
        selected=None,
        matched=None,
    )
    status = g["reason"]
    cand = ctrl = arm(status)
    if status == "ok" and ms:
        c, b, audit, status = selection(e, at, ms.values(), bars, fees)
        row.update(**audit, selected=c.get("ticker"), matched=b.get("ticker"))

        def execute(leg, label):
            if not leg:
                return arm("no price/spread match")
            t = leg["ticker"]
            arrival = input_["arrival"].get(t)
            row.update({label + "_" + k: v for k, v in leg.items() if k != "ticker"})
            row[label + "_arrival_ts"] = at + 60
            row[label + "_arrival_bar_ts"] = arrival["end"] if arrival else None
            q = quote(arrival, at + 60)
            if not q:
                return arm("missing fresh arrival ask")
            f = fee(fees, e, at + 60, q[1], False)
            row[label + "_fill_price"] = q[1]
            row[label + "_fee"] = f
            pay = payout(ms[t], "yes")
            return arm(
                "candle ask estimate" if pay is not None else "awaiting settlement",
                1,
                q[1] + f if f is not None else None,
                pay,
            )

        if status == "selected":
            cand, ctrl = execute(c, "candidate"), execute(b, "control")
        elif status == "no discount":
            cand = ctrl = zero(status)
        else:
            cand = ctrl = arm(status)
    elif status == "ok":
        status = "no listed strikes"
        cand = ctrl = arm(status)
    row.update(status=status, candidate=cand, control=ctrl)
    return row


def mention_term(e, o, rec, fees):
    row = dict(eventrow("Mentions flow", e), **o)
    row["actual_proxy_by_check"] = None
    if not rec:
        row.update(
            candidate=arm("missing market"), control=arm("missing market"), mirror=arm("missing market")
        )
        return row
    trades, m = rec["trades"], rec["market"]
    placed = o["placed"]
    close = dt(m["close_time"])
    end = min(close, ASOF)
    total, yes, passed = flow(trades, placed)
    row.update(
        prior_volume=total,
        prior_yes_volume=yes,
        passed=passed,
        expiry=close,
        settled_ts=m["settlement_ts"],
        yes_settlement_cents=payout(m, "yes"),
        trade_count=len(trades),
    )

    def rest(side, when):
        if o[side] is None or when is None:
            return arm("missing recorded bid")
        t = crossed(trades, side, o[side], when + 2, end)
        row[side + "_arrival"] = when + 2
        row[side + "_print_id"] = t["id"] if t else None
        row[side + "_print_ts"] = t["ts"] if t else None
        if not t:
            if close <= ASOF:
                return zero("observed miss")
            return arm("still resting at cutoff")
        f = fee(fees, e, t["ts"], o[side], True)
        row[side + "_fee"] = f
        pay = payout(m, side)
        return arm(
            "opposite through-print" if pay is not None else "fill awaiting settlement",
            1,
            o[side] + f if f is not None else None,
            pay,
        )

    ctrl = rest("no", placed)
    mirror = rest("yes", o["mirror_placed"])
    row["control"] = ctrl
    row["candidate"] = ctrl if passed else zero("flow skip") if passed is False else arm("unknown prior flow")
    row["mirror"] = mirror
    if o["actual_filled"] is not None:
        matched = crossed(trades, "no", o["no"], placed + 2, min(end, o["actual_checked"]))
        row["actual_proxy_by_check"] = bool(matched)
    return row


def mention_event(e, terms):
    row = eventrow("Mentions flow", e)
    for label in ("candidate", "control", "mirror"):
        row[label] = sum_arms([t[label] for t in terms])
    return dict(
        row,
        terms=len(terms),
        flow_passes=sum(t.get("passed") is True for t in terms),
        skipped_terms=sum(t.get("passed") is False for t in terms),
        status="capped placements",
    )


def flat(r):
    out = {}
    for k, v in r.items():
        if isinstance(v, dict):
            out.update({k + "_" + a: b for a, b in v.items()})
        else:
            out[k] = v
    return out


def write_csv(path, rows):
    items = list(map(flat, rows))
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=list(dict.fromkeys(k for r in items for k in r)), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(items)


def describe(rows, *, estimate_power=False):
    known = [r for r in rows if r["candidate"]["net"] is not None]
    pair = [r for r in known if r["control"]["net"] is not None]
    summary = {
        "events": len(rows),
        "candidate_known": len(known),
        "control_known": sum(r["control"]["net"] is not None for r in rows),
        "paired": len(pair),
        "paired_dates": len({r["date"] for r in pair}),
        "standalone_net_per_known_event": np.mean([r["candidate"]["net"] for r in known]) if known else None,
        "selected": sum(bool(r.get("selected")) for r in rows),
        "matched": sum(bool(r.get("matched")) for r in rows),
        "status": Counter(r["status"] for r in rows),
    }
    if not pair:
        return summary
    by_date = defaultdict(lambda: np.zeros(6))
    for r in pair:
        c, b = r["candidate"], r["control"]
        by_date[r["date"]] += [1, c["net"], b["net"], c["cost"], c["fills"], b["fills"]]
    days = np.array([by_date[k] for k in sorted(by_date)])
    n, net, ctl, cost, fills, bfills = days.sum(axis=0)
    delta = net - ctl
    top = min(pair, key=lambda r: (-r["candidate"]["net"], r["event"]))
    c, b = top["candidate"], top["control"]
    summary.update(
        net_per_event=net / n,
        paired_improvement=delta / n,
        control_net_per_event=ctl / n,
        net=net,
        control_net=ctl,
        candidate_fills=int(fills),
        control_fills=int(bfills),
        paid=cost,
        return_pct=100 * net / cost if cost else None,
        worse_net_per_event=(net - fills) / n,
        worse_paired=(delta - fills + bfills) / n,
        worse_return=100 * (net - fills) / (cost + fills) if cost + fills else None,
        best_event=top["event"],
        without_best_net=(net - c["net"]) / (n - 1) if n > 1 else None,
        without_best_paired=(delta - c["net"] + b["net"]) / (n - 1) if n > 1 else None,
        without_best_return=100 * (net - c["net"]) / (cost - c["cost"]) if cost > c["cost"] else None,
    )
    if len(days) >= 2:
        samp = days[np.random.default_rng(1207).integers(len(days), size=(5000, len(days)))].sum(axis=1)
        sample_n, cand, control, paid = samp.T[:4]
        for k, v in [
            ("net", cand / sample_n),
            ("improvement", (cand - control) / sample_n),
            ("return", 100 * cand[paid > 0] / paid[paid > 0]),
        ]:
            summary[k + "_ci97_5"] = np.percentile(v, [1.25, 98.75]).tolist() if len(v) else None
    if estimate_power and len(days) >= 2:
        # Cluster sandwich variance of the ratio of total paired dollars to event count.
        resid = days[:, 1] - days[:, 2] - days[:, 0] * delta / n
        sd = math.sqrt(np.dot(resid, resid) * len(days) / ((len(days) - 1) * n))
        z = NormalDist().inv_cdf(0.9875) + NormalDist().inv_cdf(0.80)
        summary.update(effective_sd_cents=sd, power_events=math.ceil((z * sd) ** 2) if sd > 0 else None)
    return summary


def main():
    public = json.loads(gzip.decompress((OUT / "public-inputs.json.gz").read_bytes()))
    inventory = read(OUT / "inventory.json")
    assert public["inventory_sha256"] == sha(OUT / "inventory.json")
    bench = metrics(inventory["benchmark_rows"])
    assert bench == inventory["benchmark"]
    print(
        f"Benchmark {bench['fills']}/{bench['signals']}, {bench['lift']:+.2f}%, "
        f"95% CI {bench['ci95'][0]:+.2f}% to {bench['ci95'][1]:+.2f}%"
    )
    fees = public["fees"]
    events = [nba_event(e, g, public["nba"][e], fees) for e, g in inventory["nba"].items()]
    terms = []
    for e, group in inventory["mentions"].items():
        rows = [mention_term(e, o, public["mentions"][e].get(o["ticker"]), fees) for o in group]
        for i, r in enumerate(rows, 1):
            r["placement_rank"] = i
        terms.extend(rows)
        events.append(mention_event(e, rows))
    events.sort(key=lambda r: (r["hypothesis"], r["date"], r["event"]))
    terms.sort(key=lambda r: (r["date"], r["event"], r["placement_rank"]))
    for row in events:
        candidate, control = row["candidate"], row["control"]
        complete = candidate["net"] is not None and control["net"] is not None
        row["paired_complete"] = complete
        row["paired_difference_cents"] = round(candidate["net"] - control["net"], 6) if complete else None
    write_csv(OUT / "events.csv", events)
    write_csv(OUT / "mention-terms.csv", terms)
    summary = {}
    for h in ("Mentions flow", "NBA ladder"):
        rows = [r for r in events if r["hypothesis"] == h]
        summary[h] = {
            s: describe([r for r in rows if r["split"] == s], estimate_power=s == "development")
            for s in ("development", "exploratory replication", "partial holdout", "future event")
        }
        eligible = [r for r in rows if r["split"] in ("development", "exploratory replication")]
        summary[h]["exploratory pooled"] = describe(eligible)
        summary[h]["calendar_months"] = {}
        for month in sorted({r["date"][:7] for r in rows}):
            group = [r for r in rows if r["date"].startswith(month)]
            if h == "Mentions flow":
                legs = [t for t in terms if t["date"].startswith(month)]
            else:
                legs = group
            summary[h]["calendar_months"][month] = {
                "events": len(group),
                "candidate_fill_evidence": sum(t["candidate"]["fills"] or 0 for t in legs),
                "control_fill_evidence": sum(t["control"]["fills"] or 0 for t in legs),
                "paired_completed": describe(group)["paired"],
            }
    accepted = [r for r in terms if r["actual_filled"] is not None]
    summary["execution_check"] = {
        "terms": len(accepted),
        "final": sum(r["actual_final"] for r in accepted),
        "confusion": Counter(
            f"proxy {int(r['actual_proxy_by_check'])}, actual {int(r['actual_filled'] >= 1)}"
            for r in accepted
            if r["actual_proxy_by_check"] is not None
        ),
        "missing": sum(r["actual_proxy_by_check"] is None for r in accepted),
    }
    both = [
        r
        for r in terms
        if r["split"] in ("development", "exploratory replication")
        and all(r[k]["net"] is not None for k in ("mirror", "control"))
    ]
    summary["mirror_check"] = {
        "terms": len(both),
        "events": len({r["event"] for r in both}),
        "strict_yes_net": sum(r["mirror"]["net"] for r in both),
        "strict_no_net": sum(r["control"]["net"] for r in both),
        "both_filled": sum(r["control"]["fills"] and r["mirror"]["fills"] for r in both),
        "strict_yes_fills": sum(r["mirror"]["fills"] for r in both),
        "strict_no_fills": sum(r["control"]["fills"] for r in both),
        "paper_yes_net": sum(
            (r["paper_yes_net"] or 0) for r in both if r["paper_yes"] in ("settled", "expired")
        ),
        "paper_yes_complete": sum(r["paper_yes"] in ("settled", "expired") for r in both),
    }
    passed = [t for t in both if t["passed"]]
    summary["mirror_check"]["flow_passed"] = {
        "terms": len(passed),
        "no_net": sum(t["control"]["net"] for t in passed),
        "yes_net": sum(t["mirror"]["net"] for t in passed),
        "paired_fills": sum(t["control"]["fills"] and t["mirror"]["fills"] for t in passed),
    }
    groups = defaultdict(Counter)
    for r in events:
        group = groups[(r["series"], r["date"])]
        group["events"] += 1
        group["paired_outcomes"] += int(r["candidate"]["net"] is not None and r["control"]["net"] is not None)
        for key in (
            "terms",
            "listed_strikes",
            "decision_bars",
            "fresh_two_sided",
            "three_fresh_books",
            "comparable_triples",
        ):
            if key in r:
                group[key] += r[key]
    for r in terms:
        group = groups[(r["series"], r["date"])]
        group["complete_prior_tapes"] += int(r.get("prior_volume") is not None)
        group["missing_settlements"] += int(r.get("yes_settlement_cents") is None)
        group["unique_trade_rows"] += r.get("trade_count", 0)
    dump(
        OUT / "coverage.json",
        {
            "snapshot": inventory["snapshot"],
            "asof_utc": inventory["asof_utc"],
            "cutoff": public["cutoff"],
            "inventory_sha256": public["inventory_sha256"],
            "public_bundle_sha256": sha(OUT / "public-inputs.json.gz"),
            "heartbeat_gaps_over_90s": len(inventory["gaps_over_90s"]),
            "source_requests": Counter(r["source"] for r in read(OUT / "requests.json").values()),
            "series_date": [
                dict(series=series, date=date, **vals) for (series, date), vals in sorted(groups.items())
            ],
            "event_coverage": "events.csv",
            "source_file_hashes_and_pre_backfill_inventory": "inventory.json",
        },
    )
    dump(OUT / "metrics.json", summary)
    print(
        json.dumps({h: summary[h]["exploratory pooled"] for h in ("Mentions flow", "NBA ladder")}, indent=2)
    )


if __name__ == "__main__":
    main()
