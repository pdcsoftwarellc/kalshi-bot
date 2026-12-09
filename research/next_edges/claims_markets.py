"""Outcome-blind listing and rule inventory of the dated KXJOBLESSCLAIMS boards."""

import argparse
import fcntl
import gzip
import hashlib
import json
import re
import tempfile
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

import httpx

SERIES = "KXJOBLESSCLAIMS"
END = date(2026, 12, 7)
ROOT = Path(__file__).resolve().parents[2]
MAIN = Path("/Users/hyperionpett/code/kalshi-bot")
DEFAULT_MAIN = MAIN if MAIN.is_dir() else ROOT
BASE = "https://external-api.kalshi.com/trade-api/v2"
ET = ZoneInfo("America/New_York")
CATALOG_KEY = "ed7d9ae780eb310d1070dc93772eef963c45e5e5eee97b50cfb1bfb2137fecc6"
FIELDS = (
    "ticker",
    "event_ticker",
    "title",
    "subtitle",
    "yes_sub_title",
    "no_sub_title",
    "market_type",
    "strike_type",
    "floor_strike",
    "cap_strike",
    "custom_strike",
    "rules_primary",
    "rules_secondary",
    "early_close_condition",
    "open_time",
    "created_time",
    "close_time",
    "latest_expiration_time",
    "expected_expiration_time",
    "settlement_ts",
    "status",
    "fee_waiver_expiration_time",
)
NUMBER = r"(\d{1,3}(?:,\d{3})+|\d+)"
WEEK = re.compile(
    r"\bweek\s+end(?:ing|ed)\s+(?:on\s+)?(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?([A-Za-z]{3,12}\.?)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,\s*|\s+)(\d{4})",
    re.IGNORECASE,
)


def hashbytes(raw):
    return hashlib.sha256(raw).hexdigest()


def atomic(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    data = (
        json.dumps(obj, sort_keys=True, indent=None if p.suffix == ".gz" else 2) + "\n"
    ).encode()
    if p.suffix == ".gz":
        data = gzip.compress(data, mtime=0)
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as fh:
        fh.write(data)
        tmp = Path(fh.name)
    tmp.replace(p)


def read(p):
    raw = p.read_bytes()
    return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)


def now():
    return datetime.now(UTC).isoformat()


def event_day(ticker):
    return datetime.strptime(ticker.removeprefix(SERIES + "-"), "%y%b%d").date()


def day_clock(ticker):
    d = event_day(ticker) - timedelta(days=1)
    return datetime.combine(d, datetime.min.time(), ET).replace(hour=10).astimezone(UTC)


def week(text):
    match = WEEK.search(text or "")
    if not match:
        return None
    month, day, year = match.groups()
    return datetime.strptime(f"{month[:3]} {day} {year}", "%b %d %Y").date().isoformat()


def direction(text):
    """Parse a claim count from the written condition, never a ticker suffixed number."""
    t = (text or "").replace("–", "-").replace("—", "-")
    patterns = [
        (
            ">=",
            r"\b(?:at least|greater than or equal to|more than or equal to|no (?:fewer|less) than)\s+",
        ),
        ("<=", r"\b(?:at most|less than or equal to|no more than|up to)\s+"),
        (">", r"\b(?:greater than|more than|above|over|exceeds?)\s+"),
        ("<", r"\b(?:less than|fewer than|below|under)\s+"),
    ]

    def claims(v):
        return int(v.replace(",", ""))

    rg = re.search(
        r"\b(?:between|from)\s+" + NUMBER + r"\s+(?:and|to)\s+" + NUMBER,
        t,
        re.IGNORECASE,
    )
    if rg:
        return "range", None, claims(rg[1]), claims(rg[2])
    for op, pattern in patterns:
        m = re.search(pattern + NUMBER, t, re.IGNORECASE)
        if m:
            count = claims(m[1])
            return (
                op,
                count,
                count if op in (">", ">=") else None,
                count if op in ("<", "<=") else None,
            )
    return "unknown", None, None, None


