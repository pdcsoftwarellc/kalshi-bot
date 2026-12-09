"""Public, outcomes-blind ESPN game clock and roster data for the historical feasibility check."""

from __future__ import annotations

import gzip
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx

from research.edge_search_120.a_catalog import ROOT
from research.edge_search_120.a_source import RESULT, fixture_date, load, save, stamp

OUT = RESULT / "f_history"
ORIGINAL = RESULT.parent / "edge-discovery-2026-12-07"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
CACHE = ROOT / "data/raw/edge-search-120-f-history"
EAST = ZoneInfo("America/New_York")
ALIAS = {
    "GS": "GSW",
    "NY": "NYK",
    "NO": "NOP",
    "SA": "SAS",
    "UTAH": "UTA",
    "WSH": "WAS",
    "PHO": "PHX",
    "BKN": "BKN",
    "BRK": "BKN",
}
START = date(2026, 11, 21)
END = date(2026, 12, 6)


def sha(b):
    return hashlib.sha256(b).hexdigest()


class ESPNRead:
    def __init__(self):
        CACHE.mkdir(parents=True, exist_ok=True)
        self.client = httpx.Client(base_url=ESPN, timeout=24)
        self.lock = threading.Lock()
        self.next = 0.0
        self.requests = {}

    def get(self, path, **params):
        key = sha(json.dumps([path, params], sort_keys=True).encode())
        f = CACHE / (key + ".json.gz")
        if not f.exists():
            for i in range(5):
                with self.lock:
                    time.sleep(max(0.0, self.next - time.monotonic()))
                    self.next = time.monotonic() + 0.35
                try:
                    r = self.client.get(path, params=params)
                    if r.status_code in (429, 500, 502, 503, 504):
                        time.sleep(2**i)
                        continue
                    r.raise_for_status()
                    body = r.content
                    json.loads(body)
                    f.write_bytes(gzip.compress(body, mtime=0))
                    break
                except httpx.TransportError:
                    if i == 4:
                        raise
            else:
                raise RuntimeError("unavailable ESPN GET")
        body = gzip.decompress(f.read_bytes())
        self.requests[key] = {
            "url": str(self.client.base_url).rstrip("/") + path,
            "params": params,
            "sha256": sha(body),
        }
        return json.loads(body)


def universe():
    inventory = load(ORIGINAL / "inventory.json")["nba"]
    original = load(ORIGINAL / "public-inputs.json.gz")["nba"]
    markets = {}
    fields = (
        "ticker",
        "event_ticker",
        "open_time",
        "close_time",
        "custom_strike",
        "floor_strike",
        "strike_type",
        "market_type",
        "rules_primary",
        "rules_secondary",
    )
    for game, meta in inventory.items():
        if not START <= fixture_date(game.partition("-")[2]) <= END:
            continue
        markets[game] = {
            "fixture_date": fixture_date(game.partition("-")[2]).isoformat(),
            "pregame_lookup": meta["reason"],
            "recorded_tip": meta.get("tip"),
            "recorded_schedule_seen": meta.get("schedule_seen"),
            "pregame_list_ts": meta.get("decision"),
            "listings": [
                {k: m.get(k) for k in fields} for m in original[game].get("markets", [])
            ],
        }
    return markets


