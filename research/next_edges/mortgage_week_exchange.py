"""Public GET receipts for the single December 10 Freddie Mac mortgage-market observation."""

import fcntl
import gzip
import hashlib
import json
import math
import os
import re
import tempfile
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

from research.next_edges.mortgage_survey_history import pick

SERIES = "KX30YMORTW"
EVENT = SERIES + "-26DEC10"
DECISION = datetime(2026, 12, 9, 15, tzinfo=UTC).timestamp()
BASE = "https://external-api.kalshi.com/trade-api/v2"
PATTERN = re.compile(r"KX30YMORTW-(\d{2}[A-Z]{3}\d{2})-T(\d+(?:\.\d+)?)\Z")


class ReceiptError(RuntimeError):
    def __init__(self, message, refs):
        super().__init__(message)
        self.refs = list(refs)


def seconds(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("UTC offset required")
        return value.timestamp()
    if isinstance(value, str) and ("T" in value or "+" in value):
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError("UTC offset required")
        return parsed.timestamp()
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("invalid timestamp")
    return result


def decimal(value):
    if value is True or value is False:
        raise ValueError("boolean is not a decimal")
    num = Decimal(str(value))
    if not num.is_finite():
        raise ValueError("non-finite decimal")
    return num


def printed(value):
    if value is None:
        return None
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def assert_ticker(ticker, *, current=False):
    m = PATTERN.fullmatch(ticker)
    if not m or (current and not ticker.startswith(EVENT + "-")):
        raise ValueError("market outside allowed mortgage series or observation")
    date = datetime.strptime(m[1], "%y%b%d").date()
    return date, decimal(m[2])


def write_once(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("immutable receipt collision")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        tmp = Path(f.name)
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError("concurrent receipt collision")
    finally:
        tmp.unlink(missing_ok=True)


def freshness(headers, sent, received, monotonic_elapsed, max_elapsed):
    try:
        raw_date = headers.get("Date")
        origin = parsedate_to_datetime(raw_date)
        if origin.tzinfo is None:
            raise ValueError("timezone missing")
        age = decimal(headers.get("Age", "0"))
        origin = origin.timestamp()
    except (TypeError, AttributeError, InvalidOperation, ValueError, OverflowError):
        return "missing or invalid HTTP Date/Age"
    if age != 0 or not math.floor(sent) - 1 <= origin <= math.ceil(received) + 1:
        return "stale or inconsistent HTTP Date/Age"
    if (
        received < sent
        or received - sent > max_elapsed
        or monotonic_elapsed > max_elapsed
    ):
        return "request round-trip or clock window exceeded"
    return None


def pace(raw_root):
    """Use the shared public-read clock when this stage lives under the repository's data/raw."""
    scope = Path(raw_root).resolve()
    common = next(
        (
            p
            for p in (scope, *scope.parents)
            if p.name == "raw" and p.parent.name == "data"
        ),
        None,
    )
    clock = (
        common / "edge-search-120-global-read-clock"
        if common
        else scope / "exchange-receipts/.read-clock"
    )
    clock.parent.mkdir(parents=True, exist_ok=True)
    with clock.open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        last = float(f.read() or 0)
        time.sleep(max(0, min(0.70, last + 0.70 - time.monotonic())))
        f.seek(0)
        f.truncate()
        f.write(str(time.monotonic()))
        f.flush()


def get(raw_root, stage, route, params=None, *, book=False):
    params = dict(params or {})
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", stage) or stage in (".", ".."):
        raise ValueError("invalid stage")
    allowed = route in (
        "/historical/cutoff",
        "/series/" + SERIES,
        "/series/fee_changes",
        "/events/fee_changes",
        "/markets",
        "/markets/orderbooks",
    ) or (
        route.startswith(("/markets/", "/historical/markets/"))
        and PATTERN.fullmatch(route.rsplit("/", 1)[-1])
    )
    if not allowed:
        raise ValueError("nonpublic or unexpected endpoint")
    root = Path(raw_root) / "exchange-receipts"
    pace(raw_root)
    sent = time.time()
    start = time.monotonic()
    raw = b""
    status = None
    headers = {}
    err = None
    url = BASE + route
    try:
        with httpx.Client(
            timeout=5.0 if book else 8.0,
            follow_redirects=False,
            headers={
                "User-Agent": "kalshi-bot/mortgage-read-only",
                "Cache-Control": "no-cache, max-age=0",
                "Pragma": "no-cache",
            },
        ) as client:
            response = client.get(url, params=params)
        raw = response.content
        status = response.status_code
        headers = response.headers
        url = str(response.request.url)
    except httpx.HTTPError as exc:
        err = type(exc).__name__ + ": " + str(exc)
    received = time.time()
    elapsed = time.monotonic() - start
    if err:
        quality = "transport_error"
    elif status != 200:
        quality = "http_error"
        err = f"HTTP {status}"
    else:
        err = freshness(headers, sent, received, elapsed, 10 if book else 12)
        quality = "stale_http" if err else "ok"
    body = None
    if quality == "ok":
        try:
            body = json.loads(raw)
            if not isinstance(body, dict):
                err = "expected JSON object"
                quality = "malformed"
        except (ValueError, UnicodeError) as exc:
            err = str(exc)
            quality = "malformed"
    payload_hash = hashlib.sha256(raw).hexdigest()
    body_path = Path("bodies") / (payload_hash + ".gz")
    write_once(root / body_path, gzip.compress(raw, mtime=0))
    info = {
        "stage": stage,
        "method": "GET",
        "url": url,
        "path": route,
        "params": params,
        "sent": sent,
        "received": received,
        "elapsed_seconds": elapsed,
        "http_status": status,
        "http_date": headers.get("Date"),
        "http_age": headers.get("Age"),
        "body_sha256": payload_hash,
        "body_file": str(body_path),
        "quality": quality,
        "error": err,
    }
    meta = (json.dumps(info, sort_keys=True, indent=2) + "\n").encode()
    refhash = hashlib.sha256(meta).hexdigest()
    ref_path = Path("requests") / stage / f"{int(sent * 1000000)}-{refhash}.json"
    write_once(root / ref_path, meta)
    ref = {**info, "receipt_file": str(ref_path), "receipt_sha256": refhash}
    return ref, body


def require(ref, body, refs):
    if ref["quality"] != "ok":
        raise ReceiptError(f"{ref['path']}: {ref['quality']} ({ref['error']})", refs)
    return body


def stage_ref(raw_root, stage, payload):
    root = Path(raw_root) / "exchange-receipts"
    data = (json.dumps(payload, sort_keys=True, indent=2, default=str) + "\n").encode()
    digest = hashlib.sha256(data).hexdigest()
    file = Path("stages") / stage / (digest + ".json")
    write_once(root / file, data)
    return str(file)


def select_market(raw_root, at, prior_rate):
    at = seconds(at)
    rate = decimal(prior_rate)
    if rate != Decimal("7.21"):
        raise ValueError(
            "this observation requires the December 3 prior of 7.21 percentage points"
        )
    if at > DECISION or time.time() >= DECISION:
        raise ReceiptError("selection must be observed before December 9 15:00 UTC", [])
    refs = []

    def read(path, **params):
        if time.time() >= DECISION:
            raise ReceiptError("selection deadline elapsed", refs)
        ref, body = get(raw_root, "selection", path, params)
        refs.append(ref)
        return require(ref, body, refs)

    def pages(path, field, **params):
        seen = set()
        rows = []
        while True:
            body = read(path, **params)
            rows.extend(body[field])
            cursor = body.get("cursor")
            if not cursor:
                return rows
            if cursor in seen:
                raise ReceiptError("repeated cursor for " + path, refs)
            seen.add(cursor)
            params["cursor"] = cursor

    try:
        markets = pages("/markets", "markets", event_ticker=EVENT, limit=1000)
        seen = {}
        for m in markets:
            assert_ticker(m["ticker"], current=True)
            if m.get("event_ticker") != EVENT or m.get("market_type") != "binary":
                raise ValueError("foreign market in target board")
            if m["ticker"] in seen and m != seen[m["ticker"]]:
                raise ValueError("conflicting market rows")
            seen[m["ticker"]] = m
        # The score uses the historical rule once on the full decision-time tradable roster.
        chosen = pick(
            [m for m in seen.values() if m.get("status") in ("active", "open")],
            rate,
            at,
        )
        if not chosen:
            raise ValueError("no eligible listed strict-above contract")
        _, tick_strike = assert_ticker(chosen["ticker"], current=True)
        strike = decimal(chosen["floor_strike"])
        if strike != tick_strike:
            raise ValueError("ticker and stated strike disagree")
        current = read("/series/" + SERIES)["series"]
        if current["ticker"] != SERIES:
            raise ValueError("fee series mismatch")
        changes = pages(
            "/series/fee_changes",
            "series_fee_change_arr",
            series_ticker=SERIES,
            show_historical="true",
        )
        if any(v.get("series_ticker", SERIES) != SERIES for v in changes):
            raise ValueError("foreign series in historical fee changes")
        overrides = pages(
            "/events/fee_changes", "event_fee_changes", event_ticker=EVENT, limit=1000
        )
        fees = {
            SERIES: {k: current[k] for k in ("fee_type", "fee_multiplier")},
            "overrides": [v for v in overrides if v["event_ticker"] == EVENT],
        }
        fees[SERIES]["changes"] = changes
        received = max(r["received"] for r in refs)
        if received >= DECISION:
            raise ValueError("selection receipt completed at or after the decision")
        result = {
            "market": chosen,
            "fee_info": fees,
            "strike": printed(strike),
            "sent": min(r["sent"] for r in refs),
            "received": received,
            "at": at,
            "prior_rate": printed(rate),
            "board_size": len(seen),
            "refs": refs,
        }
        result["selected_at"] = time.time()
        if result["selected_at"] >= DECISION:
            raise ValueError("selection processing completed at or after the decision")
        result["stage_file"] = stage_ref(raw_root, "selection", result)
        return result
    except ReceiptError:
        raise
    except (ArithmeticError, TypeError, KeyError, ValueError) as exc:
        raise ReceiptError("invalid selection evidence: " + str(exc), refs) from exc


def decode_book(obj, ticker):
    rows = obj["orderbooks"]
    if not isinstance(rows, list) or len(rows) != 1 or rows[0].get("ticker") != ticker:
        raise ValueError("one exact echoed market ticker required")
    book = rows[0]["orderbook_fp"]
    tops = {}
    sides = {side: book[side + "_dollars"] for side in ("yes", "no")}
    if any(not isinstance(levels, list) for levels in sides.values()):
        raise ValueError("missing fixed-point side array")
    for side, levels in sides.items():
        sizes = {}
        for level in levels:
            if not isinstance(level, list) or len(level) != 2:
                raise ValueError("malformed depth level")
            px, qty = map(decimal, level)
            if not 0 < px < 1 or qty <= 0:
                raise ValueError(
                    "depth requires a positive sub-dollar price and positive size"
                )
            if px in sizes:
                raise ValueError("duplicate price level")
            sizes[px] = qty
        best = max(sizes, default=None)
        tops[side] = (None, Decimal(0)) if best is None else (100 * best, sizes[best])
    y, ys = tops["yes"]
    n, ns = tops["no"]
    status = (
        "empty"
        if y is None and n is None
        else "only_no_bid"
        if y is None
        else "only_yes_bid"
        if n is None
        else "locked_or_crossed"
        if y + n >= 100
        else "two_sided"
    )
    return {
        "book_status": status,
        "valid": status == "two_sided",
        "yes_bid": printed(y),
        "yes_bid_size": printed(ys),
        "yes_ask": printed(100 - n) if n is not None else None,
        "yes_ask_size": printed(ns),
        "no_bid": printed(n),
        "no_bid_size": printed(ns),
        "no_ask": printed(100 - y) if y is not None else None,
        "no_ask_size": printed(ys),
    }


def book_result(raw_root, ticker, label, ref, body):
    result = {
        "ticker": ticker,
        "label": label,
        "sent": ref["sent"],
        "received": ref["received"],
        "http_date": ref["http_date"],
        "http_age": ref["http_age"],
        "valid": False,
        "book_status": ref["quality"],
        "error": ref["error"],
        "refs": [ref],
    }
    for side in ("yes", "no"):
        for k in ("bid", "ask"):
            result[f"{side}_{k}"] = result[f"{side}_{k}_size"] = None
    if ref["quality"] == "ok":
        try:
            result.update(decode_book(body, ticker))
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            InvalidOperation,
        ) as exc:
            result.update(book_status="malformed", error=str(exc))
    result["stage_file"] = stage_ref(raw_root, label, result)
    return result


def stored_book_attempts(raw_root, ticker, label):
    assert_ticker(ticker, current=True)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", label) or label in (".", ".."):
        raise ValueError("invalid book stage")
    root = Path(raw_root) / "exchange-receipts"
    attempts = []
    for path in sorted((root / "requests" / label).glob("*.json")):
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        ref = json.loads(raw)
        if path.stem.split("-")[-1] != digest:
            raise ReceiptError("corrupt stored request", [str(path)])
        if (
            ref["params"] != {"tickers": ticker}
            or ref["path"] != "/markets/orderbooks"
            or ref["stage"] != label
            or ref["method"] != "GET"
        ):
            raise ReceiptError(
                "stored book label already belongs to a different request", [str(path)]
            )
        body_bytes = gzip.decompress((root / ref["body_file"]).read_bytes())
        if hashlib.sha256(body_bytes).hexdigest() != ref["body_sha256"]:
            raise ReceiptError("corrupt stored book body", [str(path)])
        ref.update(receipt_sha256=digest, receipt_file=str(path.relative_to(root)))
        attempts.append(
            (ref, json.loads(body_bytes) if ref["quality"] == "ok" else None)
        )
    return sorted(
        attempts,
        key=lambda entry: (
            entry[0]["sent"],
            entry[0]["received"],
            entry[0]["receipt_sha256"],
        ),
    )


def first_response(attempts):
    first = attempts[0]
    if first[0]["quality"] == "transport_error" and len(attempts) > 1:
        retry = attempts[1]
        if (
            retry[0]["sent"] >= first[0]["received"]
            and retry[0]["received"] <= first[0]["sent"] + 10
        ):
            return retry
    return first


def recover_book(raw_root, ticker, label):
    """Recover a completed request, including an empty or failed observation, without any network call."""
    attempts = stored_book_attempts(raw_root, ticker, label)
    if not attempts:
        return None
    ref, body = first_response(attempts)
    return book_result(raw_root, ticker, label, ref, body)


def get_book(raw_root, ticker, label):
    """Read at most once per label, plus one immediate transport-failure retry if the caller asks again."""
    assert_ticker(ticker, current=True)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", label) or label in (".", ".."):
        raise ValueError("invalid book stage")
    lock_path = Path(raw_root) / "exchange-receipts" / "locks" / (label + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        attempts = stored_book_attempts(raw_root, ticker, label)
        if attempts and (
            len(attempts) > 1
            or attempts[0][0]["quality"] != "transport_error"
            or time.time() >= attempts[0][0]["sent"] + 10
        ):
            ref, body = first_response(attempts)
            return book_result(raw_root, ticker, label, ref, body)
        ref, body = get(
            raw_root, label, "/markets/orderbooks", {"tickers": ticker}, book=True
        )
        attempts.append((ref, body))
        ref, body = first_response(attempts)
        return book_result(raw_root, ticker, label, ref, body)


def get_settlement(raw_root, ticker):
    day, _ = assert_ticker(ticker)
    refs = []

    def call(path):
        ref, body = get(raw_root, "settlement", path)
        refs.append(ref)
        return ref, body

    ref, body = call("/historical/cutoff")
    body = require(ref, body, refs)
    try:
        cut = seconds(body["market_settled_ts"])
        event_start = datetime.combine(day, datetime.min.time(), UTC).timestamp()
        routes = (
            ["/historical/markets/", "/markets/"]
            if event_start < cut
            else ["/markets/", "/historical/markets/"]
        )
        for route in routes:
            ref, body = call(route + ticker)
            if ref["http_status"] == 404:
                continue
            m = require(ref, body, refs)["market"]
            if (
                m["ticker"] != ticker
                or m["event_ticker"] != ticker.rsplit("-", 1)[0]
                or m["market_type"] != "binary"
            ):
                raise ValueError("unexpected settlement market identity")
            if m.get("status") not in ("settled", "finalized"):
                if route == "/historical/markets/":
                    continue
                stage_ref(
                    raw_root,
                    "settlement",
                    {"ticker": ticker, "status": "not_finalized", "refs": refs},
                )
                return None
            if not m.get("settlement_ts"):
                raise ValueError("finalized market lacks a settlement timestamp")
            settled = seconds(m["settlement_ts"])
            if (settled < cut) != (route == "/historical/markets/"):
                continue
            payout = decimal(m["settlement_value_dollars"])
            if not 0 <= payout <= 1 or settled > ref["received"] + 1:
                raise ValueError("invalid finalized payout or clock")
            result = {
                "market": m,
                "sent": refs[0]["sent"],
                "received": max(r["received"] for r in refs),
                "refs": refs,
            }
            result["stage_file"] = stage_ref(raw_root, "settlement", result)
            return result
        raise ReceiptError("market absent from applicable settlement tiers", refs)
    except ReceiptError:
        raise
    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
        raise ReceiptError("invalid settlement evidence: " + str(exc), refs) from exc
