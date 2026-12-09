"""Sunday daily/weekly TSA spread feasibility. Default entry point replays pinned inputs offline."""

import argparse
import csv
import gzip
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from research.edge_discovery.backfill import Public
from research.edge_discovery.inventory import ASOF, ROOT, SNAP, dt, dump, read, sha
from research.edge_discovery.rules import fee, quote

OUT = ROOT / "research/results/next-edges-tsa"
ET = ZoneInfo("America/New_York")
SERIES = ("KXTSAD", "KXTSAW")
DAY = timedelta(days=1)
HOST = "https://web.archive.org"
PAGE = "https://www.tsa.gov/travel/passenger-volumes"


def checkpoint(end):
    return int(datetime.combine(end, time(18), ET).timestamp())


def compact(market):
    keys = (
        "ticker",
        "event_ticker",
        "floor_strike",
        "strike_type",
        "open_time",
        "close_time",
        "settlement_ts",
        "settlement_value_dollars",
        "expiration_value",
        "rules_primary",
        "rules_secondary",
    )
    row = {key: market.get(key) for key in keys}
    if not row["settlement_ts"] or dt(row["settlement_ts"]) > ASOF:
        row.update(settlement_ts=None, expiration_value=None, settlement_value_dollars=None)
    return row


def owned_inventory():
    targets = defaultdict(set)
    values = defaultdict(list)
    files = {}
    count = 0
    for p in sorted((SNAP / "raw/cost-research-v1").glob("*.json")):
        count += 1
        raw = p.read_bytes()
        if b"KXTSAD-" not in raw and b"KXTSAW-" not in raw:
            continue
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            continue
        for kind in ("markets", "events", "trades", "candlesticks"):
            for m in payload.get(kind, []):
                ticker = (
                    m.get("ticker")
                    or m.get("market_ticker")
                    or m.get("event_ticker")
                    or payload.get("ticker", "")
                )
                if not ticker.startswith(("KXTSAD-", "KXTSAW-")):
                    continue
                targets[(ticker.split("-")[0], kind)].add(ticker)
                files[p.name] = hashlib.sha256(raw).hexdigest()
                if (
                    kind == "markets"
                    and ticker.startswith("KXTSAD-")
                    and m.get("settlement_ts")
                    and dt(m["settlement_ts"]) <= ASOF
                ):
                    values[m["event_ticker"]].append(m)
    inv = {
        "owned_cache_files": count,
        "matched_file_sha256": files,
        "targets": {"/".join(k): sorted(v) for k, v in targets.items()},
    }
    return inv, values


def vintage_http(cache, endpoint, **params):
    key = hashlib.sha256(json.dumps([endpoint, params], sort_keys=True).encode()).hexdigest()
    data_file = cache / (key + ".body")
    meta_file = cache / (key + ".json")
    if not data_file.exists() or not meta_file.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=20, follow_redirects=True) as client:
            result = client.get(endpoint, params=params)
            result.raise_for_status()
            data_file.write_bytes(result.content)
            dump(
                meta_file,
                {
                    "url": str(result.url),
                    "requested": endpoint,
                    "params": params,
                    "memento": result.headers.get("memento-datetime"),
                    "body_sha256": sha(data_file),
                },
            )
    meta = read(meta_file)
    assert sha(data_file) == meta["body_sha256"]
    return data_file.read_bytes(), meta


