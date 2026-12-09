"""Observe a prespecified provisional grid-load threshold and its one-contract book."""

import argparse
import hashlib
import re
import time
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from research.edge_discovery.rules import fee
from research.edge_search_120.c1_backfill import fees
from research.edge_search_120.c_ercot_inventory import CACHE, DISPLAY, TZ
from research.edge_search_120.c_public import BASE, ROOT, Public, dump, load, timestamp
from research.edge_search_120.pacing import before_public_get

OUT = ROOT / "research/results/edge-search-120/c_ercot"
EVENT = "KXTXERCOTPEAKD-26DEC08"
SERIES = "KXTXERCOTPEAKD"
D = Decimal


def read_display(data):
    html = data.decode()
    label = re.search(r"Last Date and Time:\s*([^<]+)", html).group(1).strip()
    issued = datetime.strptime(label, "%b %d, %Y %H:%M").replace(tzinfo=TZ)
    vals = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.IGNORECASE | re.DOTALL):
        cols = [
            re.sub(r"<[^>]+>", "", c).strip()
            for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.IGNORECASE | re.DOTALL)
        ]
        if len(cols) == 7 and cols[0] == "12/07/2026" and cols[6]:
            vals.append((cols[1], D(cols[6].replace(",", ""))))
    if not vals:
        raise ValueError("No completed hourly forecast-zone TOTAL rows")
    return issued, vals


def get(cli, path, params, exchange=True):
    if exchange:
        before_public_get()
    sent = time.time()
    response = cli.get(path, params=params)
    end = time.time()
    return {
        "url": str(response.url),
        "sent": sent,
        "received": end,
        "http": response.status_code,
        "body": response.json() if exchange else response.text,
        "sha256": hashlib.sha256(response.content).hexdigest(),
    }


def live():
    if (OUT / "receipts.json.gz").exists():
        raise ValueError("The prospective observation already exists. Use score.")
    OUT.mkdir(parents=True, exist_ok=True)
    orig = CACHE / "intraday-display.html"
    first_receipt = load(CACHE / "intraday-display.html.receipt.json")
    assert hashlib.sha256(orig.read_bytes()).hexdigest() == first_receipt["sha256"]
    source, values = read_display(orig.read_bytes())
    maximum = max(v for _, v in values)
    history = load(
        ROOT / "research/results/edge-search-120/c_inventory/ercot_release_clock.json"
    )
    prev = history["listed"]["2026-12-07"]
    eligible = [
        m
        for m in prev
        if m["event"] == EVENT
        and timestamp(m["open"]) <= time.time() < timestamp(m["close"])
        and m["ticker"].startswith(EVENT + "-T")
        and D(m["ticker"].split("-T")[-1]) <= maximum - 500
    ]
    eligible.sort(key=lambda m: (-D(m["ticker"].split("-T")[-1]), m["ticker"]))
    selection = {
        "source_receipt": first_receipt,
        "source_time": source.isoformat(),
        "hours": len(values),
        "peak_mw": str(maximum),
        "peak_hour_endings": [h for h, v in values if v == maximum],
        "provisional_cushion_mw": 500,
        "eligible_tickers": [m["ticker"] for m in eligible],
        "selection_decided": datetime.now(UTC).isoformat(),
        "chosen": eligible[0]["ticker"] if eligible else None,
    }
    dump(OUT / "selection.json", selection)
    selected = selection["chosen"]
    if not selected:
        return
    api = Public()
    costs = fees(api, [SERIES])
    dump(OUT / "fees.json", costs)
    dump(OUT / "fee_requests.json.gz", api.refs)
    names = sorted(x["ticker"] for x in prev)
    out = {"records": {}}
    with httpx.Client(base_url=BASE, follow_redirects=True, timeout=10) as cli:
        for phase in ("decision", "arrival"):
            if phase == "arrival":
                goal = out["records"]["decision"]["chosen_book"]["received"] + 60
                time.sleep(max(0, goal - time.time()))
            # The selected real book timestamps define the decision/arrival clock.
            book = get(cli, "/markets/" + selected + "/orderbook", {"depth": 10})
            rec = {
                "chosen_book": book,
                "source": get(cli, DISPLAY, {}, exchange=False),
                "listing": get(cli, "/markets", {"event_ticker": EVENT, "limit": 1000}),
            }
            batch = get(
                cli,
                "/markets/orderbooks",
                [("tickers", t) for t in names] + [("depth", "2")],
            )
            rec["batch_books"] = batch
            out["records"][phase] = rec
            dump(OUT / "receipts.json.gz", out)


