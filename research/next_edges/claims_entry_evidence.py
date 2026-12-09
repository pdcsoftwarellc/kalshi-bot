"""Public evidence for the registered KXJOBLESSCLAIMS quoted-entry diagnostic.

Run with 'capture' to cache public receipts or 'replay' (no network) to regenerate.
"""

import argparse
import gzip
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from research.edge_forward.nba_store import atomic
from research.next_edges.claims_coverage import BASE, digest, number, public, read, save

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/claims-coverage"
RAW = ROOT / "data/raw/claims-coverage-v1"
SERIES = "KXJOBLESSCLAIMS"
FIELDS = (
    "ticker",
    "event_ticker",
    "status",
    "settlement_ts",
    "settlement_value_dollars",
    "result",
    "expiration_value",
    "market_type",
    "rules_primary",
    "rules_secondary",
    "fee_waiver_expiration_time",
    "notional_value_dollars",
)
DOCS = {
    "trades": "https://docs.kalshi.com/api-reference/market/get-trades",
    "historical_trades": "https://docs.kalshi.com/api-reference/historical/get-historical-trades",
    "direction_and_event_schema": "https://docs.kalshi.com/openapi.yaml",
    "series_changes": "https://docs.kalshi.com/api-reference/exchange/get-series-fee-changes",
    "pending_overrides": "https://docs.kalshi.com/api-reference/events/get-event-fee-changes",
    "direct_balance_precision_change_2026_05_28": "https://docs.kalshi.com/changelog",
    "old_fee_schedule": "https://www.cftc.gov/filings/orgrules/rule091222kexdcm003.pdf",
    "direct_fees": "https://docs.kalshi.com/getting_started/fee_rounding",
}


def reference_receipts(raw, capture):
    sources = {
        "openapi": DOCS["direction_and_event_schema"],
        "changelog": DOCS["direct_balance_precision_change_2026_05_28"] + ".md",
        "fee-rounding": DOCS["direct_fees"] + ".md",
        "prior-schedule": "https://kalshi-public-docs.s3.amazonaws.com/regulatory/notices/"
        "Kalshi%20Fee%20Schedule%20Filing%20for%20Posting.pdf",
    }
    receipts = {}
    for name, url in sources.items():
        directory = raw / "entry-docs"
        receipt_path, body_path = (
            directory / (name + ".json"),
            directory / (name + ".gz"),
        )
        if not (receipt_path.is_file() and body_path.is_file()):
            if not capture:
                raise FileNotFoundError(f"Missing source documentation: {name}")
            with urlopen(
                Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15
            ) as response:
                body = response.read()
                receipt = {
                    "url": url,
                    "http_date": response.headers.get("Date"),
                    "received_utc": datetime.now(UTC).isoformat(),
                    "sha256": digest(body),
                    "file": body_path.name,
                }
            atomic(body_path, gzip.compress(body, mtime=0))
            save(receipt_path, receipt)
        receipt = read(receipt_path)
        body = gzip.decompress(body_path.read_bytes())
        if receipt["url"] != url or digest(body) != receipt["sha256"]:
            raise ValueError(f"Source documentation mismatch: {name}")
        receipts[name] = receipt
    return receipts


def clock(s):
    value = datetime.fromisoformat(s)
    if value.utcoffset() is None:
        raise ValueError("Missing UTC offset")
    return value


def registered_rows(out):
    registration = read(out / "quote-estimate-registration.json")
    for key, name in (
        ("event_ledger_sha256", "event-ledger.json"),
        ("forecasts_sha256", "forecasts.json"),
        ("protocol_sha256", "quote-estimate-protocol.md"),
        ("quotes_archive_sha256", "candles.json.gz"),
    ):
        if digest((out / name).read_bytes()) != registration[key]:
            raise ValueError(f"Registered {name} changed")
    return read(out / "event-ledger.json"), registration


