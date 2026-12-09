"""Archive and replay the price-blind selection for the registered NBA duplicate totals."""

import argparse
import gzip
import json
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx

from research.next_edges.claims_markets import (
    BASE,
    DEFAULT_MAIN,
    ET,
    Public,
    atomic,
    hashbytes,
    now,
    read,
)

SERIES = ("KXNBATOTAL", "KXNBATOTALPRECISE")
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
    "notional_value_dollars",
    "notional_value",
    "rules_primary",
    "rules_secondary",
    "early_close_condition",
    "can_close_early",
    "open_time",
    "created_time",
    "close_time",
    "expected_expiration_time",
    "latest_expiration_time",
    "settlement_ts",
    "fee_waiver_expiration_time",
    "fractional_trading_enabled",
    "price_level_structure",
)
NUMBER = r"(\d+(?:\.\d+)?)"
TITLE = re.compile(
    r"Full Game:\s*Over\s+" + NUMBER + r"\s+points scored", re.IGNORECASE
)
RULE = re.compile(
    r"If over\s+"
    + NUMBER
    + r"\s+total points are scored in the .+? Pro Basketball game originally scheduled for (\w+ \d{1,2}, \d{4}), then the market resolves to Yes\.",
    re.IGNORECASE,
)


class Boards(Public):
    """Reuse the existing content-addressed, paced GET transport with an isolated cache."""

    def __init__(self, main):
        self.main = main
        self.raw = main / "data/raw/nba-total-routing/markets"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.refs = {}
        self.index = {}
        self.client = httpx.Client(base_url=BASE, timeout=60, follow_redirects=False)
        owned = main / "data/raw/research-idea-inventory-20261208"
        for p in owned.glob("*.receipt.json"):
            receipt = read(p)
            parsed = urlsplit(receipt.get("url", ""))
            path = parsed.path.removeprefix("/trade-api/v2")
            query = dict(parse_qsl(parsed.query))
            source = query.get("event_ticker", "").partition("-")[0] or query.get(
                "series_ticker"
            )
            if (
                path in ("/markets", "/historical/markets", "/events")
                and source in SERIES
            ):
                self.index[self.key(path, query)] = (
                    p.with_name(p.name.replace(".receipt.json", ".json.gz")),
                    receipt,
                )

    def get(self, route, params, *, refresh=False, owned_only=False):
        # The pagination helper advances its query in place. Freeze an independent
        # copy on each receipt so the next cursor cannot change earlier requests.
        return super().get(route, dict(params), refresh=refresh, owned_only=owned_only)


def output(main):
    return main / "research/results/nba-total-routing"


def universe(main):
    folder = output(main)
    reg = read(folder / "registration.json")
    assert hashbytes((folder / "protocol.md").read_bytes()) == reg["protocol_sha256"]
    inventory = main / reg["inventory_file"]
    assert hashbytes(inventory.read_bytes()) == reg["inventory_sha256"]
    games = reg["games"]
    assert len(games) == len(set(games)) == 170
    assert set(games) == set(read(inventory)["nba"]["paired_games"])
    return sorted(games)


def decision(gid):
    return (
        datetime.strptime(gid[:7], "%y%b%d").replace(tzinfo=ET, hour=12).astimezone(UTC)
    )


def norm(text):
    return " ".join((text or "").split())


def describe(m, event):
    if m["event_ticker"] != event or not m["ticker"].startswith(event + "-"):
        raise ValueError(f"wrong board ({event}) for {m['ticker']}")
    r = {k: m.get(k) for k in FIELDS}
    title = TITLE.fullmatch(norm(r["title"]))
    rule = RULE.fullmatch(norm(r["rules_primary"]))
    floor = r["floor_strike"]
    threshold = None
    session = None
    if title and rule and floor is not None:
        d = decision(event.partition("-")[2])
        rule_day = datetime.strptime(rule[2], "%b %d, %Y").date()
        if (
            r["strike_type"] == "greater"
            and r["cap_strike"] is None
            and Decimal(str(floor)) == Decimal(rule[1]) == Decimal(title[1])
            and rule_day == d.astimezone(ET).date()
        ):
            threshold = floor
            session = "full_game"
    r.update(strike=threshold, session=session)
    return r


