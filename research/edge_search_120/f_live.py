"""Bounded public observation of already-crossed individual NBA points thresholds."""

import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import httpx

from research.edge_discovery.rules import fee
from research.edge_search_120.c_public import BASE, ROOT, Public, dump, load, timestamp
from research.edge_search_120.depth_calibration import read_top
from research.edge_search_120.live_depth import pull, until

OUT = ROOT / "research/results/edge-search-120/f_live_points"
CACHE = ROOT / "data/raw/edge-search-120-f"
START = int(timestamp("2026-12-08T01:28:00Z"))
END = int(timestamp("2026-12-08T02:42:00Z"))
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
GAMES = {
    "401937103": "KXNBAPTS-26DEC07MIAIND",
    "401937104": "KXNBAPTS-26DEC07CHATOR",
    "401937105": "KXNBAPTS-26DEC07BKNCHI",
    "401937106": "KXNBAPTS-26DEC07GSWNOP",
}


def canonical(s):
    return "".join(ch for ch in unicodedata.normalize("NFKD", s.lower()) if ch.isascii() and ch.isalnum())


def scoreboard(client, game):
    start = time.time()
    r = client.get(ESPN + "/summary", params={"event": game})
    r.raise_for_status()
    received = time.time()
    j = r.json()
    pts = {}
    ids = {}
    for team in j["boxscore"]["players"]:
        for table in team["statistics"]:
            if "points" not in table.get("keys", []):
                continue
            idx = table["keys"].index("points")
            for player in table["athletes"]:
                stats = player.get("stats", [])
                p = player["athlete"]
                if len(stats) <= idx or not re.fullmatch(r"\d+", str(stats[idx])):
                    continue
                who = canonical(p["displayName"])
                id_ = p["id"]
                if who in ids and ids[who] != id_:
                    pts[who] = None
                elif who not in ids:
                    pts[who] = int(stats[idx])
                    ids[who] = id_
    latest_plays = [
        {k: play.get(k) for k in ("id", "wallclock", "clock", "period", "scoreValue", "participants")}
        for play in j.get("plays", [])[-50:]
        if play.get("scoringPlay")
    ]
    return {
        "requested": start,
        "received": received,
        "date_header": r.headers.get("date"),
        "points": pts,
        "athlete_ids": ids,
        "recent_scoring_plays": latest_plays,
        "status": j.get("header", {})
        .get("competitions", [{}])[0]
        .get("status", {})
        .get("type", {})
        .get("state"),
    }


def poll_safe(client, game):
    try:
        return scoreboard(client, game)
    except (httpx.HTTPError, KeyError, ValueError) as ex:
        return {"error": str(ex), "received": time.time()}


def initialise():
    api = Public(CACHE / "requests")
    ledger = {}
    ss = api.get("/series/KXNBAPTS")["series"]
    fees = {"KXNBAPTS": {k: ss[k] for k in ("fee_type", "fee_multiplier")}}
    fees["KXNBAPTS"]["changes"] = api.get(
        "/series/fee_changes", series_ticker="KXNBAPTS", show_historical="true"
    )["series_fee_change_arr"]
    fees["overrides"] = [
        r
        for r in api.pages("/events/fee_changes", "event_fee_changes", limit=1000)
        if r["event_ticker"] in GAMES.values()
    ]
    for game, e in GAMES.items():
        rows = []
        for m in api.pages("/markets", "markets", event_ticker=e, limit=1000):
            match = re.match(r"If (.+?) records (\d+)\+ points in ", m.get("rules_primary", ""))
            if not match or m.get("floor_strike") != int(match[2]) - 0.5 or not m.get("rules_secondary"):
                continue
            rows.append(
                {
                    "ticker": m["ticker"],
                    "name": match[1],
                    "player": canonical(match[1]),
                    "strike": int(match[2]),
                    "opened": m["open_time"],
                    "listed_status": m["status"],
                    "rule": m["rules_primary"],
                    "secondary": m["rules_secondary"],
                }
            )
        ledger[game] = rows
    dump(OUT / "board.json.gz", {"rows": ledger, "fees": fees, "asof": time.time(), "requests": api.refs})