def describe(m, e):
    desc = {k: m.get(k) for k in FIELDS}
    op, threshold, low, high = direction(desc["rules_primary"])
    op2, sub_th, _, _ = direction(desc["yes_sub_title"])
    meta_type = {
        "greater": ">",
        "greater_or_equal": ">=",
        "less": "<",
        "less_or_equal": "<=",
        "between": "range",
    }.get(desc["strike_type"])
    numeric = (
        desc["floor_strike"]
        if op in (">", ">=")
        else desc["cap_strike"]
        if op in ("<", "<=")
        else None
    )
    rule_week = week(desc["rules_primary"])
    eweek = week(e.get("sub_title")) or week(e.get("title"))
    d = day_clock(m["event_ticker"])
    if op != "unknown" and op2 != "unknown" and (op != op2 or threshold != sub_th):
        match = False
    else:
        match = True
    meta_ok = (not meta_type or meta_type == op) and (
        numeric is None or threshold is None or Decimal(str(numeric)) == threshold
    )
    desc.update(
        comparator=op,
        threshold=threshold,
        strike=threshold,
        lower_bound=low,
        upper_bound=high,
        rule_week_ending=rule_week,
        event_subtitle_week_ending=eweek,
        event_subtitle=e.get("sub_title"),
        event_title=e.get("title"),
        decision_utc=d.isoformat(),
        release_date=event_day(m["event_ticker"]).isoformat(),
        open_at_decision=(
            datetime.fromisoformat(desc["open_time"])
            <= d
            < datetime.fromisoformat(desc["close_time"])
        )
        if desc["open_time"] and desc["close_time"]
        else None,
        native_comparator=meta_type,
        subtitle_consistent=match,
        native_fields_consistent=meta_ok,
    )
    return desc


class Public:
    def __init__(self, main):
        self.main = main
        self.raw = main / "data/raw/claims-coverage-v1/markets"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.owned = main / "data/raw/research-idea-inventory-20261208"
        self.refs = {}
        self.index = {}
        self.client = httpx.Client(base_url=BASE, timeout=16, follow_redirects=False)
        for p in sorted(self.owned.glob("*.receipt.json")):
            source = read(p)
            parsed = urlsplit(source.get("url", ""))
            route = parsed.path.removeprefix("/trade-api/v2")
            if route not in ("/events", "/markets", "/historical/markets"):
                continue
            query = dict(parse_qsl(parsed.query))
            if query.get("series_ticker") != SERIES and not query.get(
                "event_ticker", ""
            ).startswith(SERIES + "-"):
                continue
            self.index[self.key(route, query)] = (
                p.with_name(p.name.replace(".receipt.json", ".json.gz")),
                source,
            )

    @staticmethod
    def key(path, params):
        return hashbytes(
            json.dumps(
                [path, {k: str(v) for k, v in params.items()}], sort_keys=True
            ).encode()
        )

    def get(self, route, params, *, refresh=False, owned_only=False):
        key = self.key(route, params)
        refpath = self.raw / (key + ".receipt.json")
        if not refresh and refpath.exists():
            ref = read(refpath)
            body_path = self.raw / ref["body_file"]
            assert hashbytes(gzip.decompress(body_path.read_bytes())) == ref["sha256"]
            self.refs[key] = ref
            return key, read(body_path)
        candidate = self.index.get(key)
        if not refresh and not candidate:
            native = hashbytes(json.dumps([route, params], sort_keys=True).encode())
            for dr in (
                self.main / "data/raw/cost-research-v1",
                self.main / "data/raw/edge-ideas-20261208",
                ROOT / "data/raw/edge-search-120-c",
            ):
                for ext in (".json", ".json.gz"):
                    p = dr / (native + ext)
                    if p.is_file():
                        candidate = (p, None)
                        break
                if candidate:
                    break
        if candidate and not refresh:
            old, source = candidate
            native = old.read_bytes()
            raw = gzip.decompress(native) if native[:2] == b"\x1f\x8b" else native
            if source:
                assert hashbytes(raw) == source["sha256"]
            provenance = "owned"
            sent = None
            received = (
                source["received_utc"]
                if source
                else datetime.fromtimestamp(old.stat().st_mtime, UTC).isoformat()
            )
            httpdate = None
            original = str(old)
        else:
            if owned_only:
                return None, None
            clock = self.main / "data/raw/edge-search-120-global-read-clock"
            for n in range(4):
                with clock.open("a+") as f:
                    fcntl.flock(f, fcntl.LOCK_EX)
                    f.seek(0)
                    prior = float(f.read() or 0)
                    time.sleep(max(0, min(0.7, prior + 0.7 - time.monotonic())))
                    f.seek(0)
                    f.truncate()
                    f.write(str(time.monotonic()))
                    f.flush()
                sent = now()
                try:
                    response = self.client.get(route, params=params)
                    if response.status_code in (429, 500, 502, 503, 504) and n < 3:
                        time.sleep(2**n)
                        continue
                    response.raise_for_status()
                    raw = response.content
                    received = now()
                    httpdate = response.headers.get("date")
                    break
                except httpx.TransportError:
                    if n == 3:
                        raise
                    time.sleep(2**n)
            provenance = "public"
            original = None
        body = json.loads(raw)
        digest = hashbytes(raw)
        file = digest + ".json.gz"
        content = self.raw / file
        if not content.exists():
            with tempfile.NamedTemporaryFile(dir=self.raw, delete=False) as f:
                f.write(gzip.compress(raw, mtime=0))
                tmp = Path(f.name)
            tmp.replace(content)
        ref = {
            "path": route,
            "params": params,
            "source": provenance,
            "source_file": original,
            "sent_utc": sent,
            "received_utc": received,
            "http_date": httpdate,
            "sha256": digest,
            "body_file": file,
        }
        atomic(refpath, ref)
        self.refs[key] = ref
        return key, body

    def pages(self, route, field, **params):
        refs = []
        rows = []
        seen = set()
        while True:
            k, data = self.get(route, params)
            refs.append(k)
            rows.extend(data[field])
            cur = data.get("cursor")
            if not cur:
                return refs, rows
            if cur in seen:
                raise ValueError("repeated public cursor")
            seen.add(cur)
            params["cursor"] = cur


