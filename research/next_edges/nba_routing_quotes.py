"""Public-only, cutoff-aware noon candle and dated fee inputs for NBA total routes."""

import argparse
import gzip
import hashlib
import json
import time
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx

from research.edge_search_120.pacing import before_public_get
from research.next_edges.claims_markets import atomic, read

OUT = Path("research/results/nba-total-routing")
SERIES = ("KXNBATOTAL", "KXNBATOTALPRECISE")
BASE = "https://external-api.kalshi.com/trade-api/v2"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stamp(s):
    return datetime.fromisoformat(s).timestamp()


def sorted_query(route, params):
    return route + "?" + urlencode(sorted((k, str(v)) for k, v in params.items()))


class Public:
    def __init__(self, out, capture):
        self.path = out / "quote-requests.json.gz"
        self.capture = capture
        self.idx = read(self.path) if self.path.exists() else {}
        self.owned = {}
        self.client = httpx.Client(timeout=16)
        if not capture:
            return
        folder = Path("data/raw/research-idea-inventory-20261208")
        for meta in sorted(folder.glob("*.receipt.json")):
            r = read(meta)
            u = urlsplit(r["url"])
            path = u.path.removeprefix("/trade-api/v2")
            params = dict(parse_qsl(u.query))
            if "KXNBATOTAL" not in r["url"] and path != "/events/fee_changes":
                continue
            if path not in (
                "/events",
                "/markets/candlesticks",
                "/series/fee_changes",
                "/events/fee_changes",
            ) and not path.startswith("/series/KXNBATOTAL"):
                continue
            self.owned[sorted_query(path, params)] = (
                meta.with_name(meta.name.replace(".receipt.json", ".json.gz")),
                r,
            )

    def get(self, route, params=None):
        params = params or {}
        key = sorted_query(route, params)
        if key not in self.idx:
            if not self.capture:
                raise ValueError("unrecorded request during offline replay: " + key)
            if key in self.owned:
                path, r = self.owned[key]
                body = gzip.decompress(path.read_bytes())
                if sha(body) != r["sha256"]:
                    raise ValueError("owned archive hash mismatch")
                rec = {
                    "origin": "owned",
                    "url": r["url"],
                    "received_utc": r.get("received_utc"),
                    "original_file": str(path),
                    "http_status": 200,
                }
            else:
                u = BASE + route
                for i in range(5):
                    before_public_get()
                    begin = datetime.now(UTC).isoformat()
                    try:
                        response = self.client.get(u, params=params)
                    except httpx.TransportError:
                        if i == 4:
                            raise
                        time.sleep(2**i)
                        continue
                    if response.status_code in (429, 500, 502, 503, 504) and i < 4:
                        time.sleep(2**i)
                        continue
                    break
                body = response.content
                rec = {
                    "origin": "fresh",
                    "url": str(response.request.url),
                    "http_status": response.status_code,
                    "sent_utc": begin,
                    "received_utc": datetime.now(UTC).isoformat(),
                    "server_date": response.headers.get("Date"),
                }
            rec.update(sha256=sha(body), response=body.decode())
            self.idx[key] = rec
            atomic(self.path, self.idx)
        rec = self.idx[key]
        if sha(rec["response"].encode()) != rec["sha256"]:
            raise ValueError("public request hash mismatch")
        return key, json.loads(rec["response"]) if rec["http_status"] == 200 else None

    def close(self):
        self.client.close()


def active_quote(bar):
    if not bar:
        return None
    vol = bar.get("volume_fp", bar.get("volume"))
    if vol is not None and Decimal(str(vol)) > 0:
        return True
    complete = True
    for side in ("yes_bid", "yes_ask"):
        part = bar.get(side) or {}
        low = part.get("low_dollars")
        high = part.get("high_dollars")
        if low is None or high is None:
            complete = False
        elif Decimal(str(high)) > Decimal(str(low)):
            return True
    return False if complete and vol is not None else None


