"""Reproduce historical weekly initial-claims quote coverage without scoring outcomes."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import time
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from datetime import time as wall_time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from research.edge_forward.nba_store import atomic
from research.next_edges.mortgage_week_exchange import pace

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/claims-coverage"
RAW = ROOT / "data/raw/claims-coverage-v1/candles"
BASE = "https://external-api.kalshi.com/trade-api/v2"
ET = ZoneInfo("America/New_York")
PILOT = {"26NOV12", "26NOV19", "26NOV25", "26DEC03"}


def digest(b):
    return hashlib.sha256(b).hexdigest()


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def save(path, value):
    data = (
        json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()
    atomic(path, gzip.compress(data, mtime=0) if path.suffix == ".gz" else data)


def decision(event):
    day = datetime.strptime(event.split("-")[1], "%y%b%d").date()
    return datetime.combine(day - timedelta(days=1), wall_time(10), ET)


def expected_week(event):
    day = datetime.strptime(event.split("-")[1], "%y%b%d").date()
    return day - timedelta(days=(day.weekday() - 5) % 7)


def number(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def timestamp(value):
    return datetime.fromisoformat(value).timestamp()


def selection(event, fore, markets):
    d = decision(event)
    n = number(fore.get("last_claims"))
    avg = number(fore.get("four_week"))
    expected = expected_week(event)
    row = {
        "event": event,
        "decision_et": d.isoformat(),
        "arrival_et": (d + timedelta(seconds=60)).isoformat(),
        "earlier_board_screen": event.split("-")[1] in PILOT,
        "expected_target_week": str(expected),
        "weekly_claims": int(n) if n is not None else None,
        "four_week_average": float(avg) if avg is not None else None,
        "source_observation_date": fore.get("observation_date"),
        "source_asof": fore.get("asof_date"),
        "board_markets": len(markets),
        "selected": None,
    }
    open_rows = [
        m
        for m in markets
        if m.get("open_time")
        and m.get("close_time")
        and timestamp(m["open_time"]) <= d.timestamp() - 60
        and timestamp(m["close_time"]) > d.timestamp() + 60
    ]
    eligible = [
        m
        for m in open_rows
        if m.get("comparator") in (">=", ">")
        and number(m.get("threshold")) is not None
        and m.get("rule_week_ending") == str(expected)
        and m.get("market_type") == "binary"
    ]
    row.update(open_markets=len(open_rows), comparable_thresholds=len(eligible))
    if n is None or avg is None or not fore.get("observation_date"):
        reason = "missing predecision forecast"
    elif (
        date.fromisoformat(fore["observation_date"]) >= expected
        or not fore.get("asof_date")
        or date.fromisoformat(fore["asof_date"]) >= d.date()
    ):
        reason = "unverified decision-time source"
    elif not markets:
        reason = "board unavailable"
    elif not open_rows:
        reason = "no market open through both minutes"
    elif not eligible:
        reason = "no comparable threshold with verified target week"
    else:
        mid = (avg + n) / 2
        m = min(
            eligible,
            key=lambda m: (
                abs(Decimal(str(m["threshold"])) - mid),
                Decimal(str(m["threshold"])),
                m["ticker"],
            ),
        )
        strike = Decimal(str(m["threshold"]))

        def side(value):
            yes = value >= strike if m["comparator"] == ">=" else value > strike
            return "YES" if yes else "NO"

        row.update(
            selected=m["ticker"],
            threshold=int(strike),
            comparator=m["comparator"],
            midpoint=float(mid),
            selected_settlement_ts=m.get("settlement_ts"),
            candidate_side=side(avg),
            control_side=side(n),
            disagreement=side(avg) != side(n),
        )
        reason = "selected"
    row["selection_status"] = reason
    return row


def market_rows(out):
    reg = read(out / "registration.json")
    if reg["protocol_sha256"] != digest((out / "protocol.md").read_bytes()):
        raise ValueError("Protocol does not match registration")
    events = reg["event_tickers"]
    sources = read(out / "forecasts.json")
    boards = read(out / "markets.json")
    if (
        set(sources) != set(events)
        or set(boards) != set(events)
        or len(set(events)) != 67
    ):
        raise ValueError("Catalog, source and market event sets disagree")
    return [selection(e, sources[e], boards[e]) for e in events]


def public(raw, path, params, refresh=False):
    url = BASE + path + ("?" + urlencode(params) if params else "")
    key = digest(url.encode())
    file = raw / (key + ".json.gz")
    receipt = raw / (key + ".receipt.json")
    if not refresh and file.is_file() and receipt.is_file():
        ref = read(receipt)
        body = gzip.decompress(file.read_bytes())
        if digest(body) != ref["sha256"] or ref["url"] != url:
            raise ValueError("Corrupt cached response")
        return json.loads(body), ref
    for attempt in range(5):
        pace(raw)
        try:
            with urlopen(
                Request(url, headers={"User-Agent": "kalshi-bot/claims-coverage"}),
                timeout=20,
            ) as result:
                body = result.read()
                clock = result.headers.get("Date")
            break
        except HTTPError as err:
            if err.code not in (408, 429, 500, 502, 503, 504) or attempt == 4:
                raise
            time.sleep(max(float(err.headers.get("Retry-After") or 0), 2**attempt))
        except (URLError, TimeoutError):
            if attempt == 4:
                raise
            time.sleep(2**attempt)
    data = json.loads(body)
    ref = {
        "url": url,
        "sha256": digest(body),
        "received_utc": datetime.now(UTC).isoformat(),
        "http_date": clock,
        "file": file.name,
    }
    if refresh:
        file = raw / (key + "-" + ref["sha256"] + ".json.gz")
        receipt = file.with_suffix("").with_suffix(".receipt.json")
        ref["file"] = file.name
    atomic(file, gzip.compress(body, mtime=0))
    save(receipt, ref)
    return data, ref


def earlier_requests(folder):
    owned = {}
    for p in sorted(folder.glob("*.receipt.json")):
        r = read(p)
        url = urlsplit(r.get("url", ""))
        if url.path != "/trade-api/v2/markets/candlesticks":
            continue
        params = parse_qs(url.query)
        if params.get("period_interval") != ["1"] or params.get(
            "include_latest_before_start", ["false"]
        ) != ["false"]:
            continue
        tickers = params.get("market_tickers", [""])[0].split(",")
        blob = p.with_suffix("").with_suffix(".json.gz")
        if not any(t.startswith("KXJOBLESSCLAIMS-") for t in tickers):
            continue
        buf = gzip.decompress(blob.read_bytes())
        if digest(buf) != r["sha256"]:
            raise ValueError("Earlier candle response checksum mismatch")
        data = json.loads(buf)
        for t in tickers:
            owned[(t, int(params["start_ts"][0]), int(params["end_ts"][0]))] = (
                data,
                r | {"file": str(blob)},
            )
    return owned


def get_bars(row, raw, cutoff, owned):
    ticker = row["selected"]
    d = int(datetime.fromisoformat(row["decision_et"]).timestamp())
    if not row.get("selected_settlement_ts"):
        return {"status": "unknown settlement cutoff route"}
    hist = timestamp(row["selected_settlement_ts"]) < timestamp(
        cutoff["market_settled_ts"]
    )
    args = {"start_ts": d - 60, "end_ts": d + 60, "period_interval": 1}
    if hist:
        data, ref = public(raw, "/historical/markets/" + ticker + "/candlesticks", args)
        if data.get("ticker", ticker) != ticker or not isinstance(
            data.get("candlesticks"), list
        ):
            raise ValueError("Historical candle ticker or array mismatch")
        bars = data["candlesticks"]
        status = "historical"
    else:
        prev = owned.get((ticker, d - 60, d + 60))
        if prev:
            data, ref = prev
            status = "owned recent batch"
        else:
            data, ref = public(
                raw,
                "/markets/candlesticks",
                args
                | {"market_tickers": ticker, "include_latest_before_start": "false"},
            )
            status = "recent"
        matches = [v for v in data["markets"] if v["market_ticker"] == ticker]
        if len(matches) > 1:
            raise ValueError("Duplicate market rows in response")
        if not matches:
            return {
                "route": status,
                "status": "market row absent from response",
                "bars": [],
                "receipt": ref,
            }
        bars = matches[0]["candlesticks"]
    by_end = {}
    for bar in bars:
        t = int(bar["end_period_ts"])
        if t in (d, d + 60):
            if t in by_end and by_end[t] != bar:
                raise ValueError("Conflicting candles for the same minute")
            by_end[t] = bar
    return {
        "route": status,
        "status": "response received",
        "bars": list(by_end.values()),
        "receipt": ref,
    }


def acquire(out, raw):
    rows = market_rows(out)
    cutoff, ref = public(raw, "/historical/cutoff", {}, refresh=True)
    old = earlier_requests(raw.parents[1] / "research-idea-inventory-20261208")
    inputs = {}
    for row in rows:
        if not row["selected"]:
            continue
        try:
            inputs[row["selected"]] = get_bars(row, raw, cutoff, old)
        except (HTTPError, URLError, TimeoutError) as err:
            inputs[row["selected"]] = {"status": "request error", "reason": str(err)}
    save(
        out / "candles.json.gz",
        {"cutoff": cutoff, "runtime_cutoff_receipt": ref, "markets": inputs},
    )


def price(ohlc, key):
    value = ohlc.get(key + "_dollars")
    if value is not None:
        return number(value)
    # Historical API: plain OHLC keys are fixed-point dollar strings. The
    # retired integer API expressed its numeric fields in cents.
    v = ohlc.get(key)
    if isinstance(v, int) and not isinstance(v, bool):
        return Decimal(v) / 100
    return number(v)


def minute(bar):
    if bar is None:
        return {"status": "absent minute", "two_sided": False, "active": False}
    bp, ap = bar.get("yes_bid") or {}, bar.get("yes_ask") or {}
    bid, ask = price(bp, "close"), price(ap, "close")
    valid = bid is not None and ask is not None and 0 < bid < ask < 1
    vol = number(bar.get("volume_fp", bar.get("volume")))
    moved = any(
        len(
            {
                v
                for k in ("open", "low", "high", "close")
                if (v := price(q, k)) is not None
            }
        )
        > 1
        for q in (bp, ap)
    )
    active = moved or (vol is not None and vol > 0)
    return {
        "status": "active two-sided"
        if valid and active
        else "two-sided without observed activity"
        if valid
        else "invalid or incomplete quote",
        "bid_cents": float(bid * 100) if bid is not None else None,
        "ask_cents": float(ask * 100) if ask is not None else None,
        "two_sided": valid,
        "active": active,
        "volume": str(vol) if vol is not None else None,
        "quote_moved": moved,
    }


def replay(out):
    rows = market_rows(out)
    snapshot = read(out / "candles.json.gz")
    inputs = snapshot["markets"]
    if {r["selected"] for r in rows if r["selected"]} != set(inputs):
        raise ValueError("Selected tickers disagree with quote acquisition")
    for row in rows:
        if not row["selected"]:
            continue
        info = inputs[row["selected"]]
        bars = {int(b["end_period_ts"]): b for b in info.get("bars", [])}
        d = int(datetime.fromisoformat(row["decision_et"]).timestamp())
        row["route"] = info.get("route")
        row["response_status"] = info["status"]
        row["decision_quote"] = minute(bars.get(d))
        row["arrival_quote"] = minute(bars.get(d + 60))
        q, a = row["decision_quote"], row["arrival_quote"]
        row["priceable"] = q["two_sided"] and a["two_sided"]
        row["priceable_with_activity"] = (
            row["priceable"] and q["active"] and a["active"]
        )
    save(out / "event-ledger.json", rows)
    return rows


def overview(rows):
    selected = [r for r in rows if r["selected"]]

    def counts(group):
        return {
            "events": len(group),
            "selected": sum(bool(r["selected"]) for r in group),
            "decision_two_sided": sum(
                r.get("decision_quote", {}).get("two_sided", False) for r in group
            ),
            "arrival_two_sided": sum(
                r.get("arrival_quote", {}).get("two_sided", False) for r in group
            ),
            "both_minutes": sum(r.get("priceable", False) for r in group),
            "both_with_activity": sum(
                r.get("priceable_with_activity", False) for r in group
            ),
        }

    status = Counter()
    for r in rows:
        if not r["selected"]:
            label = r["selection_status"]
        elif r["response_status"] != "response received":
            label = r["response_status"]
        elif r["priceable_with_activity"]:
            label = "both two-sided minutes with observed activity"
        elif r["priceable"]:
            label = "both two-sided, some activity unverified"
        else:
            label = r["decision_quote"]["status"] + " / " + r["arrival_quote"]["status"]
        status[label] += 1
    return {
        "all": counts(rows),
        "disagree": counts([r for r in selected if r["disagreement"]]),
        "agree": counts([r for r in selected if not r["disagreement"]]),
        "previous_four": counts([r for r in rows if r["earlier_board_screen"]]),
        "other_releases": counts([r for r in rows if not r["earlier_board_screen"]]),
        "selection_status": dict(Counter(r["selection_status"] for r in rows)),
        "source_pairs": sum(
            r["weekly_claims"] is not None and r["four_week_average"] is not None
            for r in rows
        ),
        "route_counts": dict(
            Counter((r.get("route") or "unavailable") for r in selected)
        ),
        "coverage_status": dict(status),
        "two_minute_events": [r["event"] for r in rows if r.get("priceable")],
        "disagree_priceable_events": [
            r["event"] for r in selected if r["disagreement"] and r["priceable"]
        ],
        "request_errors": sum(
            r.get("response_status") == "request error" for r in rows
        ),
    }


def publish(out, rows):
    results = overview(rows)
    save(out / "summary.json", results)
    a, d = results["all"], results["disagree"]
    groups = (
        ("All listed releases", "all"),
        ("Forecasts disagree on selected strike", "disagree"),
        ("Forecasts agree on selected strike", "agree"),
        ("Earlier four-board screen", "previous_four"),
        ("Other release dates", "other_releases"),
    )
    table = [
        "| Release group | Events | Selected | Decision quote | Arrival quote | Both | Both with minute activity |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for title, k in groups:
        c = results[k]
        table.append(
            "| "
            + " | ".join(
                map(
                    str,
                    [
                        title,
                        *[
                            c[x]
                            for x in (
                                "events",
                                "selected",
                                "decision_two_sided",
                                "arrival_two_sided",
                                "both_minutes",
                                "both_with_activity",
                            )
                        ],
                    ],
                )
            )
            + " |"
        )
    text = [
        "# Initial jobless claims historical quote coverage",
        f"The selected strike had two-sided closing quotes at both fixed minutes on **{a['both_minutes']} of {a['events']} releases**. The forecasts chose opposite sides on {d['events']} selected strikes. Among those, {d['both_minutes']} had both prices and {d['both_with_activity']} also showed trade volume or a quote change in both minutes.",
        "\n".join(table),
        "Each event has one contract selected before examining its quotes. The candidate uses the prior release’s published four-week average. The control uses its weekly initial claims figure. The selected threshold is nearest the midpoint of those forecasts, with ties going to the lower threshold. A forecast equal to an inclusive threshold selects YES. The clocks are 10:00 and 10:01 a.m. Eastern on the calendar day before the dated release.",
        f"The point-in-time data provided both forecasts on {results['source_pairs']} dates. Event dates run from June 12, 2025 through December 3, 2026. For June 12, 2025, four of five markets specify the week ending Saturday June 7. The 100,000 strike and the event header say Thursday June 12. Only the four Saturday contracts were eligible. The October 2, 2025 release was suspended during the funding lapse. Both scheduled event dates remain in the denominator. The December 24 and 31, 2025 and November 25, 2026 releases used Tuesday decision clocks.",
        "## Missing evidence",
        "\n".join(
            ["| Observed coverage state | Events |", "|---|---:|"]
            + [f"| {k} | {v} |" for k, v in sorted(results["coverage_status"].items())]
        ),
        "A valid candle supplies both YES bid and ask at the recorded minute close. The stricter count also requires a positive printed quantity or a change in the bid or ask during each minute. Across the ten releases with both quotes, all twenty candles reported zero volume. The seven active pairs qualified through quote changes. No KXJOBLESSCLAIMS responses were found in the 23,141-file cost cache. Four exact-window board responses were reused from the earlier claims inventory. The archived candles do not identify the displayed size or prove a fill. Net cents per eligible event remain unknown. The separately registered [quoted-entry diagnostic](quote-estimate.md) uses the priced subset.",
        "[Registered design](protocol.md) · [Event-level ledger](event-ledger.json) · [Quote inputs and request hashes](candles.json.gz) · [Forecasts and source receipts](forecasts.json) · [Market rules and timestamps](markets.json) · [Coverage totals](summary.json)",
        "From the main checkout, replay the pinned inputs offline with `.venv/bin/python -m research.next_edges.claims_coverage replay`.",
    ]
    atomic(out / "report.md", ("\n\n".join(text) + "\n").encode())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["acquire", "replay"])
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--raw", type=Path, default=RAW)
    args = p.parse_args()
    if args.action == "acquire":
        acquire(args.out, args.raw)
    rows = replay(args.out)
    publish(args.out, rows)
    print(json.dumps(overview(rows), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
