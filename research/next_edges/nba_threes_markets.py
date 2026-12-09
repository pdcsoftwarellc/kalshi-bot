"""Inventory and pin the Kalshi NBA points and threes boards. No quote scoring."""

import argparse
import gzip
import hashlib
import json
import base64
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/nba-threes-history/markets"
RAW = ROOT / "data/raw/nba-threes-history/markets"
OWNED = ROOT / "data/raw/edge-169e1c8d/data/raw/cost-research-v1"
OLD = ROOT / "research/results/edge-discovery-2026-12-07"
PREVIOUS = ROOT / "data/raw/edge-public-2026-12-07"
GAMES = ROOT / "research/results/edge-search-120/f_history/listings.json.gz"
START = date(2026, 11, 21)
END = date(2026, 12, 6)
SERIES = ("KXNBAPTS", "KXNBA3PT")
UTC = timezone.utc
FIELDS = (
    "ticker",
    "event_ticker",
    "title",
    "yes_sub_title",
    "market_type",
    "custom_strike",
    "floor_strike",
    "cap_strike",
    "strike_type",
    "open_time",
    "created_time",
    "close_time",
    "expected_expiration_time",
    "latest_expiration_time",
    "settlement_ts",
    "settlement_value_dollars",
    "expiration_value",
    "result",
    "status",
    "rules_primary",
    "rules_secondary",
    "early_close_condition",
    "price_level_structure",
    "fractional_trading_enabled",
    "fee_waiver_expiration_time",
)


