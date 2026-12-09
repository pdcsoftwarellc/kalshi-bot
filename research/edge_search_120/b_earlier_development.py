"""Measure earlier availability of the eventual B1 NO rung, on development dates only."""

import argparse
import csv
import math
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from urllib.parse import urlencode

import httpx

from research.edge_discovery.inventory import ROOT, dt
from research.edge_discovery.rules import fee
from research.edge_search_120.b_common import CACHE, FIRST, SPLIT, dump, load, sha, utc
from research.edge_search_120.b_prior_weather import STANDARD, to_f
from research.edge_search_120.c1_backfill import candles, trades
from research.edge_search_120.c_public import Public

BASE = ROOT / "research/results/edge-search-120/b_weather"
OUT = ROOT / "research/results/edge-search-120/b_early_development"
AWC = "https://aviationweather.gov/api/data/metar"


def source_rows():
    # Only dated development rows can enter any source or price request.
    with (BASE / "event-ledger.csv").open() as fp:
        return {
            r["event"]: r
            for r in csv.DictReader(fp)
            if str(FIRST) <= r["date"] < str(SPLIT)
            and r["kind"] == "B1"
            and r["eligible"] == "True"
            and r["timing_verified"] == "True"
        }


def read_day(client, day, params):
    path = CACHE / "early/development" / (day + "-awc.json.gz")
    if not path.exists():
        for i in range(6):
            response = client.get(AWC, params=params)
            if response.status_code == 400 and "up to 30 days" in response.text:
                dump(path, {"unavailable": response.json()})
                break
            if response.status_code == 429 or response.status_code >= 500:
                time.sleep(2**i)
                continue
            response.raise_for_status()
            dump(path, response.json() if response.content else [])
            break
        else:
            raise RuntimeError("AWC source exhausted retries")
        time.sleep(0.85)
    return load(path), {
        "url": AWC + "?" + urlencode(params),
        "response_sha256": sha(path),
    }


def sources():
    cohort = source_rows()
    dates = defaultdict(list)
    for e, r in cohort.items():
        dates[r["date"]].append(e)
    assert len(cohort) == 248 and len(dates) == 44
    evidence = {}
    refs = {}
    with httpx.Client(
        timeout=25,
        headers={"User-Agent": "KalshiBot public station history research/1.0"},
    ) as client:
        for day, events in sorted(dates.items()):
            last = 3600 * math.ceil(
                max(dt(cohort[e]["observed_or_issue_utc"]) for e in events) / 3600
            )
            midnight = {}
            for e in events:
                st = cohort[e]["station"][1:]
                z = timezone(timedelta(hours=STANDARD[st]))
                midnight[e] = datetime.fromisoformat(day).replace(tzinfo=z).timestamp()
            params = {
                "date": utc(last).replace("+00:00", "Z"),
                "ids": ",".join(sorted({cohort[e]["station"] for e in events})),
                "hours": math.ceil((last - min(midnight.values())) / 3600) + 1,
                "format": "json",
            }
            resp, ref = read_day(client, day, params)
            if isinstance(resp, dict) and "unavailable" in resp:
                refs[day] = dict(ref, unavailable=resp["unavailable"])
                resp = []
            else:
                refs[day] = dict(
                    ref, returned=len(resp), station_count=len(params["ids"].split(","))
                )
            if len(resp) >= 400:
                raise ValueError(
                    "Possible AWC server row cap; subdivide the date before using it."
                )
            for e in sorted(events):
                r = cohort[e]
                reports = []
                usable = []
                for v in resp:
                    if v["icaoId"] != r["station"] or v["metarType"] not in (
                        "METAR",
                        "SPECI",
                    ):
                        continue
                    seen = dt(v["receiptTime"])
                    obs = v["obsTime"]
                    if (
                        not midnight[e]
                        <= obs
                        <= seen
                        <= dt(r["observed_or_issue_utc"]) - 900
                    ):
                        continue
                    raw = v["rawOb"].rstrip("=")
                    if " COR " in (" " + raw + " ") or " RMK " not in raw:
                        continue
                    rem = raw.partition(" RMK ")[2]
                    spot = re.findall(r"(?:^|\s)T([01]\d{3})[01]\d{3}(?=\s|$)", rem)
                    ext = re.findall(r"(?:^|\s)1([01]\d{3})(?=\s|$)", rem)
                    vals = {}
                    if len(spot) == 1:
                        vals["spot"] = to_f(spot[0])
                    if len(ext) == 1 and midnight[e] <= obs - 21600:
                        vals["six_hour_high"] = to_f(ext[0])
                    if not vals:
                        continue
                    usable.append(seen)
                    if max(vals.values()) >= float(r["bound_high"]) + 2:
                        reports.append(
                            {
                                "received": seen,
                                "observed": obs,
                                "raw": raw,
                                "values": vals,
                            }
                        )
                reports.sort(key=lambda x: (x["received"], x["observed"], x["raw"]))
                source = reports[0] if reports else None
                evidence[e] = {
                    "city": r["station"],
                    "ingest_source": "AWC"
                    if "unavailable" not in refs[day]
                    else "needs older MADIS",
                    "target_date": day,
                    "event": e,
                    "eventual_ticker": r["candidate_ticker"],
                    "bound_high": int(r["bound_high"]),
                    "minimum_proving_high_f": int(r["bound_high"]) + 2,
                    "afternoon_issue": dt(r["observed_or_issue_utc"]),
                    "available_reports": len(usable),
                    "earliest_available_report": min(usable, default=None),
                    "earlier_reports_proving_boundary": len(reports),
                    "first_proof": source,
                    "decision": math.ceil((source["received"] + 300) / 60) * 60
                    if source
                    else None,
                }
    dump(OUT / "development-sources.json.gz", evidence)
    dump(OUT / "source-requests.json.gz", refs)
    print(
        "events and earlier proofs",
        len(evidence),
        sum(bool(v["first_proof"]) for v in evidence.values()),
        flush=True,
    )