def collect(main):
    out = main / "research/results/claims-coverage"
    out.mkdir(parents=True, exist_ok=True)
    api = Public(main)
    try:
        ck, cut = api.get("/historical/cutoff", {}, refresh=True)
        limit = datetime.fromisoformat(cut["market_settled_ts"])
        atomic(
            out / "markets-cutoff.json",
            {"cutoff": cut, "receipt": api.refs[ck], "cache_key": ck},
        )
        evrefs, ev = api.pages("/events", "events", series_ticker=SERIES, limit=200)
        roster = {
            e["event_ticker"]: e
            for e in ev
            if e["series_ticker"] == SERIES and event_day(e["event_ticker"]) <= END
        }
        assert len(ev) == len({e["event_ticker"] for e in ev}) and len(roster) == 67
        counts = Counter(event_day(e).isoformat() for e in roster)
        assert max(counts.values()) == 1
        board = {}
        pre = {}
        source_ref = {}
        errors = {}
        seed = {}
        for event in sorted(roster):
            for path in ("/markets", "/historical/markets"):
                k, raw = api.get(
                    path, {"event_ticker": event, "limit": 1000}, owned_only=True
                )
                if raw is not None and raw.get("markets") and not raw.get("cursor"):
                    descriptors = [
                        describe(m, roster[event])
                        for m in raw["markets"]
                        if m["event_ticker"] == event
                    ]
                    if len(descriptors) == len(raw["markets"]):
                        seed[event] = descriptors
                        pre[event] = k
        # Publish owned fixtures immediately; rows will be cross-checked against full series pages.
        board.update(seed)
        atomic(out / "markets.json", board)
        atomic(
            out / "markets-initial-inventory.json",
            {
                "catalog_count": len(ev),
                "eligible": len(roster),
                "owned_complete_event_pages": pre,
                "decisions": {e: day_clock(e).isoformat() for e in roster},
            },
        )
        by_event = defaultdict(dict)
        series_keys = {}
        series_errors = {}
        for route in ("/markets", "/historical/markets"):
            try:
                keys, rows = api.pages(
                    route, "markets", series_ticker=SERIES, limit=1000
                )
                series_keys[route] = keys
                for raw in rows:
                    event = raw.get("event_ticker")
                    if event not in roster:
                        continue
                    if raw.get("settlement_ts"):
                        archived = datetime.fromisoformat(raw["settlement_ts"]) < limit
                        if archived != (route == "/historical/markets"):
                            continue
                    m = describe(raw, roster[event])
                    ticker = m["ticker"]
                    prev = by_event[event].setdefault(ticker, m)
                    if prev != m:
                        raise ValueError(
                            "conflicting same-ticker descriptors: " + ticker
                        )
                    source_ref.setdefault(event, []).append(route)
                board.update(
                    {e: [rows[t] for t in sorted(rows)] for e, rows in by_event.items()}
                )
                atomic(out / "markets.json", board)
            except (ValueError, KeyError, httpx.HTTPError) as exc:
                series_errors[route] = str(exc)
        for event in sorted(roster):
            if by_event.get(event) and not series_errors:
                continue
            try:
                direct = {}
                # Conditional fallback for absent or incompletely returned series pages.
                paths = (
                    ("/markets",)
                    if day_clock(event) > limit
                    else ("/historical/markets", "/markets")
                )
                route_ids = []
                for route in paths:
                    ids, rows = api.pages(
                        route, "markets", event_ticker=event, limit=1000
                    )
                    route_ids += ids
                    for row in rows:
                        if row["event_ticker"] != event:
                            raise ValueError("foreign event")
                        if row.get("settlement_ts") and (
                            datetime.fromisoformat(row["settlement_ts"]) < limit
                        ) != (route == "/historical/markets"):
                            continue
                        desc = describe(row, roster[event])
                        if desc["ticker"] in direct and direct[desc["ticker"]] != desc:
                            raise ValueError("conflicting market")
                        direct[desc["ticker"]] = desc
                by_event[event] = direct
                source_ref[event] = route_ids
                board[event] = [direct[t] for t in sorted(direct)]
                atomic(out / "markets.json", board)
                if not direct:
                    errors[event] = "complete routed pagination returned no markets"
            except (ValueError, KeyError, httpx.HTTPError) as exc:
                errors[event] = "incomplete routed pagination: " + str(exc)
        owned_check = {}
        for e, old in seed.items():
            new = {r["ticker"]: r for r in board.get(e, [])}
            same_ids = {r["ticker"] for r in old} == set(new)
            diff = sorted(
                [
                    r["ticker"]
                    for r in old
                    if r["ticker"] in new
                    and any(r[k] != new[r["ticker"]][k] for k in FIELDS)
                ]
            )
            owned_check[e] = {"same_tickers": same_ids, "changed_descriptors": diff}
        coverage = {}
        for e in sorted(roster):
            rs = board.get(e, [])
            coverage[e] = {
                "date": event_day(e).isoformat(),
                "decision_utc": day_clock(e).isoformat(),
                "markets": len(rs),
                "status": "incomplete"
                if e in errors and rs
                else "missing"
                if e in errors
                else "complete",
                "reason": errors.get(e),
                "source_routes": sorted(set(source_ref.get(e, []))),
                "catalog_title": roster[e].get("title"),
                "catalog_subtitle": roster[e].get("sub_title"),
            }
        atomic(out / "markets.json", board)
        atomic(out / "markets-requests.json", api.refs)
        atomic(
            out / "markets-coverage.json",
            {
                "catalog_pages": evrefs,
                "cutoff_key": ck,
                "series_pages": series_keys,
                "series_failures": series_errors,
                "eligible_events": len(roster),
                "first_date": min(counts),
                "last_date": max(counts),
                "total_markets": sum(len(rs) for rs in board.values()),
                "events": coverage,
                "missing_or_incomplete": errors,
                "verified_owned_pages": owned_check,
                "markets_sha256": hashbytes((out / "markets.json").read_bytes()),
            },
        )
    finally:
        api.client.close()