def status(bar):
    if not bar:
        return "missing minute"
    v = [(bar.get(k) or {}).get("close_dollars") for k in ("yes_bid", "yes_ask")]
    if None in v:
        return "quote fields missing"
    b, a = map(Decimal, v)
    if not 0 < b < a < 1:
        return "invalid two-sided quote"
    return "valid two-sided quote"


def market_rows(selection):
    rows = {}
    for game, sel in selection.items():
        if sel["status"] != "matched":
            continue
        for side, series in (("standard", SERIES[0]), ("precise", SERIES[1])):
            m = sel[side]
            t = m["ticker"]
            if (
                not t.startswith(series + "-" + game + "-")
                or t in rows
                or m["event_ticker"] != series + "-" + game
            ):
                raise ValueError("wrong or duplicate contract identity")
            rows[t] = (sel["decision_ts"], sel["arrival_ts"], m)
    return rows


def prepare(api, selection, cutoff):
    rows = market_rows(selection)
    out = {}
    batches = defaultdict(list)
    for t, (d, a, m) in rows.items():
        if a != d + 60:
            raise ValueError("nonregistered clock")
        stamp_ = m.get("settlement_ts")
        group = (
            "unknown routing"
            if not stamp_
            else "historical"
            if stamp(stamp_) < stamp(cutoff["market_settled_ts"])
            else "current"
        )
        batches[(d, a, group)].append(t)

    def save(t, d, a, route, receipt, bars, error):
        select = {}
        for b in bars:
            clock = b["end_period_ts"]
            if clock not in (d, a):
                continue
            if clock in select and select[clock] != b:
                raise ValueError("conflicting repeated minute")
            select[clock] = b
        info = {
            "decision_ts": d,
            "arrival_ts": a,
            "route": route,
            "receipt": receipt,
            "receipt_sha256": api.idx[receipt]["sha256"] if receipt else None,
        }
        for name, at in (("decision", d), ("arrival", a)):
            b = select.get(at)
            info[name + "_bar"] = b
            info[name + "_status"] = error or status(b)
            info[name + "_active"] = active_quote(b)
        out[t] = info

    for (d, a, kind), tickers in sorted(batches.items()):
        params = {"start_ts": d - 60, "end_ts": a, "period_interval": 1}
        group = sorted(tickers)
        if kind == "unknown routing":
            for t in group:
                save(t, d, a, kind, None, [], "missing settlement timestamp")
        elif kind == "current":
            for i in range(0, len(group), 60):
                batch = group[i : i + 60]
                key, j = api.get(
                    "/markets/candlesticks",
                    {**params, "market_tickers": ",".join(batch)},
                )
                by = {}
                if j is not None:
                    for entry in j["markets"]:
                        t = entry["market_ticker"]
                        if t not in batch:
                            raise ValueError("returned unrequested ticker")
                        if t in by and by[t] != entry["candlesticks"]:
                            raise ValueError("conflicting duplicate market response")
                        by[t] = entry["candlesticks"]
                for t in batch:
                    save(
                        t,
                        d,
                        a,
                        kind,
                        key,
                        by.get(t, []),
                        "public request failed" if j is None else None,
                    )
        else:
            for t in group:
                key, j = api.get("/historical/markets/" + t + "/candlesticks", params)
                if j and j.get("ticker", j.get("market_ticker", t)) != t:
                    raise ValueError("wrong historical ticker")
                save(
                    t,
                    d,
                    a,
                    kind,
                    key,
                    (j or {}).get("candlesticks", []),
                    "public request failed" if j is None else None,
                )
    if set(out) != set(rows):
        raise ValueError("priced different universe")
    return out