def market_data():
    source = load(OUT / "complete-development-sources.json.gz")
    listings = load(BASE / "listings.json.gz")["markets"]
    by_minute = defaultdict(list)
    rows = {}
    for e, s in source.items():
        t = s["eventual_ticker"]
        at = s["decision"]
        m = listings[e][t]
        row = rows[e] = {
            "ticker": t,
            "decision": at,
            "open_time": m["open_time"],
            "close_time": m["close_time"],
        }
        if not at:
            row["availability"] = "earlier proof missing"
        elif at < dt(m["open_time"]):
            row["availability"] = "market unopened at early decision"
        elif at + 120 >= dt(m["close_time"]):
            row["availability"] = "market closed for early execution window"
        else:
            row["availability"] = "open"
            by_minute[at].append(e)
    api = Public(CACHE / "early/kalshi")
    try:
        for at, events in sorted(by_minute.items()):
            ms = [listings[e][rows[e]["ticker"]] for e in events]
            data = candles(api, ms, at, at + 60)
            for e in events:
                r = rows[e]
                t = r["ticker"]
                bars = data.get(t, {})
                r.update(
                    decision_bar=bars.get(str(at)),
                    arrival_bar=bars.get(str(at + 60)),
                    tape=trades(api, t, at + 60, at + 120),
                )
    finally:
        api.client.close()
    dump(OUT / "development-exchange.json.gz", rows)
    dump(OUT / "exchange-requests.json.gz", {"cutoff": api.cut, "requests": api.refs})
    print(
        "early minutes",
        len(by_minute),
        "city-events",
        sum(map(len, by_minute.values())),
        flush=True,
    )