def rule_audit(boards):
    """Read every individual rule, keeping header mismatches separate from rulebook exceptions."""
    rows = [r for rs in boards.values() for r in rs]
    header_mismatch = []
    non_saturday = []
    within = {}
    false_native = []
    symbol_diff = []
    subtitle_unparsed = []
    for event, rs in sorted(boards.items()):
        groups = defaultdict(list)
        for r in rs:
            text_day = week(r["rules_primary"])
            groups[str(text_day)].append(r["ticker"])
            info = {
                "ticker": r["ticker"],
                "strike": r["threshold"],
                "rule_week_ending": text_day,
                "header_week_ending": week(r["event_subtitle"]),
                "rules_primary": r["rules_primary"],
            }
            if text_day != info["header_week_ending"]:
                header_mismatch.append(info)
            if text_day is None or date.fromisoformat(text_day).weekday() != 5:
                non_saturday.append(info)
            if not r["native_fields_consistent"] or not r["subtitle_consistent"]:
                false_native.append(r["ticker"])
            if direction(r["yes_sub_title"])[0] == "unknown":
                subtitle_unparsed.append(r["ticker"])
            if r["ticker"].rsplit("-", 1)[-1] != str(r["threshold"]):
                symbol_diff.append(r["ticker"])
        if len(groups) > 1:
            within[event] = dict(groups)
    return {
        "compared_strikes": len(rows),
        "comparators": dict(Counter(r["comparator"] for r in rows)),
        "missing_comparators": sum(r["comparator"] == "unknown" for r in rows),
        "native_strike_types": dict(Counter(r["strike_type"] for r in rows)),
        "nonempty_custom_strikes": sum(r["custom_strike"] is not None for r in rows),
        "native_or_subtitle_conflicts": false_native,
        "subtitle_comparator_unknown": subtitle_unparsed,
        "ticker_threshold_mismatches": symbol_diff,
        "with_explicit_seasonal_adjustment": sum(
            "seasonally adjusted" in (r["rules_primary"] or "").lower() for r in rows
        ),
        "decision_open_counts": dict(Counter(str(r["open_at_decision"]) for r in rows)),
        "within_event_week_splits": within,
        "rule_header_week_disagreements": header_mismatch,
        "rulebook_week_exceptions": non_saturday,
        "note": "The generic JOBLESS rulebook specifies a Saturday observation week. A conflicting event header is not evidence that all contracts in that event have the wrong week. A non-Saturday explicit individual rule is left ambiguous. No contract payout or reported claims count enters this audit.",
    }