def load(p):
    raw = p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix == ".gz" else raw)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    b = (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(gzip.compress(b, mtime=0) if path.suffix == ".gz" else b)
    tmp.replace(path)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def key(path, params):
    return hashlib.sha256(
        json.dumps([path, params], sort_keys=True).encode()
    ).hexdigest()


def game_date(suffix):
    try:
        return datetime.strptime(suffix[:7], "%y%b%d").date()
    except ValueError:
        return None


def calendar():
    return {
        e.partition("-")[2]: {
            "fixture_date": g["fixture_date"],
            "teams": g["espn"]["teams"],
            "espn_id": g["espn"]["id"],
        }
        for e, g in load(GAMES).items()
    }


def source_for(k):
    for dr, suffix in ((PREVIOUS, ".json"), (OWNED, ".json"), (RAW, ".json.gz")):
        p = dr / (k + suffix)
        if p.exists():
            return p
    return None


def initial_inventory():
    fixtures = calendar()
    counts = Counter()
    for suffix in fixtures:
        for ser in SERIES:
            event = ser + "-" + suffix
            k = key("/markets", dict(event_ticker=event, limit=1000))
            p = source_for(k)
            if p:
                counts[(ser, p.parent.name)] += 1
    data = dict(
        checked_utc=datetime.now(UTC).isoformat(),
        owned_cache_files=sum(1 for _ in OWNED.glob("*.json")),
        schedule_sha256=sha(GAMES),
        owned_games=len(fixtures),
        cached_exact_first_pages=[
            dict(series=s, source=d, events=n) for (s, d), n in sorted(counts.items())
        ],
        by_date=dict(Counter(f["fixture_date"] for f in fixtures.values())),
        calendar_source=str(GAMES.relative_to(ROOT)),
        note="An individual owned market or incomplete series page cannot establish an exhaustive event strike list. Full event listing pages required.",
    )
    write(OUT / "initial-inventory.json", data)


def acquire():
    from research.edge_search_120.a_catalog import Reader

    if (OUT / "manifest.json").exists():
        raise ValueError("Published market bundle is immutable. Use --verify.")
    if not (OUT / "initial-inventory.json").exists():
        initial_inventory()
    api = Reader(RAW)
    refs = {}
    oldrefs = load(OLD / "requests.json")

    def get(path, *, fresh=False, **params):
        k = key(path, params)
        p = source_for(k) if not fresh else None
        if p and p.parent != RAW:
            body = load(p)
            if k in oldrefs and p.parent == PREVIOUS:
                assert sha(p) == oldrefs[k]["sha256"]
            if path in ("/markets", "/historical/markets") and any(
                not m.get("settlement_ts") or m.get("settlement_value_dollars") is None
                for m in body.get("markets", [])
            ):
                p = None
        if p is None or p.parent == RAW:
            body = api.get(path, refresh=fresh, **params)
            p = RAW / (k + ".json.gz")
        refs[k] = dict(
            path=path,
            params=params,
            source=str(p.relative_to(ROOT)),
            file_sha256=sha(p),
            file_time_utc=datetime.fromtimestamp(p.stat().st_mtime, UTC).isoformat(),
        )
        return k, body

    def pages(path, field, **params):
        keys = []
        rows = []
        seen = set()
        while True:
            k, page = get(path, **params)
            keys.append(k)
            rows.extend(page[field])
            cur = page.get("cursor")
            if not cur:
                return keys, rows
            if cur in seen:
                raise ValueError("repeated cursor")
            seen.add(cur)
            params["cursor"] = cur

    cutkey, cut = get("/historical/cutoff", fresh=True)
    mc = datetime.fromisoformat(cut["market_settled_ts"]).timestamp()
    fixtures = calendar()
    discovery = {}
    all_suffixes = set(fixtures)
    for ser in SERIES:
        lower = int(datetime(2026, 11, 19, tzinfo=UTC).timestamp())
        keys, events = pages(
            "/events", "events", series_ticker=ser, limit=200, min_close_ts=lower
        )
        relevant = {
            e["event_ticker"].partition("-")[2]
            for e in events
            if e["series_ticker"] == ser
            and game_date(e["event_ticker"].partition("-")[2])
            and START <= game_date(e["event_ticker"].partition("-")[2]) <= END
        }
        discovery[ser] = dict(
            keys=keys, total_returned=len(events), window_suffixes=sorted(relevant)
        )
        all_suffixes.update(relevant)
    write(
        OUT / "discovery.json",
        dict(
            cutoff=cut,
            by_series=discovery,
            scheduled=sorted(fixtures),
            union=sorted(all_suffixes),
        ),
    )
    boards = {}
    coverage = []
    missing = []
    for i, suffix in enumerate(sorted(all_suffixes, key=lambda s: (game_date(s), s))):
        day = game_date(suffix)
        assert day and START <= day <= END
        expected_teams = [suffix[7:10], suffix[10:13]]
        assert len(suffix) == 13
        for ser in SERIES:
            event = f"{ser}-{suffix}"
            query = []
            allrows = {}
            # Any market on a fixture can settle early. For older fixture dates inspect both partitions.
            recent = (
                datetime.combine(
                    day - timedelta(days=2), datetime.min.time(), tzinfo=UTC
                ).timestamp()
                >= mc
            )
            routes = ["/markets"] if recent else ["/historical/markets", "/markets"]
            for path in routes:
                ks, rs = pages(path, "markets", event_ticker=event, limit=1000)
                query += ks
                for m in rs:
                    assert m["event_ticker"] == event
                    old = bool(
                        m.get("settlement_ts")
                        and datetime.fromisoformat(m["settlement_ts"]).timestamp() < mc
                    )
                    if old != (path == "/historical/markets"):
                        continue
                    t = m["ticker"]
                    row = {f: m.get(f) for f in FIELDS}
                    prefix, player, number = t.rsplit("-", 2)
                    assert prefix == event
                    strike = (
                        Decimal(str(m["floor_strike"])) + Decimal(".5")
                        if m.get("floor_strike") is not None
                        else None
                    )
                    parsed = int(number) if number.isdigit() else None
                    c = m.get("custom_strike") or {}
                    pu, tu = c.get("basketball_player"), c.get("basketball_team")
                    if pu:
                        uuid.UUID(pu)
                    if tu:
                        uuid.UUID(tu)
                    team_matches = [z for z in expected_teams if player.startswith(z)]
                    name = (m.get("yes_sub_title") or m.get("title") or "").partition(
                        ":"
                    )[0].strip() or None
                    row.update(
                        player_uuid=pu,
                        team_uuid=tu,
                        player_name=name,
                        team=team_matches[0] if len(team_matches) == 1 else None,
                        strike=parsed
                        if parsed is not None
                        and strike == parsed
                        and m.get("strike_type") == "greater"
                        else None,
                    )
                    if t in allrows and allrows[t] != row:
                        raise ValueError("conflicting duplicate market " + t)
                    allrows[t] = row
            boards[event] = dict(
                series=ser,
                game_suffix=suffix,
                fixture_date=day.isoformat(),
                espn_id=fixtures.get(suffix, {}).get("espn_id"),
                listed_in_event_catalog=suffix in discovery[ser]["window_suffixes"],
                markets=[allrows[t] for t in sorted(allrows)],
            )
            if not allrows:
                missing.append(event)
            coverage.append(
                dict(
                    event=event,
                    series=ser,
                    fixture_date=day.isoformat(),
                    game_suffix=suffix,
                    query_keys=query,
                    markets=len(allrows),
                    with_player_uuid=sum(
                        bool(r["player_uuid"]) for r in allrows.values()
                    ),
                    with_team_uuid=sum(bool(r["team_uuid"]) for r in allrows.values()),
                    settled=sum(
                        r["settlement_value_dollars"] is not None
                        for r in allrows.values()
                    ),
                    fractional=sum(
                        r["settlement_value_dollars"] is not None
                        and Decimal(r["settlement_value_dollars"]) not in (0, 1)
                        for r in allrows.values()
                    ),
                )
            )
        if (i + 1) % 20 == 0:
            print("covered games", i + 1, flush=True)
    write(OUT / "boards.json.gz", boards)
    write(OUT / "events.json", coverage)
    write(OUT / "requests.json.gz", refs)
    api.close()
    overlaps = identity_pairs(boards)
    write(OUT / "identity-pairs.json.gz", overlaps)
    total = {
        s: dict(
            events=sum(r["markets"] > 0 for r in coverage if r["series"] == s),
            markets=sum(r["markets"] for r in coverage if r["series"] == s),
            fractional=sum(r["fractional"] for r in coverage if r["series"] == s),
        )
        for s in SERIES
    }
    write(
        OUT / "manifest.json",
        dict(
            start=START.isoformat(),
            end=END.isoformat(),
            runtime_cutoff=cut,
            cutoff_key=cutkey,
            observed_utc=datetime.now(UTC).isoformat(),
            known_games=len(fixtures),
            calendar_dates=(END - START).days + 1,
            queried_game_union=len(all_suffixes),
            missing_boards=missing,
            by_series=total,
            calendar_sha256=sha(GAMES),
            source_counts=dict(
                Counter(Path(r["source"]).parent.name for r in refs.values())
            ),
            stored_sha256={
                p.name: sha(p)
                for p in OUT.iterdir()
                if p.name
                in {
                    "boards.json.gz",
                    "events.json",
                    "requests.json.gz",
                    "identity-pairs.json.gz",
                    "discovery.json",
                    "initial-inventory.json",
                }
            },
        ),
    )
    bundle_public_pages()
    verify_raw()


def identity_pairs(boards):
    by_game = defaultdict(dict)
    for board in boards.values():
        by_id = defaultdict(list)
        for r in board["markets"]:
            if r["player_uuid"] and r["team_uuid"]:
                by_id[(r["team_uuid"], r["player_uuid"])].append(r)
        by_game[board["game_suffix"]][board["series"]] = by_id
    pairs = {}
    for suffix, sets in by_game.items():
        result = []
        pts, trey = sets["KXNBAPTS"], sets["KXNBA3PT"]
        for ident in sorted(pts.keys() | trey.keys()):
            left, right = pts.get(ident, []), trey.get(ident, [])
            rows = left + right
            result.append(
                dict(
                    team_uuid=ident[0],
                    player_uuid=ident[1],
                    names=sorted({r["player_name"] for r in rows if r["player_name"]}),
                    teams=sorted({r["team"] for r in rows if r["team"]}),
                    points=[r["ticker"] for r in left],
                    threes=[r["ticker"] for r in right],
                )
            )
        pairs[suffix] = result
    return pairs


def verify():
    manifest = load(OUT / "manifest.json")
    for name, h in manifest["stored_sha256"].items():
        assert sha(OUT / name) == h
    boards = load(OUT / "boards.json.gz")
    assert identity_pairs(boards) == load(OUT / "identity-pairs.json.gz")
    for e, b in boards.items():
        assert e == b["series"] + "-" + b["game_suffix"]
        for m in b["markets"]:
            assert m["event_ticker"] == e and m["ticker"].startswith(e + "-")
            if m["open_time"] and m["close_time"]:
                assert datetime.fromisoformat(m["open_time"]) <= datetime.fromisoformat(
                    m["close_time"]
                )
            if m["settlement_value_dollars"] is not None:
                assert 0 <= Decimal(m["settlement_value_dollars"]) <= 1
    print(json.dumps(manifest["by_series"], sort_keys=True))


def bundle_public_pages():
    refs = load(OUT / "requests.json.gz")
    pages = {}
    for k, ref in refs.items():
        native = (ROOT / ref["source"]).read_bytes()
        assert hashlib.sha256(native).hexdigest() == ref["file_sha256"]
        pages[k] = base64.b64encode(native).decode("ascii")
    write(OUT / "public-pages.json.gz", pages)


def verify_raw():
    verify()
    manifest = load(OUT / "manifest.json")
    refs = load(OUT / "requests.json.gz")
    boards = load(OUT / "boards.json.gz")
    events = load(OUT / "events.json")
    identity = load(OUT / "identity-pairs.json.gz")
    packed = load(OUT / "public-pages.json.gz")
    assert set(packed) == set(refs)
    raw_pages = {}
    for k, ref in refs.items():
        native = base64.b64decode(packed[k], validate=True)
        assert hashlib.sha256(native).hexdigest() == ref["file_sha256"]
        raw_pages[k] = json.loads(
            gzip.decompress(native) if ref["source"].endswith(".gz") else native
        )
    waiver = Counter()
    primary_ok = 0
    key_counts = Counter()
    rules_by_fixture = {}
    for e in events:
        event = e["event"]
        found = {}
        prev = ""
        for k in e["query_keys"]:
            ref = refs[k]
            page = raw_pages[k]
            assert (
                ref["params"]["event_ticker"] == event
                and ref["params"].get("cursor", "") == prev
            )
            prev = page.get("cursor") or ""
            for m in page["markets"]:
                t = m["ticker"]
                assert t not in found
                found[t] = m
        assert not prev and sorted(found) == [
            r["ticker"] for r in boards[event]["markets"]
        ]
        for r in boards[event]["markets"]:
            src = found[r["ticker"]]
            assert all(r[k] == src.get(k) for k in FIELDS)
            key_counts["non_null_waivers"] += bool(
                src.get("fee_waiver_expiration_time")
            )
            waiver[
                (
                    e["series"],
                    "present" if "fee_waiver_expiration_time" in src else "absent",
                )
            ] += 1
            for col in (
                "strike",
                "team",
                "player_uuid",
                "team_uuid",
                "player_name",
                "open_time",
                "close_time",
                "settlement_ts",
                "rules_primary",
                "rules_secondary",
                "settlement_value_dollars",
            ):
                key_counts["missing_" + col] += r.get(col) is None
            sname = "points" if e["series"] == "KXNBAPTS" else "made three-pointers"
            expected = (
                "If "
                + r["player_name"]
                + " records "
                + str(r["strike"])
                + "+ "
                + sname
                + " in the "
            )
            assert r["rules_primary"].startswith(expected), r["ticker"]
            assert (
                r["yes_sub_title"] == r["player_name"] + ": " + str(r["strike"]) + "+"
            )
            primary_ok += 1
    counts = Counter()
    for suffix, players in identity.items():
        left = boards["KXNBAPTS-" + suffix]
        right = boards["KXNBA3PT-" + suffix]
        L = {
            m["rules_secondary"].replace(
                "player's points recorded", "player's [STAT] recorded"
            )
            for m in left["markets"]
        }
        R = {
            m["rules_secondary"].replace(
                "player's made three-pointers recorded", "player's [STAT] recorded"
            )
            for m in right["markets"]
        }
        assert L == R and len(L) == 1
        rules_by_fixture[suffix] = (
            "corrections_at_expiration"
            if "corrected" in next(iter(L)).lower()
            else "earlier_wording"
        )
        for q in players:
            counts[
                "both"
                if q["points"] and q["threes"]
                else "points_only"
                if q["points"]
                else "threes_only"
            ] += 1
            assert len(q["names"]) == len(q["teams"]) == 1
    diagnostic = dict(
        board_sha256=manifest["stored_sha256"]["boards.json.gz"],
        exact_rule_titles_verified=primary_ok,
        identity_groups=dict(counts),
        waiver_field=[
            dict(series=s, field=v, markets=n) for (s, v), n in sorted(waiver.items())
        ],
        field_counts=dict(key_counts),
        unmatched_normalized_secondary_rules=0,
        rule_versions=dict(Counter(rules_by_fixture.values())),
        rules_by_fixture=rules_by_fixture,
    )
    write(OUT / "field-audit.json", diagnostic)
    print(
        json.dumps(
            {k: v for k, v in diagnostic.items() if k != "rules_by_fixture"},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--verify-raw", action="store_true")
    args = parser.parse_args()
    verify_raw() if args.verify_raw else verify() if args.verify else acquire()