def pinned_markets(raw, out, rows):
    selected = {r["selected"]: r for r in rows}
    cutoff = clock(read(out / "markets-cutoff.json")["cutoff"]["market_settled_ts"])
    settlements, events = {}, {}
    for ref in read(out / "markets-requests.json").values():
        path = ref["path"]
        if ref["params"].get("series_ticker") != SERIES:
            continue
        if path not in ("/markets", "/historical/markets", "/events"):
            continue
        fname = ref["body_file"]
        body = gzip.decompress((raw / "markets" / fname).read_bytes())
        if digest(body) != ref["sha256"]:
            raise ValueError(f"Corrupt pinned market response {fname}")
        obj = json.loads(body)
        if path == "/events":
            for event in obj["events"]:
                events[event["event_ticker"]] = {
                    **{
                        k: event.get(k)
                        for k in (
                            "last_updated_ts",
                            "fee_type_override",
                            "fee_multiplier_override",
                        )
                    },
                    "catalog_source_sha256": ref["sha256"],
                }
            continue
        for m in obj["markets"]:
            t = m["ticker"]
            if t not in selected:
                continue
            st = m.get("settlement_ts")
            if st and (clock(st) < cutoff) != (path == "/historical/markets"):
                continue
            if m["event_ticker"] != selected[t]["event"]:
                raise ValueError(f"Event mismatch for {t}")
            record = {k: m.get(k) for k in FIELDS}
            payout = number(m.get("settlement_value_dollars"))
            final = m.get("status") in ("finalized", "settled")
            if not (final and payout is not None and 0 <= payout <= 1):
                record["settlement_value_dollars"] = None
            record.update(source_sha256=ref["sha256"], source_file="markets/" + fname)
            if t in settlements and settlements[t] != record:
                raise ValueError(f"Conflicting settlement {t}")
            settlements[t] = record
    if set(settlements) != set(selected):
        raise ValueError("Incomplete selected market archive")
    return settlements, events


class Evidence:
    def __init__(self, directory, capture):
        self.directory = directory
        self.capture = capture
        self.refs = {}

    def get(self, path, params):
        url = BASE + path + ("?" + urlencode(params) if params else "")
        key = digest(url.encode())
        if not self.capture and not all(
            (self.directory / (key + suf)).is_file()
            for suf in (".json.gz", ".receipt.json")
        ):
            raise FileNotFoundError(f"Missing pinned receipt for {url}")
        data, ref = public(self.directory, path, params)
        self.refs[key] = ref
        return key, data

    def pages(self, path, params, field):
        rows, keys, cursors = [], [], set()
        while True:
            key, data = self.get(path, params)
            if not isinstance(data[field], list):
                raise TypeError("Invalid page data")
            keys.append(key)
            rows.extend(data[field])
            cursor = data.get("cursor")
            if not cursor:
                return keys, rows
            if cursor in cursors:
                raise ValueError("Repeated pagination cursor")
            cursors.add(cursor)
            params = {**params, "cursor": cursor}


def fees(api, events):
    series_ref, response = api.get("/series/" + SERIES, {})
    item = response["series"]
    if item["ticker"] != SERIES:
        raise ValueError("Unexpected series fee")
    refs, changes = api.pages(
        "/series/fee_changes",
        {"series_ticker": SERIES, "show_historical": "true"},
        "series_fee_change_arr",
    )
    if any(r.get("series_ticker") != SERIES for r in changes):
        raise ValueError("Mixed series in fee history")
    ov_refs, pending = api.pages(
        "/events/fee_changes", {"limit": 1000}, "event_fee_changes"
    )
    return {
        SERIES: {
            **{k: item[k] for k in ("fee_type", "fee_multiplier")},
            "changes": changes,
        },
        "overrides": [f for f in pending if f["event_ticker"] in events],
    }, {"series": series_ref, "changes": refs, "pending_event_overrides": ov_refs}


def assess_fees(event_meta, arrival, info):
    changed = event_meta.get("last_updated_ts")
    asof = bool(changed and clock(changed) <= arrival)
    no_extra = all(
        event_meta.get(k) is None
        for k in ("fee_type_override", "fee_multiplier_override")
    )
    history = info[SERIES]["changes"]
    base_known = not history or any(
        clock(c["scheduled_ts"]) <= arrival for c in history
    )
    verified = bool(base_known and asof and no_extra)
    if not base_known:
        reason = "series baseline before first dated change is unknown"
    elif not asof:
        reason = "event metadata last updated after entry; pending-only endpoint cannot verify historical overrides"
    elif not no_extra:
        reason = "event-specific override present; requires a dated fee input"
    else:
        reason = "event metadata last updated before entry with no fee override; dated series fee applies"
    return {
        "fee_verified": verified,
        "fee_evidence_status": reason,
        "event_fee_metadata": event_meta,
        "series_fee_identified": base_known,
        "cost_quantum_dollars": "0.01"
        if arrival.date() < date(2026, 5, 28)
        else "0.0001",
    }


def directional_side(trade):
    vocab = {"yes": "YES", "no": "NO"}
    canonical = [
        vocab.get(trade[k])
        for k in ("taker_outcome_side", "taker_side")
        if trade.get(k)
    ]
    if trade.get("taker_book_side"):
        canonical.append({"bid": "YES", "ask": "NO"}.get(trade["taker_book_side"]))
    return canonical[0] if len(set(canonical)) == 1 else None