def audit(main):
    out = main / "research/results/claims-coverage"
    api = Public(main)
    try:
        boards = read(out / "markets.json")
        coverage = read(out / "markets-coverage.json")
        base_refs = read(out / "markets-requests.json")
        analysis = rule_audit(boards)
        coverage["rule_audit"] = analysis
        atomic(out / "markets-coverage.json", coverage)
        key, series = api.get("/series/" + SERIES, {})
        url = series["series"]["contract_terms_url"]
        if url != "https://assets.kalshi.com/contract_terms/JOBLESS.pdf":
            raise ValueError("unexpected terms URL")
        terms_path = api.raw / "JOBLESS.pdf"
        meta_path = api.raw / "JOBLESS.receipt.json"
        if not terms_path.exists() or not meta_path.exists():
            sent = now()
            with httpx.Client(timeout=15, follow_redirects=False) as http:
                response = http.get(url)
                response.raise_for_status()
                data = response.content
            if not data.startswith(b"%PDF"):
                raise ValueError("expected official PDF")
            terms_path.write_bytes(data)
            atomic(
                meta_path,
                {
                    "url": url,
                    "sent_utc": sent,
                    "received_utc": now(),
                    "http_date": response.headers.get("date"),
                    "sha256": hashbytes(data),
                },
            )
        pdfref = read(meta_path)
        assert hashbytes(terms_path.read_bytes()) == pdfref["sha256"]
        # Series discovery and per-event enumeration are independent exchange responses.
        # Only the event's observed settlement partition is needed; series pagination already covers both tiers.
        ver = {}
        errors = {}
        for event in sorted(boards, key=event_day):
            try:
                record = coverage["events"][event]
                routes = record["source_routes"]
                if not routes or any(
                    r not in ("/markets", "/historical/markets") for r in routes
                ):
                    raise ValueError(
                        "event lacks an unambiguous partition for second enumeration"
                    )
                refs = []
                found = {}
                header = {
                    "title": record["catalog_title"],
                    "sub_title": record["catalog_subtitle"],
                }
                for route in routes:
                    ks, ms = api.pages(route, "markets", event_ticker=event, limit=1000)
                    refs += ks
                    for m in ms:
                        if m.get("event_ticker") != event:
                            raise ValueError("foreign event in event-specific response")
                        desc = describe(m, header)
                        old = found.setdefault(m["ticker"], desc)
                        if old != desc:
                            raise ValueError("conflicting repeated ticker")
                refmap = {r["ticker"]: r for r in boards[event]}
                miss = sorted(refmap.keys() - found.keys())
                added = sorted(found.keys() - refmap.keys())
                differ = {
                    t: [k for k in FIELDS if found[t][k] != refmap[t][k]]
                    for t in sorted(refmap.keys() & found.keys())
                    if found[t] != refmap[t]
                }
                ver[event] = {
                    "request_keys": refs,
                    "market_count": len(found),
                    "missing_tickers": miss,
                    "additional_tickers": added,
                    "changed_descriptor_fields": differ,
                }
                if miss or added or differ:
                    errors[event] = "different event-specific enumeration"
            except (ValueError, KeyError, httpx.HTTPError) as exc:
                errors[event] = str(exc)
        coverage["independent_event_enumeration"] = {
            "events_verified": len(ver) - len([e for e in errors if e in ver]),
            "boards_checked": len(ver),
            "error_by_event": errors,
            "events": ver,
        }
        coverage["generic_terms"] = {
            "series_ref": key,
            "document": pdfref,
            "source": series["series"]["settlement_sources"],
            "compared_to": "individual primary rule text",
            "interpretation": "Seasonally adjusted initial claims from the first official U.S. Department of Labor release, for a week ending Saturday. At least means >=. If delayed beyond expiration, the last available seasonally adjusted value is used. The series reference is current, not a vintage archive of historical amendments.",
        }
        atomic(out / "markets-coverage.json", coverage)
        retained = base_refs | api.refs
        atomic(out / "markets-requests.json", retained)
    finally:
        api.client.close()