def historical_fee_basis(fields, decision, arrival, waiver, series, pending):
    active_waiver = bool(waiver and stamp(waiver) > arrival)
    predates = bool(
        fields.get("last_updated_ts") and stamp(fields["last_updated_ts"]) <= decision
    )
    no_override = all(
        fields.get(k) is None for k in ("fee_type_override", "fee_multiplier_override")
    )
    history = series["changes"]
    known_base = not history or any(
        stamp(r["scheduled_ts"]) <= decision for r in history
    )
    contrary = any(stamp(r["scheduled_ts"]) <= arrival for r in pending)
    if active_waiver:
        return (
            True,
            "dated market waiver",
            "selected-market dated waiver covers both clocks",
        )
    if known_base and predates and no_override and not contrary:
        return (
            True,
            "dated event metadata",
            "event metadata last updated by decision; nullable, omit-empty event override fields are clear, applicable series fee used",
        )
    return (
        False,
        "series scenario only",
        "earlier event-specific fee not established by a dated unchanged descriptor or active waiver; changes API supplies pending entries only",
    )


def fee_evidence(api, selection):
    result = {}
    refs = []
    for series in SERIES:
        key, data = api.get("/series/" + series)
        if data is None or data["series"]["ticker"] != series:
            raise ValueError("missing or mismatched series fee descriptor")
        refs.append(key)
        meta = data["series"]
        key, hist = api.get(
            "/series/fee_changes", {"series_ticker": series, "show_historical": "true"}
        )
        if hist is None or any(
            r["series_ticker"] != series for r in hist["series_fee_change_arr"]
        ):
            raise ValueError("missing or mismatched series fee history")
        refs.append(key)
        result[series] = {
            "fee_type": meta["fee_type"],
            "fee_multiplier": meta["fee_multiplier"],
            "changes": hist["series_fee_change_arr"],
        }
    seen = set()
    pending = []
    q = {"limit": 1000}
    while True:
        key, answer = api.get("/events/fee_changes", q)
        if answer is None:
            raise ValueError("fee query failed")
        refs.append(key)
        pending.extend(answer["event_fee_changes"])
        if not (cursor := answer.get("cursor")):
            break
        if cursor in seen:
            raise ValueError("repeated pending fees cursor")
        seen.add(cursor)
        q = {**q, "cursor": cursor}
    quote_rows = market_rows(selection)
    by_event = {
        m["event_ticker"]: (d, a, t, m.get("fee_waiver_expiration_time"))
        for t, (d, a, m) in quote_rows.items()
    }
    descriptors = {}
    # The three already-owned public catalog pages cover the frozen game set.
    # Replay relies solely on the response bodies packed in quote-requests.
    lookup = set(api.idx) | set(api.owned)
    for query in sorted(lookup):
        if not query.startswith("/events?"):
            continue
        params = dict(parse_qsl(query.partition("?")[2]))
        if params.get("series_ticker") not in SERIES:
            continue
        ref, data = api.get("/events", params)
        if not data:
            continue
        for e in data["events"]:
            t = e["event_ticker"]
            if t not in by_event:
                continue
            f = {
                k: e.get(k)
                for k in (
                    "fee_type_override",
                    "fee_multiplier_override",
                    "last_updated_ts",
                )
            }
            f["override_keys_present"] = [
                k for k in ("fee_type_override", "fee_multiplier_override") if k in e
            ]
            if t in descriptors and descriptors[t]["fields"] != f:
                raise ValueError("conflicting event fee metadata")
            descriptors[t] = {"fields": f, "receipt": ref}
    events = {}
    for ev, (d, a, t, waiver) in sorted(by_event.items()):
        meta = descriptors.get(ev, {"fields": {}, "receipt": None})
        dated_waiver = bool(waiver and stamp(waiver) > a)
        verified, basis, reason = historical_fee_basis(
            meta["fields"],
            d,
            a,
            waiver,
            result[ev.partition("-")[0]],
            [r for r in pending if r["event_ticker"] == ev],
        )
        events[ev] = {
            "verified": verified,
            "basis": basis,
            "reason": reason,
            "market_ticker": t,
            "fee_waiver_expiration_time": waiver,
            "decision_waived": bool(waiver and stamp(waiver) > d),
            "arrival_waived": dated_waiver,
            "catalog_last_updated_before_decision": bool(
                meta["fields"].get("last_updated_ts")
                and stamp(meta["fields"]["last_updated_ts"]) <= d
            ),
            **meta,
        }
    result.update(
        overrides=[r for r in pending if r["event_ticker"] in by_event],
        event_fee_evidence=events,
        ordinary_series_fees_supported=True,
        metadata_basis={
            "schema": "https://docs.kalshi.com/openapi.yaml",
            "object": "EventData",
            "sha256": "1f83cfa01983f333c7a39d4b29aaec1b011f0b9826699c1e001f78f18c5dd33c",
            "last_updated_ts": "last update of event metadata",
            "event_override_fields": "fee_type_override and fee_multiplier_override are nullable, optional and omit-empty",
            "interpretation": "A descriptor last updated by decision supports application of the dated series rate when the optional override pair is clear. This is metadata-supported inference, not a complete historical override ledger.",
        },
        series_and_pending_request_keys=refs,
        pending_count_all_series=len(pending),
        selected_market_waiver_coverage="An explicit expiry after the relevant timestamp waives the taker fee. Null provides no evidence of a historical event-level override.",
        event_history_limitation="The official endpoint returns pending changes only. Lack of a returned change cannot prove a past event had no override.",
        fee_sensitivity={
            "assumed_minimum_taker_multiplier": 0,
            "assumed_maximum_taker_multiplier": 1,
            "standard_rate": 0.07,
            "max_single_contract_fee_cents_in_this_scenario": 1.75,
            "interpretation": "Zero-versus-ordinary full-fee scenario for each leg, conditional on no multiplier above 1. This is not a cap on all possible historical event overrides.",
        },
        source_urls={
            "event_changes": "https://docs.kalshi.com/api-reference/events/get-event-fee-changes",
            "dated_fee_schedule": "https://kalshi.com/docs/kalshi-fee-schedule.pdf",
            "direct_member_rounding": "https://docs.kalshi.com/getting_started/fee_rounding",
        },
    )
    return result