def compact_summary(data):
    game = data["header"]["competitions"][0]
    teams = {c["homeAway"]: str(c["team"]["id"]) for c in game["competitors"]}
    box = {}
    for team in data.get("boxscore", {}).get("players", []):
        for z in team.get("statistics", []):
            labels = z.get("labels", [])
            point_ix = labels.index("PTS") if "PTS" in labels else None
            for entry in z.get("athletes", []):
                athlete = entry["athlete"]
                stats = entry.get("stats", [])
                final = (
                    stats[point_ix]
                    if point_ix is not None and len(stats) > point_ix
                    else None
                )
                box[str(athlete["id"])] = {
                    "name": athlete["displayName"],
                    "team": str(team["team"]["id"]),
                    "did_not_play": entry.get("didNotPlay"),
                    "box_pts": final,
                }
    plays = []
    for p in data.get("plays", []):
        plays.append(
            {
                "id": p.get("id"),
                "sequence": p.get("sequenceNumber"),
                "period": p.get("period", {}).get("number"),
                "game_clock": p.get("clock", {}).get("displayValue"),
                "wall": p.get("wallclock"),
                "scoring": p.get("scoringPlay", False),
                "score": p.get("scoreValue"),
                "text": p.get("text"),
                "participants": [
                    str(a.get("athlete", {}).get("id") or "")
                    for a in p.get("participants", [])
                ],
                "team": str((p.get("team") or {}).get("id") or ""),
                "home": p.get("homeScore"),
                "away": p.get("awayScore"),
            }
        )
    return {
        "game_id": str(game["id"]),
        "event_scheduled": game["date"],
        "teams": teams,
        "box": box,
        "plays": plays,
        "espn_status": game["status"]["type"]["name"],
    }


def acquire():
    api = ESPNRead()
    fixed = universe()
    days = sorted({g["fixture_date"] for g in fixed.values()})

    def scoreboard(day):
        data = api.get("/scoreboard", dates=day.replace("-", ""), limit=100)
        rows = []
        for ev in data["events"]:
            comp = ev["competitions"][0]
            teams = {
                c["homeAway"]: c["team"]["abbreviation"] for c in comp["competitors"]
            }
            code = lambda v: ALIAS.get(v, v)
            rows.append(
                {
                    "id": str(ev["id"]),
                    "scheduled": ev["date"],
                    "slug": code(teams["away"]) + code(teams["home"]),
                    "teams": teams,
                }
            )
        return day, rows

    with ThreadPoolExecutor(3) as pool:
        boards = dict(pool.map(scoreboard, days))
    matches = {}
    for event, g in fixed.items():
        day = g["fixture_date"]
        suffix = event.split("-", 1)[1][7:]
        hits = [
            r
            for r in boards[day]
            if r["slug"] == suffix
            and datetime.fromtimestamp(stamp(r["scheduled"]), EAST).date().isoformat()
            == day
        ]
        g["match_count"] = len(hits)
        if len(hits) == 1:
            g["espn"] = hits[0]
            matches[hits[0]["id"]] = event
    # Keep the roster and chronology in a compact body. Market quotes/payouts are never read by this phase.
    save(OUT / "listings.json.gz", fixed)
    print(
        "registered",
        len(fixed),
        "matched",
        len(matches),
        "markets",
        sum(len(v["listings"]) for v in fixed.values()),
        flush=True,
    )

    def one(espn_id):
        return matches[espn_id], compact_summary(api.get("/summary", event=espn_id))

    summaries = {}
    with ThreadPoolExecutor(4) as pool:
        for i, (event, summary) in enumerate(pool.map(one, sorted(matches))):
            summaries[event] = summary
            if i % 25 == 0:
                print("ESPN games", i + 1, flush=True)
    save(OUT / "espn.json.gz", summaries)
    save(OUT / "espn_requests.json.gz", api.requests)
    save(
        OUT / "inventory.json",
        {
            "source_snapshot": "169e1c8d",
            "original_inventory_sha256": sha(
                (ORIGINAL / "inventory.json").read_bytes()
            ),
            "original_public_inputs_sha256": sha(
                (ORIGINAL / "public-inputs.json.gz").read_bytes()
            ),
            "frozen_games": len(fixed),
            "games_matched": len(matches),
            "calendar_dates": len(days),
            "espn_requests": len(api.requests),
            "dates": {
                d: sum(g["fixture_date"] == d for g in fixed.values()) for d in days
            },
        },
    )
    api.client.close()


if __name__ == "__main__":
    acquire()