def evaluate():
    pin = load(OUT / "selection.json")
    if not pin["chosen"]:
        print("No eligible provisional breach")
        return
    receipts = load(OUT / "receipts.json.gz")["records"]
    costs = load(OUT / "fees.json")
    rows = {}
    limit = None
    for phase in ("decision", "arrival"):
        rec = receipts[phase]
        leg = rec["chosen_book"]
        listed = rec["listing"]
        source = rec["source"]
        read_at = leg["received"]
        issued, vals = read_display(source["body"].encode())
        reported = max(v for _, v in vals)
        floor = D(pin["chosen"].split("-T")[-1])
        source_age = read_at - issued.timestamp()
        elapsed = read_at - receipts["decision"]["chosen_book"]["received"]
        r = {
            "source_asof": issued.isoformat(),
            "source_receipt": source["received"],
            "source_age_minutes": source_age / 60,
            "observed_peak_mw": str(reported),
            "threshold_mw": str(floor),
            "remaining_cushion_mw": str(reported - floor),
            "book_received_utc": datetime.fromtimestamp(read_at, UTC).isoformat(),
            "book_offset_seconds": elapsed,
            "book_transport_seconds": read_at - leg["sent"],
            "listing_book_skew_seconds": listed["received"] - read_at,
            "batch_http": rec["batch_books"]["http"],
        }
        rows[phase] = r
        batch = rec["batch_books"]
        if batch["http"] == 200:
            complete = batch["body"].get("orderbooks", [])
            r["batch_book_count"] = len({b["ticker"] for b in complete})
            r["batch_book_skew_seconds"] = batch["received"] - read_at
            r["batch_markets_with_displayed_one_contract_yes_offers"] = sum(
                any(
                    D(quantity) >= 1
                    for _, quantity in (b["orderbook_fp"]["no_dollars"] or [])
                )
                for b in complete
            )
        if leg["http"] != 200 or listed["http"] != 200:
            r["status"] = "missing_exchange_observation"
            continue
        markets = listed["body"]["markets"]
        assert not listed["body"].get("cursor")
        m = next((x for x in markets if x["ticker"] == pin["chosen"]), None)
        r.update(
            listed=len(markets),
            open_markets=sum(x["status"] == "active" for x in markets),
            selected_market_status=m and m["status"],
        )
        if m is None or m["status"] != "active":
            r["status"] = "market_unavailable"
            continue
        assert m["strike_type"] == "greater" and D(str(m["floor_strike"])) == floor
        raw = leg["body"]["orderbook_fp"]
        no = [(D(p), D(n)) for p, n in (raw["no_dollars"] or []) if D(n) > 0]
        yes = [(D(p), D(n)) for p, n in (raw["yes_dollars"] or []) if D(n) > 0]
        if not no:
            r["status"] = "no_yes_offer_with_yes_bid" if yes else "empty_book"
            r["best_yes_bid"] = str(100 * max(yes)[0]) if yes else None
            continue
        top = max(p for p, n in no)
        ask = 100 * (1 - top)
        size = sum(n for p, n in no if p == top)
        fee_c = fee(costs, EVENT, read_at, float(ask), False)
        if fee_c is None:
            r["status"] = "missing_dated_fee"
            continue
        all_in = ask + D(str(fee_c))
        r.update(
            ask_cents=str(ask),
            depth_contracts=str(size),
            fee_cents=fee_c,
            all_in_cents=str(all_in),
        )
        if phase == "decision":
            limit = ask
        if phase == "arrival" and elapsed > 70:
            r["status"] = "receipt_too_late"
        elif (
            not 0 <= source_age <= 75 * 60
            or issued.date() != datetime.fromisoformat("2026-12-07").date()
        ):
            r["status"] = "source_stale"
        elif reported - floor < 500:
            r["status"] = "revised_below_cushion"
        elif all_in > 97 or (phase == "arrival" and (limit is None or ask > limit)):
            r["status"] = "observed_over_cap"
        elif size < 1:
            r["status"] = "insufficient_displayed_size"
        else:
            r["status"] = "displayed_inside_cap"
    stats = {
        "selected": pin["chosen"],
        "phases": rows,
        "two_checks_supported": all(
            r["status"] == "displayed_inside_cap" for r in rows.values()
        ),
        "settlement": "First complete ERCOT CSV for the operating day after the observation window.",
    }
    dump(OUT / "summary.json", stats)
    print(stats)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["capture", "score", "both"])
    args = p.parse_args()
    if args.stage in ("capture", "both"):
        live()
    if args.stage in ("score", "both"):
        evaluate()