def archived_tables(cache, sundays):
    earliest, latest = min(sundays) - 7 * DAY, max(sundays)
    # CDX uses 'url' as the query-parameter name.
    body, index_meta = vintage_http(
        cache,
        HOST + "/cdx/search/cdx",
        **{
            "url": PAGE.removeprefix("https://"),
            "from": earliest.strftime("%Y%m%d"),
            "to": latest.strftime("%Y%m%d"),
            "output": "json",
            "filter": "statuscode:200",
            "fl": "timestamp,original,digest",
        },
    )
    captures = sorted(json.loads(body)[1:])
    output = {}
    for end in sundays:
        at = checkpoint(end)
        preceding = [
            r
            for r in captures
            if datetime.strptime(r[0], "%Y%m%d%H%M%S").replace(tzinfo=UTC).timestamp() <= at
        ]
        if not preceding:
            output[str(end)] = {"status": "no capture", "values": {}}
            continue
        stamp, url, digest = preceding[-1]
        html, meta = vintage_http(cache, f"{HOST}/web/{stamp}id_/{url}")
        seen = parsedate_to_datetime(meta["memento"])
        assert seen.strftime("%Y%m%d%H%M%S") == stamp and seen.timestamp() <= at
        matches = re.findall(
            r"<td[^>]*>\s*(\d{1,2}/\d{1,2}/\d{4})\s*</td>\s*<td[^>]*>\s*([\d,]+)\s*</td>",
            html.decode(),
            re.IGNORECASE,
        )
        if not matches:
            raise ValueError(f"No TSA table at {meta['url']}")
        vals = {str(datetime.strptime(d, "%m/%d/%Y").date()): int(n.replace(",", "")) for d, n in matches}
        output[str(end)] = {
            "status": "captured",
            "capture_utc": seen.isoformat(),
            "capture_url": meta["url"],
            "body_sha256": meta["body_sha256"],
            "cdx_digest": digest,
            "latest_day": max(vals),
            "weekday_notice": "updated Monday through Friday" in html.decode(),
            "values": {d: v for d, v in vals.items() if str(end - 6 * DAY) <= d <= str(end)},
        }
    return output, index_meta


def observation(markets):
    values = {}
    for m in markets:
        if not m["settlement_ts"] or not m["expiration_value"]:
            continue
        value = int(m["expiration_value"].replace(",", ""))
        when = dt(m["settlement_ts"])
        previous = values.get(value)
        if previous is None or (when, m["ticker"]) < (previous[0], previous[1]["ticker"]):
            values[value] = (when, m)
    if len(values) > 1:
        raise ValueError(f"Inconsistent count: {list(values)}")
    if not values:
        return None
    count, (_, m) = next(iter(values.items()))
    return {
        "count": count,
        "public_by": m["settlement_ts"],
        "ticker": m["ticker"],
        "rule": m["rules_primary"],
        "secondary_rule": m["rules_secondary"],
    }


