"""Offline economic replay and coverage audit for both frozen observed-temperature hypotheses."""

import csv
import math
from collections import Counter, defaultdict
from datetime import datetime
from statistics import NormalDist

import numpy as np

from research.edge_discovery.inventory import ROOT, dt
from research.edge_discovery.rules import fee
from research.edge_search_120.b_common import (
    FIRST,
    LAST,
    OUT,
    SERIES,
    SPLIT,
    dump,
    load,
    sha,
    utc,
)
from research.edge_search_120.b_coverage_replay import audit as audit_coverage
from research.edge_search_120.b_public import choose, choose_control, quote_data


def write_csv(p, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with p.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def leg(e, t, source, at, fees, market):
    if not t:
        return {"status": "no selected contract"}
    q, status = quote_data(source["decision"].get(t), at)
    out = {"ticker": t, "status": status}
    if not q:
        # An active minute with an explicit YES bid of zero means no positive
        # YES bid, hence no offered NO contract within the 98-cent limit.
        b = source["decision"].get(t) or {}
        if b.get("active") and b.get("bid") == 0:
            out.update(status="observed no positive YES bid", pnl=0.0, stress=0.0)
        return out
    f = fee(fees, e, at, q["ask"], False)
    out.update(ask=q["ask"], bid=q["bid"], spread=q["spread"], fee=f)
    if f is None:
        return dict(out, status="unresolved dated fee")
    limit = q["ask"] + f
    if limit > 98:
        return dict(out, status="known above cost cap", pnl=0.0, stress=0.0)
    arrival, arrstatus = quote_data(source["arrival"].get(t), at + 60)
    if not arrival:
        b = source["arrival"].get(t) or {}
        if b.get("active") and b.get("bid") == 0:
            return dict(out, status="observed no offer at arrival", pnl=0.0, stress=0.0)
        return dict(out, status="arrival " + arrstatus)
    a = arrival["ask"]
    af = fee(fees, e, at + 60, a, False)
    out.update(
        arrival_ask=a,
        arrival_bid=arrival["bid"],
        arrival_spread=arrival["spread"],
        arrival_fee=af,
    )
    if af is None:
        return dict(out, status="unresolved arrival fee")
    if a + af > limit + 1e-8:
        return dict(out, status="arrival exceeded limit", pnl=0.0, stress=0.0)
    if t not in source["prints"]:
        return dict(out, status="missing requested tape")
    prints = source["prints"][t]
    valid = [
        p
        for p in prints
        if at + 60 < p["ts"] <= at + 120
        and p["side"] == "no"
        and not p["block"]
        and p["no"] <= a
    ]
    total = sum(float(p["size"]) for p in valid)
    out.update(postarrival_prints=len(prints), qualifying_volume=total)
    if total < 1:
        return dict(out, status="corroboration miss", pnl=0.0, stress=0.0)
    if market["settlement_value_dollars"] is None:
        return dict(out, status="unresolved settlement")
    cost = a + af
    outcome = 100 - 100 * float(market["settlement_value_dollars"])
    adverse = a + 1
    adverse_fee = fee(fees, e, at + 60, adverse, False)
    return dict(
        out,
        status="archive-supported estimate",
        cost=round(cost, 6),
        payout=round(outcome, 6),
        pnl=round(outcome - cost, 6),
        stress=round(outcome - adverse - adverse_fee, 6),
        qualifying_ids=" ".join(p["id"] for p in valid),
    )


def summarize(vals):
    if not vals:
        return {
            "events": 0,
            "dates": 0,
            "mean": None,
            "adjusted_ci": None,
            "remove_best": None,
        }
    groups = defaultdict(list)
    for d, x in vals:
        groups[d].append(x)
    tot = float(sum(x for _, x in vals))
    n = len(vals)
    out = {
        "events": n,
        "dates": len(groups),
        "mean": round(tot / n, 6),
        "adjusted_ci": None,
        "remove_best": round((tot - max(x for _, x in vals)) / (n - 1), 6)
        if n > 1
        else None,
    }
    if len(groups) >= 2:
        gs = [groups[d] for d in sorted(groups)]
        nn = np.array([len(v) for v in gs])
        sm = np.array([sum(v) for v in gs])
        boot = np.random.default_rng(20261208).integers(
            0, len(gs), size=(30000, len(gs))
        )
        out["adjusted_ci"] = [
            round(float(x), 6)
            for x in np.percentile(
                sm[boot].sum(axis=1) / nn[boot].sum(axis=1), [0.3125, 99.6875]
            )
        ]
    return out


def power(vals):
    if len(vals) < 2:
        return None
    groups = defaultdict(list)
    for d, x in vals:
        groups[d].append(x)
    if len(groups) < 2:
        return None
    n = len(vals)
    k = len(groups)
    mu = sum(x for _, x in vals) / n
    influence = [sum(x - mu for x in v) / (n / k) for v in groups.values()]
    variance = float(np.var(influence, ddof=1))
    if variance <= 0:
        return None
    z = NormalDist().inv_cdf(1 - 0.05 / 8 / 2) + NormalDist().inv_cdf(0.8)
    dates = math.ceil(z * z * variance)
    return {
        "development_events": n,
        "development_dates": k,
        "date_influence_sd": math.sqrt(variance),
        "dates_for_1c_80pct": dates,
        "events_at_dev_density": math.ceil(dates * n / k),
    }


def scoring(rows, kind, split, label):
    group = [r for r in rows if r["kind"] == kind and r["split"] == split]
    eligible = [
        r
        for r in group
        if r["eligible"] and (label == "issue clock" or r["timing_verified"])
    ]
    paired = [
        r
        for r in eligible
        if r.get("control_ticker")
        and r.get("candidate_pnl") is not None
        and r.get("control_pnl") is not None
    ]
    cobs = [r for r in eligible if r.get("candidate_pnl") is not None]
    cvals = [(r["date"], r["candidate_pnl"]) for r in cobs]
    pvals = [(r["date"], r["candidate_pnl"] - r["control_pnl"]) for r in paired]
    fills = [r for r in cobs if r.get("candidate_cost") is not None]
    cost = sum(r["candidate_cost"] for r in fills)
    supported = sum(r["candidate_pnl"] for r in fills)
    days_elapsed = len({r["date"] for r in group})
    count = Counter(r["candidate_status"] for r in eligible)
    matches = sum(bool(r.get("control_ticker")) for r in eligible)
    entry_decisions = sum(
        r.get("candidate_ask") is not None
        and r.get("candidate_fee") is not None
        and r["candidate_ask"] + r["candidate_fee"] <= 98
        for r in eligible
    )
    in_cap_arrivals = sum(
        r.get("candidate_status")
        in (
            "corroboration miss",
            "archive-supported estimate",
            "missing requested tape",
            "unresolved settlement",
        )
        for r in eligible
    )
    return {
        "kind": kind,
        "split": split,
        "timing": label,
        "city_days": len(group),
        "calendar_days": days_elapsed,
        "valid_weather": sum(bool(r["source_available"]) for r in group),
        "preprice_eligible": len(eligible),
        "eligible_dates": len({r["date"] for r in eligible}),
        "candidate_status": dict(count),
        "decision_passed": entry_decisions,
        "fresh_incap_arrival_after_eligible_decision": in_cap_arrivals,
        "fresh_incap_arrival_but_no_corroborating_print": count["corroboration miss"],
        "other_attainable_strike_fresh_at_decision": sum(
            r.get("other_fresh_at_decision", 0) > 0 for r in eligible
        ),
        "matches": matches,
        "match_rate": matches / entry_decisions if entry_decisions else None,
        "fills": len(fills),
        "fills_per_month": round(len(fills) * 30.4375 / days_elapsed, 3),
        "fee_inclusive_return": round(supported / cost, 6) if cost else None,
        "candidate_known": summarize(cvals),
        "paired": summarize(pvals),
        "candidate_1c_worse": summarize(
            [(r["date"], r["candidate_stress"]) for r in cobs]
        ),
        "paired_1c_worse": summarize(
            [(r["date"], r["candidate_stress"] - r["control_stress"]) for r in paired]
        ),
        "paired_power_from_dev": power(pvals) if split == "development" else None,
        "supported_pnl_cents": round(supported, 6),
        "known_cents_per_all_eligible_from_supported": round(
            supported / len(eligible), 6
        )
        if eligible
        else None,
        "tape_covered": sum(r.get("all_window_trades") is not None for r in eligible),
        "windows_with_any_postarrival_trade": sum(
            r.get("all_window_trades", 0) > 0
            for r in eligible
            if r.get("all_window_trades") is not None
        ),
        "windows_with_any_no_buy": sum(bool(r.get("any_no_buy")) for r in eligible),
        "windows_with_1lot_no_buy_within_cap": sum(
            bool(r.get("could_support_cap_from_tape")) for r in eligible
        ),
    }


def run():
    pinfile = OUT / "pinned-inputs.json"
    if pinfile.exists():
        pinned = load(pinfile)
        for filename, digest in pinned["inputs_sha256"].items():
            assert sha(OUT / filename) == digest, (
                "Pinned input has changed: " + filename
            )
        assert (
            sha(ROOT / "research/edge_search_120/b_protocol.md")
            == pinned["protocol_sha256"]
        )
    wx = load(OUT / "weather-inputs.json.gz")
    ls = load(OUT / "listings.json.gz")
    prices = load(OUT / "quote-inputs.json.gz")
    receipts = load(OUT / "receipt-inputs.json.gz")
    tape = load(OUT / "candidate-window-tape.json.gz")
    supplier = load(OUT / "twc-audit-inputs.json.gz")
    hour = load(OUT / "individual-candles.json.gz")
    prior = load(OUT / "prior-weather-audit.json.gz")
    rows = []
    for e, w in sorted(wx.items()):
        ms = ls["markets"][e]
        r = prices[e]
        fees = ls["fees"]
        at = w["decision"]
        bounds, t, status = choose(e, w, ms)
        assert (status, t) == (r["status"], r["ticker"])
        ds = datetime.strptime(e.split("-")[1], "%y%b%d").date()
        receipt = receipts.get(e)
        obs = w.get("obs") or {}
        verified = bool(
            (receipt and receipt["indexed"] <= at) if w["kind"] == "B1" else obs
        )
        record = {
            "event": e,
            "kind": w["kind"],
            "series": e.split("-")[0],
            "date": str(ds),
            "split": "later" if ds >= SPLIT else "development",
            "station": w["station"],
            "listed_outcomes": len(ms),
            "source_available": bool(obs),
            "eligible": status == "eligible",
            "status": status,
            "timing_verified": verified,
            "decision_utc": utc(at) if at else None,
            "arrival_utc": utc(at + 60) if at else None,
            "obs_product": obs.get("product"),
            "obs_raw": obs.get("raw"),
            "observed_or_issue_utc": utc(obs.get("issue") or obs["observed"])
            if obs
            else None,
            "observed_value_f": obs.get("maximum", obs.get("min_F")),
            "spot_f": obs.get("spot_F"),
            "receipt_utc": receipt["date_utc"]
            if receipt
            else (utc(obs["received"]) if "received" in obs else None),
            "receipt_url": receipt.get("url") if receipt else None,
            "candidate_status": status,
            "candidate_ticker": t,
            "candidate_ask": None,
            "candidate_fee": None,
            "candidate_arrival_ask": None,
            "candidate_cost": None,
            "candidate_pnl": None,
            "candidate_stress": None,
            "control_ticker": None,
            "control_status": "candidate did not pass decision quote and cost checks",
            "control_ask": None,
            "control_fee": None,
            "control_arrival_ask": None,
            "control_cost": None,
            "control_pnl": None,
            "control_stress": None,
        }
        vendor = supplier[str(ds)].get(w["station"][1:], {})
        if vendor:
            assert vendor["cli_id"] == w["station"][1:] and vendor[
                "twc_report_date"
            ] == str(ds)
        record["twc_current_value"] = vendor.get(
            "max_f" if w["kind"] == "B1" else "min_f"
        )
        record["twc_current_status"] = vendor.get("status")
        first = w.get("first_final_cli") or {}
        record["first_final_cli"] = first.get(
            "maximum" if w["kind"] == "B1" else "minimum"
        )
        record["first_final_product"] = first.get("product")
        v = next(iter(ms.values()))["expiration_value"] if ms else None
        record["exchange_expiration_value"] = v
        final = w.get("final_cli") or {}
        record["final_cli"] = final.get("maximum" if w["kind"] == "B1" else "minimum")
        record["final_cli_product"] = final.get("product")
        if final and ms:
            settlement = min(dt(m["settlement_ts"]) for m in ms.values())
            record["final_cli_issued_utc"] = utc(final["issue"])
            record["first_exchange_grade_utc"] = utc(settlement)
            record["final_cli_before_exchange"] = final["issue"] <= settlement
        winners = [
            m
            for m in ms.values()
            if m["settlement_value_dollars"] is not None
            and float(m["settlement_value_dollars"]) == 1
        ]
        record["winning_strike"] = winners[0]["ticker"] if len(winners) == 1 else None
        if record["final_cli"] is not None and len(winners) == 1:
            from research.edge_search_120.b_public import threshold

            interval = threshold(winners[0], SERIES[e.split("-")[0]], w["kind"], ds)
            if interval:
                lo, hi = interval
                value = record["twc_current_value"]
                record["twc_current_in_settled_band"] = (
                    None
                    if value is None
                    else (lo is None or lo <= value) and (hi is None or value <= hi)
                )
                record["official_in_settled_band"] = (
                    lo is None or lo <= record["final_cli"]
                ) and (hi is None or record["final_cli"] <= hi)
        if t:
            record.update(
                bound_low=bounds[t][0],
                bound_high=bounds[t][1],
                selected_no_payout=round(
                    100 * (1 - float(ms[t]["settlement_value_dollars"])), 6
                )
                if ms[t]["settlement_value_dollars"] is not None
                else None,
            )
            cand = leg(e, t, r, at, fees, ms[t])
            record.update({"candidate_" + k: v for k, v in cand.items()})
            for phase in ("decision", "arrival"):
                bar = r[phase].get(t) or {}
                record.update(
                    {
                        phase + "_batch_bar_utc": utc(bar["end"]) if bar else None,
                        phase + "_batch_yes_bid": bar.get("bid"),
                        phase + "_batch_yes_ask": bar.get("ask"),
                        phase + "_batch_activity": bar.get("active"),
                    }
                )
            record["other_fresh_at_decision"] = sum(
                quote_data(b, at)[0] is not None
                for tick, b in r["decision"].items()
                if tick != t
            )
            if e in hour:
                individual = hour[e]
                assert t == individual["ticker"] and at == individual["decision"]
                for phase, end in (("decision", at), ("arrival", at + 60)):
                    bar = next((b for b in individual["bars"] if b["end"] == end), {})
                    record.update(
                        {
                            phase + "_individual_bar_utc": utc(bar["end"])
                            if bar
                            else None,
                            phase + "_individual_yes_bid": bar.get("yes_bid"),
                            phase + "_individual_yes_ask": bar.get("yes_ask"),
                            phase + "_individual_activity": bar.get("activity"),
                            phase + "_individual_allin_no_ask": bar.get("cost"),
                        }
                    )
                old = prior[e]
                proof = old["earliest_prior_proof"]
                old_quote = old["last_earlier_qualifying_quote"]
                record["prior_threshold_receipt_utc"] = (
                    proof["receipt_utc"] if proof else None
                )
                record["previous_incap_quote_utc"] = (
                    utc(old_quote["end"]) if old_quote else None
                )
                record["previous_incap_no_ask"] = (
                    old_quote["no_ask"] if old_quote else None
                )
                record["previous_incap_allin_cost"] = (
                    old_quote["cost"] if old_quote else None
                )
            ctrl = r.get("control")
            if (
                cand.get("ask") is not None
                and cand.get("fee") is not None
                and cand["ask"] + cand["fee"] <= 98
            ):
                record["control_status"] = "no comparable decision quote"
            if ctrl:
                assert ctrl == choose_control(
                    w["kind"], obs, bounds, r["decision"], at, t
                )
                record.update(
                    {
                        "control_" + k: v
                        for k, v in leg(e, ctrl, r, at, fees, ms[ctrl]).items()
                    }
                )
            window = [
                p for p in tape[e] if at + 60 < p["ts"] <= at + 120 and not p["block"]
            ]
            buys = [p for p in window if p["side"] == "no"]
            valid = [
                p
                for p in buys
                if (f := fee(fees, e, at + 60, p["no"], False)) is not None
                and p["no"] + f <= 98
            ]
            record.update(
                all_window_trades=len(window),
                any_no_buy=bool(buys),
                best_window_no_buy=min((p["no"] for p in buys), default=None),
                cap_eligible_volume=sum(float(p["size"]) for p in valid),
                could_support_cap_from_tape=sum(float(p["size"]) for p in valid) >= 1.0,
            )
        rows.append(record)
    assert len(rows) == 638 and len({r["event"] for r in rows}) == 638
    write_csv(OUT / "event-ledger.csv", rows)
    scores = [
        scoring(rows, k, s, l)
        for k in ("B1", "B2")
        for s in ("development", "later")
        for l in (
            ("issue clock", "verified receipt") if k == "B1" else ("verified receipt",)
        )
    ]
    dump(OUT / "scores.json", scores)
    inventory = [
        {"kind": k, "series": s, "date": d, "eligibility": st, "count": n}
        for (k, s, d, st), n in sorted(
            Counter(
                (r["kind"], r["series"], r["date"], r["status"]) for r in rows
            ).items()
        )
    ]
    write_csv(OUT / "coverage.csv", inventory)
    readme = {
        "snapshot": "169e1c8d",
        "inclusive_dates": [str(FIRST), str(LAST)],
        "split": str(SPLIT),
        "asof_utc": "2026-12-07T23:46:17Z",
        "protocol_sha256": sha(ROOT / "research/edge_search_120/b_protocol.md"),
        "offline_inputs": {
            p.name: sha(p)
            for p in sorted(OUT.glob("*"))
            if p.is_file()
            and (
                p.suffix == ".gz"
                or p.name
                in (
                    "contract-source.json",
                    "weather-sources.json",
                    "provenance.json",
                    "depth-access.json",
                    "pinned-inputs.json",
                )
            )
        },
        "source_contract_sha256": load(OUT / "contract-source.json")["sha256"],
        "sources": {
            "terms": "https://assets.kalshi.com/contract_terms/GLOBALTEMPERATURE.pdf",
            "cutoff": ls["cutoff"],
            "climate_day": "https://www.weather.gov/media/asos/aum-toc.pdf",
            "weather_publication": "https://mesonet.agron.iastate.edu/nws/text.php",
            "bot_relays": "https://mesonet.agron.iastate.edu/projects/iembot/",
            "madis": "https://madis.ncep.noaa.gov/madis_metar.shtml",
            "awc": "https://aviationweather.gov/data/api/",
            "twc": "https://weather.com/kalshi",
            "fee_rounding": "https://docs.kalshi.com/getting_started/fee_rounding",
            "order_book": "https://docs.kalshi.com/getting_started/orderbook_responses",
        },
        "size": "Direct target depth unavailable. Minute candles contain prices and volume but no displayed size.",
        "heartbeats": "The owned sports recorder sampled game listings. No target weather-book heartbeat was available. An absent archive minute has unknown quote state.",
    }
    dump(OUT / "manifest.json", readme)
    audit_coverage()
    for s in scores:
        print(
            s["kind"],
            s["split"],
            s["timing"],
            s["preprice_eligible"],
            s["candidate_status"],
            s["fills"],
            s["matches"],
            s["windows_with_1lot_no_buy_within_cap"],
        )


if __name__ == "__main__":
    run()