def open_for_window(m, d):
    if not m["open_time"] or not m["close_time"]:
        return False
    return datetime.fromisoformat(m["open_time"]) <= d - timedelta(
        seconds=60
    ) and datetime.fromisoformat(m["close_time"]) > d + timedelta(seconds=60)


def cash(m):
    if m["notional_value_dollars"] is not None:
        return Decimal(str(m["notional_value_dollars"]))
    if m["notional_value"] is not None:
        return Decimal(str(m["notional_value"])) / 100
    return None


def same_terms(a, b):
    return (
        a["event_ticker"].partition("-")[2] == b["event_ticker"].partition("-")[2]
        and a["session"] == b["session"] == "full_game"
        and a["strike"] == b["strike"]
        and a["market_type"] == b["market_type"]
        and bool(a["market_type"])
        and cash(a) is not None
        and cash(a) > 0
        and cash(a) == cash(b)
        and all(
            norm(a[k]) and norm(a[k]) == norm(b[k])
            for k in ("rules_primary", "rules_secondary")
        )
    )


def choose(gid, boards):
    d = decision(gid)
    row = {
        "decision_ts": int(d.timestamp()),
        "arrival_ts": int(d.timestamp()) + 60,
        "decision_utc": d.isoformat(),
        "standard": None,
        "precise": None,
    }
    std = boards.get(f"{SERIES[0]}-{gid}")
    pre = boards.get(f"{SERIES[1]}-{gid}")
    eligible = sorted(
        (m for m in (std or []) if m["strike"] is not None and open_for_window(m, d)),
        key=lambda r: r["ticker"],
    )
    strikes = sorted({m["strike"] for m in eligible})
    row["distinct_standard_strikes_open"] = len(strikes)
    if not std:
        row["status"] = "missing_standard_board"
    elif not strikes:
        row["status"] = "no_open_standard_strike"
    else:
        mid = strikes[(len(strikes) - 1) // 2]
        a = next(m for m in eligible if m["strike"] == mid)
        row["standard"] = a
        aligned = [
            m for m in (pre or []) if m["strike"] == mid and open_for_window(m, d)
        ]
        matches = sorted(
            (m for m in aligned if same_terms(a, m)), key=lambda r: r["ticker"]
        )
        if matches:
            row.update(precise=matches[0], status="matched")
        else:
            row["status"] = (
                "missing_precise_board"
                if not pre
                else "precise_terms_differ"
                if aligned
                else "no_identical_open_precise_strike"
            )
    return row


def descriptor_board(rows, event):
    markets = {}
    for m in rows:
        desc = describe(m, event)
        if desc["ticker"] in markets and markets[desc["ticker"]] != desc:
            raise ValueError(f"conflicting listing {desc['ticker']}")
        markets[desc["ticker"]] = desc
    return [markets[t] for t in sorted(markets)]


def save(main, games, boards):
    folder = output(main)
    atomic(folder / "markets.json.gz", boards)
    atomic(folder / "selection.json", {gid: choose(gid, boards) for gid in games})


def collect(main):
    if (output(main) / "market-manifest.json").is_file():
        return
    games = universe(main)
    events = {f"{ser}-{gid}" for ser in SERIES for gid in games}
    api = Boards(main)
    folder = output(main)
    initial_path = folder / "market-inventory.json"
    initial = {}
    boards = {}
    for event in sorted(events):
        key, page = api.get(
            "/markets", {"event_ticker": event, "limit": 1000}, owned_only=True
        )
        if page is not None and not page.get("cursor") and page["markets"]:
            initial[event] = key
            boards[event] = descriptor_board(page["markets"], event)
    if not initial_path.exists():
        atomic(
            initial_path,
            {
                "utc": now(),
                "registered_games": len(games),
                "owned_before_collection": initial,
            },
        )
    save(main, games, boards)
    cutkey, cutoff = api.get("/historical/cutoff", {}, refresh=True)
    min_clock = int((min(decision(g) for g in games) - timedelta(days=5)).timestamp())
    cutoff_ts = datetime.fromisoformat(cutoff["market_settled_ts"]).timestamp()
    routes = (
        ["/markets"] if min_clock > cutoff_ts else ["/markets", "/historical/markets"]
    )
    series_refs = {}
    direct_refs = {}
    for ser in SERIES:
        by_event = {}
        for route in routes:
            keys, rows = api.pages(
                route, "markets", series_ticker=ser, min_close_ts=min_clock, limit=1000
            )
            series_refs[f"{ser} {route}"] = keys
            for m in rows:
                ev = m["event_ticker"]
                if ev in events:
                    if ev.partition("-")[0] != ser:
                        raise ValueError("foreign event in series")
                    by_event.setdefault(ev, []).append(m)
        for gid in games:
            event = f"{ser}-{gid}"
            board = descriptor_board(by_event.get(event, []), event)
            if (
                board
                and event in boards
                and {m["ticker"] for m in boards[event]} != {m["ticker"] for m in board}
            ):
                raise ValueError(f"owned and series disagree for {event}")
            if not board:
                for route in ("/markets", "/historical/markets"):
                    keys, rows = api.pages(
                        route, "markets", event_ticker=event, limit=1000
                    )
                    direct_refs[f"{event} {route}"] = keys
                    if rows:
                        board = descriptor_board(rows, event)
                        break
            boards[event] = board
        save(main, games, boards)
    selection = read(folder / "selection.json")
    manifest = {
        "finished": now(),
        "cutoff": cutoff,
        "cutoff_key": cutkey,
        "series_refs": series_refs,
        "direct_refs": direct_refs,
        "request_receipts": api.refs,
        "board_counts": {
            s: sum(len(boards.get(f"{s}-{g}", [])) for g in games) for s in SERIES
        },
        "selection_status": dict(Counter(r["status"] for r in selection.values())),
        "markets_sha256": hashbytes((folder / "markets.json.gz").read_bytes()),
        "selection_sha256": hashbytes((folder / "selection.json").read_bytes()),
    }
    atomic(folder / "market-manifest.json", manifest)
    api.client.close()


def verify_receipts(main, manifest, boards):
    """Rebuild board membership from byte-verified final, paginated listing responses."""
    raw = main / "data/raw/nba-total-routing/markets"
    refs = manifest["request_receipts"]
    cutoff = datetime.fromisoformat(manifest["cutoff"]["market_settled_ts"])
    recovered = {event: {} for event in boards}
    for group, chain in (manifest["series_refs"] | manifest["direct_refs"]).items():
        scope, route = group.split()
        cursor = None
        for key in chain:
            ref = refs[key]
            assert ref["path"] == route and ref["params"].get("cursor") == cursor
            assert (
                ref["params"].get("event_ticker") or ref["params"].get("series_ticker")
            ) == scope
            assert key == Public.key(route, ref["params"])
            raw_body = gzip.decompress((raw / ref["body_file"]).read_bytes())
            assert hashbytes(raw_body) == ref["sha256"]
            body = json.loads(raw_body)
            for row in body["markets"]:
                event = row["event_ticker"]
                if event not in boards:
                    continue
                if row.get("settlement_ts"):
                    old = datetime.fromisoformat(row["settlement_ts"]) < cutoff
                    assert old == (route == "/historical/markets")
                desc = describe(row, event)
                previous = recovered[event].setdefault(desc["ticker"], desc)
                assert previous == desc
            cursor = body.get("cursor") or None
        assert cursor is None
    assert all(
        [rows[t] for t in sorted(rows)] == boards[event]
        for event, rows in recovered.items()
    )


def verify(main):
    games = universe(main)
    folder = output(main)
    boards = read(folder / "markets.json.gz")
    selection = read(folder / "selection.json")
    manifest = read(folder / "market-manifest.json")
    assert set(boards) == {f"{ser}-{g}" for ser in SERIES for g in games}
    assert set(selection) == set(games)
    verify_receipts(main, manifest, boards)
    assert selection == {gid: choose(gid, boards) for gid in games}
    for name, path in (
        ("markets_sha256", "markets.json.gz"),
        ("selection_sha256", "selection.json"),
    ):
        assert manifest[name] == hashbytes((folder / path).read_bytes())
    print(manifest["board_counts"], manifest["selection_status"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main", type=Path, default=DEFAULT_MAIN)
    parser.add_argument(
        "action", choices=("collect", "verify"), default="verify", nargs="?"
    )
    args = parser.parse_args()
    if args.action == "collect":
        collect(args.main)
    verify(args.main)