def daily_min(m):
    strike = Decimal(str(m["floor_strike"]))
    if m["strike_type"] == "greater":
        return int(strike // 1) + 1
    if m["strike_type"] == "greater_or_equal":
        return int(strike.to_integral_value(rounding="ROUND_CEILING"))
    raise ValueError(f"Unrecognized threshold contract {m['ticker']}")


def weekly_to_sunday(m, six_sum):
    # A rounded average >= W requires an integer seven-day sum of >= 7W - 3.
    return 7 * daily_min(m) - 3 - six_sum


def pair_cost(fees, weekly, daily, direction, bars, at):
    total = 0.0
    for m, side in [(weekly, direction), (daily, "yes" if direction == "no" else "no")]:
        book = quote(bars.get(m["ticker"]), at)
        if not book:
            return None
        price = book[1] if side == "yes" else round(100 - book[0], 6)
        f = fee(fees, m["event_ticker"], at, price, False)
        if f is None:
            return None
        total += price + f
    return round(total, 6)


def bracket_legs(w, six_sum):
    days = sorted((daily_min(m), m["ticker"], m) for m in w["daily"])
    for weekly in w["weekly"]:
        threshold = weekly_to_sunday(weekly, six_sum)
        below = [m for k, _, m in days if k <= threshold]
        above = [m for k, _, m in days if k >= threshold]
        if not below or not above:
            continue
        yield weekly, below[-1], above[0], threshold


def compare(w, six_sum, fees):
    pairs = []
    brackets = list(bracket_legs(w, six_sum))
    for weekly, easier, harder, threshold in brackets:
        for direction, daily in (("yes", harder), ("no", easier)):
            cost = pair_cost(fees, weekly, daily, direction, w["bars"], w["checkpoint"])
            if cost is not None:
                pairs.append(
                    {
                        "gap": round(100 - cost, 6),
                        "cost": cost,
                        "weekly": weekly["ticker"],
                        "daily": daily["ticker"],
                        "weekly_side": direction,
                        "implied_min": threshold,
                        "daily_min": daily_min(daily),
                    }
                )
    return len(brackets), sorted(pairs, key=lambda p: (-p["gap"], p["weekly"], p["daily"], p["weekly_side"]))


def evaluate(w, fees):
    end = date.fromisoformat(w["end"])
    at = w["checkpoint"]
    prior = [str(end - i * DAY) for i in range(6, 0, -1)]
    counts = {}
    vintage = w["archive"]
    if vintage["values"] and dt(vintage["capture_utc"]) > at:
        raise ValueError("TSA capture arrived after the decision")
    for d in prior:
        obs = w["observations"].get(d)
        # Prefer the latest observable TSA table if it postdates the daily settlement
        # and can therefore carry an already-published revision.
        archive_value = vintage["values"].get(d)
        if (
            obs
            and dt(obs["public_by"]) <= at
            and (archive_value is None or dt(obs["public_by"]) > dt(vintage["capture_utc"]))
        ):
            counts[d] = obs["count"]
        elif archive_value is not None:
            counts[d] = archive_value
    row = {
        "sunday": str(end),
        "decision_utc": datetime.fromtimestamp(at, UTC).isoformat(),
        "daily_listed": len(w["daily"]),
        "weekly_listed": len(w["weekly"]),
        "counts_known": len(counts),
        "six_day_sum": sum(counts.values()) if len(counts) == 6 else None,
        "exchange_counts_known": sum(
            bool((o := w["observations"].get(d)) and dt(o["public_by"]) <= at) for d in prior
        ),
        "tsa_counts_known": len(vintage["values"].keys() & set(prior)),
        "unknown_days": "|".join(d for d in prior if d not in counts),
        "archive_capture_utc": vintage.get("capture_utc"),
        "archive_latest_day": vintage.get("latest_day"),
    }
    for label in ("weekly", "daily"):
        bars = [w["bars"].get(m["ticker"]) for m in w[label]]
        row[label + "_bars"] = sum(b is not None for b in bars)
        row[label + "_inactive"] = sum(bool(b and not b["active"]) for b in bars)
        row[label + "_bad_active"] = sum(bool(b and b["active"] and not quote(b, at)) for b in bars)
        row[label + "_fresh"] = sum(bool(quote(b, at)) for b in bars)
    row.update(
        bracketed=None,
        priced_pairs=None,
        decision_gap=None,
        selected_weekly=None,
        selected_daily=None,
        arrival_cost=None,
        conditional_net_at_arrival=None,
        settled_pair_net=None,
        rounded_first_print_week=None,
        settled_weekly_average=None,
        basis_passengers=None,
        first_print_days=sum(x is not None for x in w["observations"].values()),
    )
    weekly_obs = w["weekly_settlement"]
    if weekly_obs:
        row["settled_weekly_average"] = weekly_obs["count"]
    if row["first_print_days"] == 7:
        row["rounded_first_print_week"] = (sum(o["count"] for o in w["observations"].values()) + 3) // 7
        if weekly_obs:
            row["basis_passengers"] = weekly_obs["count"] - row["rounded_first_print_week"]
    if len(counts) != 6:
        row["status"] = "missing pre-decision counts"
        return row, None
    n, pairs = compare(w, sum(counts.values()), fees)
    best = pairs[0] if pairs else None
    row.update(
        bracketed=n,
        priced_pairs=len(pairs),
        decision_gap=best["gap"] if best else None,
        status="no listed bracket"
        if not n
        else "missing comparable fresh quotes"
        if not best
        else "no positive gap",
    )
    if not best or best["gap"] <= 0:
        return row, None
    tickers = {m["ticker"]: m for m in w["daily"] + w["weekly"]}
    weekly, daily = (tickers[best[k]] for k in ("weekly", "daily"))
    arrival = pair_cost(fees, weekly, daily, best["weekly_side"], w.get("arrival", {}), at + 60)
    row.update(
        selected_weekly=best["weekly"],
        selected_daily=best["daily"],
        arrival_cost=arrival,
        conditional_net_at_arrival=None if arrival is None else round(100 - arrival, 6),
        status="missing arrival" if arrival is None else "candle estimate",
    )
    if arrival is not None and all(m["settlement_value_dollars"] is not None for m in (weekly, daily)):
        yw, yd = (100 * float(m["settlement_value_dollars"]) for m in (weekly, daily))
        row["settled_pair_net"] = round(
            (yw + 100 - yd if best["weekly_side"] == "yes" else 100 - yw + yd) - arrival, 6
        )
    return row, best


def build(destination):
    destination.mkdir(parents=True, exist_ok=True)
    owned, local = owned_inventory()
    api = Public(destination / "kalshi")
    events = {}
    for s in SERIES:
        dates = {}
        for e in api.pages("/events", "events", series_ticker=s, limit=200):
            match = re.fullmatch(r"[^-]+-(\d{2}[A-Z]{3}\d{2})", e["event_ticker"])
            if match:
                d = datetime.strptime(match[1], "%y%b%d").date()
                if datetime.combine(d, time.min, ET).timestamp() <= ASOF:
                    dates[d] = e["event_ticker"]
        events[s] = dates
    sundays = sorted(
        d
        for d in events["KXTSAD"].keys() & events["KXTSAW"].keys()
        if d.weekday() == 6 and checkpoint(d) <= ASOF
    )
    inventory = {
        "snapshot": "169e1c8d",
        "asof_utc": datetime.fromtimestamp(ASOF, UTC).isoformat(),
        "owned": owned,
        "catalog": {s: {str(d): e for d, e in sorted(es.items())} for s, es in events.items()},
        "overlap": list(map(str, sundays)),
        "cutoff": api.cut,
    }
    dump(destination / "inventory.json", inventory)
    tables, index_meta = archived_tables(destination / "tsa-archive", sundays)
    fees = {"overrides": []}
    for s in SERIES:
        series = api.get("/series/" + s)["series"]
        fees[s] = {
            "fee_type": series["fee_type"],
            "fee_multiplier": series["fee_multiplier"],
            "changes": api.get("/series/fee_changes", series_ticker=s, show_historical="true")[
                "series_fee_change_arr"
            ],
        }
    scope = {events[s][d] for s in SERIES for d in sundays}
    fees["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"] in scope
    ]
    weeks = []
    for end in sundays:
        at = checkpoint(end)
        w = {"end": str(end), "checkpoint": at, "archive": tables[str(end)], "observations": {}}
        markets = {}
        for s, label in zip(SERIES, ("daily", "weekly"), strict=True):
            event = events[s][end]
            group = api.markets(event, at)
            w[label] = [
                compact(m)
                for m in sorted(group.values(), key=lambda m: m["ticker"])
                if dt(m["open_time"]) <= at < at + 60 < dt(m["close_time"])
            ]
            markets.update({m["ticker"]: group[m["ticker"]] for m in w[label]})
            if label == "weekly":
                w["weekly_settlement"] = observation(list(map(compact, group.values())))
            else:
                w["observations"][str(end)] = observation(list(map(compact, group.values())))
        for i in range(1, 7):
            d = end - i * DAY
            event = events["KXTSAD"].get(d)
            data = local.get(event, [])
            if event and not data:
                data = api.markets(event, checkpoint(d)).values()
            w["observations"][str(d)] = observation(list(map(compact, data)))
        w["bars"] = api.bars(markets, at, at)
        _, selected = evaluate(w, fees)
        if selected:
            w["arrival"] = api.bars(
                {t: markets[t] for t in (selected["weekly"], selected["daily"])}, at + 60, at + 60
            )
        weeks.append(w)
    api.client.close()
    bundle = {
        "fees": fees,
        "weeks": weeks,
        "inventory": inventory,
        "archive_index": index_meta,
        "requests": api.requests,
    }
    (destination / "inputs.json.gz").write_bytes(
        gzip.compress(json.dumps(bundle, sort_keys=True, separators=(",", ":")).encode(), mtime=0)
    )