def main():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("mode", choices=["capture", "replay"])
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    target = args.out
    selection = read(target / "selection.json")
    manifest = read(target / "market-manifest.json")
    if not manifest.get("finished") or manifest["selection_sha256"] != sha(
        (target / "selection.json").read_bytes()
    ):
        raise ValueError("unfinalized or changed market selection")
    api = Public(target, args.mode == "capture")
    try:
        _, cut = api.get("/historical/cutoff")
        if not cut:
            raise ValueError("missing historical cutoff")
        quotes = prepare(api, selection, cut)
        atomic(target / "quote-inputs.json.gz", quotes)
        fees = fee_evidence(api, selection)
        atomic(target / "fees.json", fees)
        from collections import Counter

        atomic(
            target / "quote-acquisition.json",
            {
                "selection_sha256": sha((target / "selection.json").read_bytes()),
                "game_count": len(selection),
                "matched": len(quotes) // 2,
                "tickers": len(quotes),
                "cutoff": cut,
                "request_keys": len(api.idx),
                "requests_by_origin": dict(
                    Counter(r["origin"] for r in api.idx.values())
                ),
                "decision_states": dict(
                    Counter(r["decision_status"] for r in quotes.values())
                ),
                "arrival_states": dict(
                    Counter(r["arrival_status"] for r in quotes.values())
                ),
                "route_counts": dict(Counter(r["route"] for r in quotes.values())),
                "verified_event_or_waiver": sum(
                    v["verified"] for v in fees["event_fee_evidence"].values()
                ),
                "event_descriptors_found": sum(
                    bool(v["receipt"]) for v in fees["event_fee_evidence"].values()
                ),
            },
        )
        print("matched games", len(quotes) // 2, "tickers", len(quotes))
    finally:
        api.close()


if __name__ == "__main__":
    main()