def price(trade, side):
    key = side.lower() + "_price"
    if trade.get(key + "_dollars") is not None:
        return number(trade[key + "_dollars"])
    old = number(trade.get(key))
    return old / 100 if old is not None else None


def support(trade, side, limit):
    """Return True, False or unknown for one ordinary same-risk-direction print."""
    size = number(trade.get("count_fp", trade.get("count")))
    paid = price(trade, side)
    direction = directional_side(trade)
    block = trade.get("is_block_trade")
    if (
        block is True
        or (direction and direction != side)
        or (size is not None and size < 1)
    ):
        return False
    if paid is not None and 0 <= paid <= 1 and paid > limit:
        return False
    if (
        block is not False
        or direction is None
        or size is None
        or paid is None
        or not 0 <= paid <= 1
    ):
        return None
    return True


def tape(api, row, cutoff):
    arrival = clock(row["arrival_et"])
    last = arrival + timedelta(seconds=15)
    strictly_after = int(arrival.timestamp())
    lo, hi = strictly_after - 1, strictly_after + 16
    edge = int(cutoff.timestamp())
    if cutoff.timestamp() != edge:
        raise ValueError("Nonintegral public tier boundary")
    paths = [
        ("/historical/trades", lo, min(hi, edge)),
        ("/markets/trades", max(lo, edge), hi),
    ]
    keys, unique = [], {}
    total = 0
    for path, left, right in paths:
        if left >= right:
            continue
        page_keys, page_rows = api.pages(
            path,
            {"ticker": row["selected"], "min_ts": left, "max_ts": right, "limit": 1000},
            "trades",
        )
        keys.extend(page_keys)
        for trade in page_rows:
            tid = trade.get("trade_id")
            if not tid or trade.get("ticker") != row["selected"]:
                raise ValueError("Missing trade ID or wrong market")
            if tid in unique and unique[tid] != trade:
                raise ValueError("Conflicting trade ID")
            unique[tid] = trade
            total += 1
    seen = sorted(
        (x for x in unique.values() if arrival < clock(x["created_time"]) <= last),
        key=lambda x: (clock(x["created_time"]), x["trade_id"]),
    )
    tape_row = {
        "complete": True,
        "arrival": arrival.isoformat(),
        "through": last.isoformat(),
        "refs": keys,
        "raw_count": total,
        "duplicate_count": total - len(unique),
        "padded_only_count": len(unique) - len(seen),
        "print_count": len(seen),
        "prints": seen,
    }
    unclear = set()
    for arm in ("candidate", "control"):
        side = row[arm + "_side"]
        q = row["arrival_quote"]
        px = (
            number(q["ask_cents"]) if side == "YES" else 100 - number(q["bid_cents"])
        ) / 100
        ids, ambiguous = [], []
        for trade in seen:
            result = support(trade, side, px)
            if result is True:
                ids.append(trade["trade_id"])
            elif result is None:
                ambiguous.append(trade["trade_id"])
        tape_row[arm + "_supported"] = True if ids else None if ambiguous else False
        tape_row[arm + "_support_ids"] = ids
        tape_row[arm + "_ambiguous_ids"] = ambiguous
        unclear.update(ambiguous)
    tape_row["ambiguous_count"] = len(unclear)
    return tape_row


def build(out, raw, capture=False):
    rows, reg = registered_rows(out)
    market, events = pinned_markets(raw, out, rows)
    api = Evidence(raw / "entry", capture)
    k, cutoff = api.get("/historical/cutoff", {})
    cc = clock(cutoff["trades_created_ts"])
    paired = [r for r in rows if r["priceable"]]
    info, refs = fees(api, {r["event"] for r in paired})
    tapes = {}
    for r in paired:
        ev = r["event"]
        t = r["selected"]
        tapes[t] = {
            **tape(api, r, cc),
            **assess_fees(events[ev], clock(r["arrival_et"]), info),
        }
    return {
        "registration": reg,
        "settlements": market,
        "fee_info": info,
        "fee_refs": refs,
        "tape": tapes,
        "cutoff_ref": k,
        "cutoff": cutoff,
        "receipt_directory": "data/raw/claims-coverage-v1/entry",
        "requests": api.refs,
        "documentation": DOCS,
        "documentation_receipts": reference_receipts(raw, capture),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("capture", "replay"))
    p.add_argument("--output", type=Path, default=OUT / "entry-evidence.json")
    args = p.parse_args()
    data = build(OUT, RAW, args.mode == "capture")
    save(args.output, data)
    print(
        f"{len(data['settlements'])} settlements, {len(data['tape'])} complete trade windows"
    )


if __name__ == "__main__":
    main()