def verify(main):
    out = main / "research/results/claims-coverage"
    raw = main / "data/raw/claims-coverage-v1/markets"
    coverage = read(out / "markets-coverage.json")
    boards = read(out / "markets.json")
    allrefs = read(out / "markets-requests.json")
    assert hashbytes((out / "markets.json").read_bytes()) == coverage["markets_sha256"]
    allowed = set(FIELDS) | set(
        describe(
            {k: None for k in FIELDS} | {"event_ticker": "KXJOBLESSCLAIMS-26DEC03"}, {}
        )
    )
    assert all(set(d) <= allowed for rows in boards.values() for d in rows)
    assert rule_audit(boards) == coverage["rule_audit"]
    bodies = {}
    for key, ref in allrefs.items():
        content = gzip.decompress((raw / ref["body_file"]).read_bytes())
        assert hashbytes(content) == ref["sha256"]
        bodies[key] = json.loads(content)
    official = coverage["generic_terms"]["document"]
    assert hashbytes((raw / "JOBLESS.pdf").read_bytes()) == official["sha256"]
    for event, entry in coverage["independent_event_enumeration"]["events"].items():
        meta = coverage["events"][event]
        hdr = {"title": meta["catalog_title"], "sub_title": meta["catalog_subtitle"]}
        rebuilt = {
            m["ticker"]: describe(m, hdr)
            for k in entry["request_keys"]
            for m in bodies[k]["markets"]
        }
        assert [rebuilt[k] for k in sorted(rebuilt)] == boards[event]
    if (
        coverage["missing_or_incomplete"]
        or coverage["independent_event_enumeration"]["error_by_event"]
    ):
        raise ValueError("see coverage manifest for missing or unverified boards")
    print(
        json.dumps(
            {
                "events": len(boards),
                "markets": sum(map(len, boards.values())),
                "hash": coverage["markets_sha256"],
                "verified_events": coverage["independent_event_enumeration"][
                    "events_verified"
                ],
                "distinct_rulebook_week_exceptions": len(
                    coverage["rule_audit"]["rulebook_week_exceptions"]
                ),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--main", type=Path, default=DEFAULT_MAIN)
    p.add_argument(
        "action", choices=("collect", "audit", "verify"), nargs="?", default="verify"
    )
    args = p.parse_args()
    main = args.main.resolve()
    if args.action == "collect":
        collect(main)
    if args.action in ("collect", "audit"):
        audit(main)
    verify(main)