def replay(source=OUT):
    data = json.loads(gzip.decompress((source / "inputs.json.gz").read_bytes()))
    rows = [evaluate(w, data["fees"])[0] for w in data["weeks"]]
    with (source / "weeks.csv").open("w", newline="") as fd:
        writer = csv.DictWriter(fd, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    with (source / "brackets.csv").open("w", newline="") as fd:
        fields = (
            "sunday",
            "weekly_ticker",
            "weekly_strike",
            "implied_sunday_min",
            "weekly_side",
            "daily_ticker",
            "daily_min",
            "daily_side",
            "weekly_fresh",
            "daily_fresh",
            "both_asks_plus_fees",
            "basis_assumption",
        )
        writer = csv.DictWriter(fd, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for w, row in zip(data["weeks"], rows, strict=True):
            if row["six_day_sum"] is None:
                continue
            at = w["checkpoint"]
            for weekly, easier, harder, t in bracket_legs(w, row["six_day_sum"]):
                for side, daily in (("yes", harder), ("no", easier)):
                    writer.writerow(
                        dict(
                            zip(
                                fields,
                                (
                                    w["end"],
                                    weekly["ticker"],
                                    weekly["floor_strike"],
                                    t,
                                    side,
                                    daily["ticker"],
                                    daily_min(daily),
                                    "no" if side == "yes" else "yes",
                                    bool(quote(w["bars"].get(weekly["ticker"]), at)),
                                    bool(quote(w["bars"].get(daily["ticker"]), at)),
                                    pair_cost(data["fees"], weekly, daily, side, w["bars"], at),
                                    "all seven published; no revisions",
                                ),
                                strict=True,
                            )
                        )
                    )
    info = data["inventory"]
    manifest = {
        "asof_utc": info["asof_utc"],
        "snapshot": info["snapshot"],
        "cutoff": info["cutoff"],
        "input_sha256": sha(source / "inputs.json.gz"),
        "catalog_events": {k: len(v) for k, v in info["catalog"].items()},
        "daily_first": min(info["catalog"]["KXTSAD"]),
        "owned_files": info["owned"]["owned_cache_files"],
        "owned_target_requests": len(info["owned"]["matched_file_sha256"]),
        "overlap": info["overlap"],
        "weeks": len(rows),
        "six_known": sum(r["counts_known"] == 6 for r in rows),
        "fresh_on_both_boards": sum(bool(r["daily_fresh"] and r["weekly_fresh"]) for r in rows),
        "settled_comparable_basis": [
            r["basis_passengers"] for r in rows if r["basis_passengers"] is not None
        ],
        "status": dict(Counter(r["status"] for r in rows)),
        "archive_captures": [
            {k: w["archive"].get(k) for k in ("capture_url", "body_sha256", "latest_day", "weekday_notice")}
            for w in data["weeks"]
        ],
        "kalshi_request_keys": len(data["requests"]),
        "source_counts": dict(Counter(r["source"] for r in data["requests"].values())),
    }
    dump(source / "coverage.json", manifest)
    print(json.dumps({k: v for k, v in manifest.items() if k != "archive_captures"}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "replay"), nargs="?", default="replay")
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        if args.directory is None or args.directory.resolve() == OUT.resolve():
            parser.error("Choose a separate directory for a new public acquisition.")
        build(args.directory)
    replay(args.directory or OUT)