def search():
    OUT.mkdir(parents=True, exist_ok=True)
    if not (OUT / "board.json.gz").exists():
        initialise()
    board = load(OUT / "board.json.gz")
    raw = board["rows"]
    assert board["asof"] < START
    readings = {}
    opportunities = []
    accepted = {}
    prev = {}
    with httpx.Client(timeout=8) as esp, httpx.Client(base_url=BASE, timeout=6) as ex:
        for tick in range(START, END + 1, 120):
            if time.time() > tick + 15:
                continue
            until(tick)
            with ThreadPoolExecutor(4) as pool:
                scores = dict(zip(GAMES, pool.map(lambda g: poll_safe(esp, g), GAMES), strict=True))
            readings[str(tick)] = scores
            newly = []
            for game, now in scores.items():
                before = prev.get(game, {})
                if (
                    game in accepted
                    or "points" not in now
                    or "points" not in before
                    or now["status"] != "in"
                ):
                    continue
                if now["received"] - before["received"] > 150:
                    continue
                candidates = []
                for m in raw[game]:
                    p = m["player"]
                    threshold = m["strike"] + 3
                    v = before["points"].get(p)
                    w = now["points"].get(p)
                    if v is None or w is None or not v < threshold <= w:
                        continue
                    r = {
                        "game": game,
                        "event": GAMES[game],
                        "ticker": m["ticker"],
                        "strike": m["strike"],
                        "before": v,
                        "now": w,
                        "player": p,
                        "score_receipt": now["received"],
                        "prior_score_receipt": before["received"],
                        "at": tick,
                    }
                    opportunities.append(r)
                    try:
                        book = pull(ex, "/markets/" + m["ticker"] + "/orderbook", depth=5)
                    except (httpx.HTTPError, KeyError, ValueError) as err:
                        r["status"] = "book unavailable"
                        r["error"] = str(err)
                        continue
                    r["book"] = book
                    q = read_top(book)
                    bid = q["yes_bid"]
                    ask = q["yes_ask"]
                    size = q["yes_ask_size"]
                    if book["received"] - now["received"] > 10:
                        r["status"] = "late decision quote"
                        continue
                    if bid is None or ask is None:
                        r["status"] = "one-sided or empty book"
                        continue
                    if not 0 < bid < ask < 100:
                        r["status"] = "crossed or boundary book"
                        continue
                    f = fee(board["fees"], GAMES[game], book["received"], ask, False)
                    r.update(bid=bid, ask=ask, size=size, fee=f)
                    if f is None:
                        r["status"] = "unknown fee"
                        continue
                    if size < 1 or ask + f > 97:
                        r["status"] = "insufficient size or discount"
                        continue
                    r["status"] = "qualifying offer"
                    candidates.append(r)
                if candidates:
                    selected = min(candidates, key=lambda r: (r["ask"] + r["fee"], r["ticker"]))
                    accepted[game] = selected
                    newly.append(selected)
            prev = scores
            for r in sorted(newly, key=lambda x: x["book"]["received"]):
                at = r["book"]["received"] + 60
                until(at)
                score = poll_safe(esp, r["game"])
                r["arrival_score"] = score
                try:
                    b = pull(ex, "/markets/" + r["ticker"] + "/orderbook", depth=5)
                except (httpx.HTTPError, KeyError, ValueError) as err:
                    r["status"] = "arrival book unavailable"
                    r["error"] = str(err)
                    continue
                q = read_top(b)
                r["arrival_book"] = b
                r["arrival"] = at
                points = score.get("points", {}).get(r["player"])
                ask = q["yes_ask"]
                sz = q["yes_ask_size"]
                valid = points is not None and points >= r["strike"] + 3 and b["received"] <= at + 10
                r["arrival_displayed"] = bool(
                    valid and ask is not None and ask <= r["ask"] and sz is not None and sz >= 1
                )
                r["status"] = (
                    "one contract displayed" if r["arrival_displayed"] else "arrival miss or revision"
                )
            dump(
                OUT / "observations.json.gz",
                {
                    "source": ESPN,
                    "readings": readings,
                    "opportunities": opportunities,
                    "selected": accepted,
                },
            )


if __name__ == "__main__":
    search()