def replay():
    s = load(OUT / "complete-development-sources.json.gz")
    x = load(OUT / "development-exchange.json.gz")
    fees = load(BASE / "listings.json.gz")["fees"]
    rows = []
    totals = Counter()
    for e, r in sorted(s.items()):
        m = x[e]
        at = m["decision"]
        assert at == r["decision"] and m["ticker"] == r["eventual_ticker"], (
            "Reacquire quote windows for changed source clocks"
        )
        assert str(FIRST) <= r["target_date"] < str(SPLIT)
        if at:
            proof = r["first_proof"]
            local_standard = timezone(timedelta(hours=STANDARD[r["city"][1:]]))
            midnight = (
                datetime.fromisoformat(r["target_date"])
                .replace(tzinfo=local_standard)
                .timestamp()
            )
            assert (
                midnight
                <= proof["observed"]
                <= proof["received"]
                <= r["afternoon_issue"] - 900
            )
            assert at == 60 * math.ceil((proof["received"] + 300) / 60)
            assert max(proof["values"].values()) >= r["minimum_proving_high_f"]
        row = {
            "event": e,
            "date": r["target_date"],
            "city": r["city"],
            "eventual_ticker": r["eventual_ticker"],
            "hindsight_upper_bound": r["bound_high"],
            "earlier_source_utc": utc(r["first_proof"]["received"]) if at else None,
            "afternoon_issue_utc": utc(r["afternoon_issue"]),
            "usable_prior_reports": r["available_reports"],
            "ingest_source": r["ingest_source"],
            "usable_indexed_reports_on_older_dates": r.get("index_usable_reports"),
            "early_arrival_utc": utc(at + 60) if at else None,
            "proving_measurement": (
                ",".join(
                    sorted(
                        k
                        for k, val in r["first_proof"]["values"].items()
                        if val >= r["minimum_proving_high_f"]
                    )
                )
                if at
                else None
            ),
            "observed_earlier_utc": utc(r["first_proof"]["observed"]) if at else None,
            "early_decision_utc": utc(at) if at else None,
            "status": m["availability"],
        }
        totals[m["availability"]] += 1
        if m["availability"] == "open":
            valid = False
            orig = None
            arr = None
            for phase, when in (("decision", at), ("arrival", at + 60)):
                b = m[phase + "_bar"] or {}
                assert not b or b["end"] == when
                a, bid = b.get("ask"), b.get("bid")
                complete = a is not None and bid is not None and 0 < bid < a < 100
                ask = round(100 - bid, 6) if complete else None
                charge = fee(fees, e, when, ask, False) if ask else None
                cost = ask + charge if charge is not None else None
                fresh = bool(complete and b.get("active"))
                cap = cost is not None and cost <= 98
                row.update(
                    {
                        phase + "_bar": bool(b),
                        phase + "_yes_bid": bid,
                        phase + "_yes_ask": a,
                        phase + "_two_sided": complete,
                        phase + "_fresh": fresh,
                        phase + "_no_ask": ask,
                        phase + "_all_in": cost,
                    }
                )
                for key, v in (
                    ("any_bar", bool(b)),
                    ("any_active_bar", bool(b and b["active"])),
                    ("zero_yes_bid_one_yes_ask", bid == 0 and a == 1),
                    ("two_sided", complete),
                    ("two_sided_in_cap", cap),
                    ("fresh", fresh),
                    ("fresh_in_cap", fresh and cap),
                ):
                    totals[phase + "_" + key] += v
                if phase == "decision":
                    orig = cost if fresh and cap else None
                else:
                    arr = ask
                    valid = orig is not None and fresh and cap and cost <= orig + 1e-8
            tape = m["tape"]
            assert len({p["id"] for p in tape}) == len(tape)
            buy = [
                p
                for p in tape
                if at + 60 < p["ts"] <= at + 120
                and p["block"] is False
                and p["side"] == "no"
            ]
            assert all(at + 60 < p["ts"] <= at + 120 for p in tape)
            cap_vol = sum(
                float(p["size"])
                for p in buy
                if p["no"] + fee(fees, e, p["ts"], p["no"], False) <= 98
            )
            matched = sum(
                float(p["size"]) for p in buy if arr is not None and p["no"] <= arr
            )
            row.update(
                all_window_trades=len(tape),
                no_aggressor_prints=len(buy),
                no_bought_in_cap_volume=cap_vol,
                eligible_quotes_both_endpoints=valid,
                matched_volume_if_arrival_ask=matched,
                quote_and_tape=valid and matched >= 1,
            )
            totals["any_trade"] += bool(tape)
            totals["total_nonblock_trades"] += sum(p["block"] is False for p in tape)
            totals["total_yes_buys_at_one_cent"] += sum(
                p["block"] is False and p["side"] == "yes" and p["yes"] == 1
                for p in tape
            )
            totals["any_no_aggressor_print"] += bool(buy)
            totals["tape_1lot_incap_ignoring_quotes"] += cap_vol >= 1
            totals["both_quotes_fresh_incap_no_chase"] += valid
            totals["quote_and_tape_1lot"] += valid and matched >= 1
        rows.append(row)
    with (OUT / "availability.csv").open("w", newline="") as fp:
        writer = csv.DictWriter(
            fp, fieldnames=list(dict.fromkeys(k for row in rows for k in row))
        )
        writer.writeheader()
        writer.writerows(rows)
    inp = {v.name: sha(v) for v in OUT.glob("*.gz")}
    early = [r for r in s.values() if r["first_proof"]]
    minutes = sorted(
        (r["afternoon_issue"] - r["first_proof"]["received"]) / 60 for r in early
    )
    dates = len({r["target_date"] for r in early})
    dump(
        OUT / "summary.json",
        {
            "cohort": len(rows),
            "dates_with_earlier_proof": dates,
            "lead_minutes_min_median_max": [min(minutes), median(minutes), max(minutes)]
            if minutes
            else None,
            "upstream_b1_ledger_sha256": sha(BASE / "event-ledger.csv"),
            "counters": dict(totals),
            "input_sha256": inp,
            "method_sha256": sha(
                ROOT / "research/edge_search_120/b_earlier_development.md"
            ),
        },
    )
    print(dict(totals))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("sources", "quotes", "replay"))
    {"sources": sources, "quotes": market_data, "replay": replay}[
        parser.parse_args().stage
    ]()
