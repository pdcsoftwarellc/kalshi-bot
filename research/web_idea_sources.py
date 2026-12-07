"""Public data and one-case liquidity audit for the December 2 idea search."""

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.api_cost import pages, save, timestamp
from research.daily_fuel_tsa import window_trades
from research.game_edges import execution
from research.nba_thresholds import paced_client
from research.public_signal_replay import cents, market_candles

RAW = ROOT / "data/raw/web-ideas-2026-12-02"
OUT = ROOT / "research/results/2026-12-02-web-sources.json"
BASE = "https://external-api.kalshi.com/trade-api/v2"
NBA = "https://ak-static.cms.nba.com/referee/injury/"
NY = ZoneInfo("America/New_York")
NICKNAMES = [
    "Hawks",
    "Celtics",
    "Nets",
    "Hornets",
    "Bulls",
    "Cavaliers",
    "Mavericks",
    "Nuggets",
    "Pistons",
    "Warriors",
    "Rockets",
    "Pacers",
    "Clippers",
    "Lakers",
    "Grizzlies",
    "Heat",
    "Bucks",
    "Timberwolves",
    "Pelicans",
    "Knicks",
    "Thunder",
    "Magic",
    "76ers",
    "Suns",
    "Blazers",
    "Kings",
    "Spurs",
    "Raptors",
    "Jazz",
    "Wizards",
]


def get(client, url, **params):
    for n in range(5):
        res = client.get(url, params=params, follow_redirects=True)
        if res.status_code != 429 and res.status_code < 500:
            res.raise_for_status()
            return res
        time.sleep(2**n)
    res.raise_for_status()


def listings(client, series):
    recent, november = None, set()
    cursor = None
    while True:
        page = get(
            client,
            BASE + "/events",
            series_ticker=series,
            status="settled",
            limit=200,
            **({"cursor": cursor} if cursor else {}),
        ).json()
        events = [e["event_ticker"] for e in page["events"]]
        if recent is None and events:
            recent = events[0]
        november.update(e for e in events if re.match(r"^[^-]+-26NOV\d\d", e))
        cursor = page.get("cursor")
        if not cursor or any(re.match(r"^[^-]+-26(?:OCT|SEP|AUG|JUL)\d\d", e) for e in events):
            break
    page = get(client, BASE + "/events", series_ticker=series, status="open", limit=200).json()
    assert not page.get("cursor")
    return {
        "november": sorted(november),
        "open": [e["event_ticker"] for e in page["events"]],
        "latest_settled": recent,
    }


def pdf_text(path):
    if shutil.which("swift") and sys.platform == "darwin":
        swift = (
            "import Foundation; import PDFKit; "
            "let d=PDFDocument(url: URL(fileURLWithPath:CommandLine.arguments[1]))!; print(d.string!)"
        )
        cmd = ["swift", "-e", swift, str(path)]
    else:
        cmd = ["pdftotext", "-layout", str(path), "-"]
    return subprocess.check_output(cmd, text=True)


def report_statuses(client, day, hour, minute=0):
    name = f"Injury-Report_{day}_{hour:02}_{minute:02}PM.pdf"
    path = RAW / name
    if not path.exists():
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(get(client, NBA + name).content)
    statuses = {}
    active, game, team = False, None, None
    teams = re.compile(r"^.*?\b(?:" + "|".join(NICKNAMES) + r")\s+")
    for line in pdf_text(path).splitlines():
        line = " ".join(line.split())
        game_date = re.match(r"^(\d\d/\d\d/\d{4})\s", line)
        if game_date:
            active = game_date[1] == day.strftime("%m/%d/%Y")
            game = None
        matchup = re.search(r"\b([A-Z]{2,3}@[A-Z]{2,3})\b", line)
        if matchup:
            game = matchup[1]
        status = re.search(r"\s(Out|Questionable|Available|Probable|Doubtful)\b", line)
        team_line = teams.match(line)
        if team_line:
            team = team_line[0].split()[-1]
        if active and game and team and status:
            name_field = teams.sub("", line[: status.start()])
            if "," in name_field:
                statuses[(game, name_field)] = (status[1], team)
    return statuses, {
        "url": NBA + name,
        "sha256": sha256(path.read_bytes()).hexdigest(),
        "parsed": len(statuses),
    }


ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"


def espn(client, path, **params):
    key = sha256(json.dumps([path, params], sort_keys=True).encode()).hexdigest()
    dest = RAW / (key + ".json")
    if not dest.exists():
        save(dest, get(client, ESPN + path, **params).json())
    return json.loads(dest.read_text())


def letters(name):
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return "".join(c.lower() for c in plain if c.isalpha())


def prior_minutes(client, day, player, team_id):
    schedule = espn(client, f"teams/{team_id}/schedule", season=2027)["events"]
    past = [
        e
        for e in schedule
        if datetime.fromisoformat(e["date"]).astimezone(NY).date() < day
        and e["seasonType"]["type"] == 2
        and e["competitions"][0]["status"]["type"]["completed"]
    ]
    current = next(
        e
        for e in schedule
        if e["competitions"][0]["date"] and datetime.fromisoformat(e["date"]).astimezone(NY).date() == day
    )
    past = sorted(past, key=lambda e: e["date"])[-10:]
    if len(past) != 10:
        raise ValueError("Ten prior games are required")
    last, first = player.split(", ")
    normalized = letters(first + last)
    history = {}
    matched = 0
    for event in past:
        box = espn(client, "summary", event=event["id"])["boxscore"]["players"]
        group = next(t for t in box if t["team"]["id"] == team_id)["statistics"][0]
        match = [a for a in group["athletes"] if letters(a["athlete"]["displayName"]) == normalized]
        assert len(match) <= 1
        matched += len(match)
        played = match and not match[0]["didNotPlay"]
        history[event["id"]] = int(match[0]["stats"][group["keys"].index("minutes")]) if played else 0
    if not matched:
        raise ValueError(f"No verified identity for {player}")
    return {"tip": current["date"], "minutes": history, "minutes_per_team_game": sum(history.values()) / 10}


def orlando_trace(client, changes):
    # Audit the only player in the seven-day screen above 30 minutes per team game.
    (change,) = [r for r in changes if r["minutes_per_team_game"] >= 30]
    day = date(2026, 11, 28)
    key = (change["game"], change["player"])
    old, before = report_statuses(client, day, 3, 15)
    new, after = report_statuses(client, day, 3, 30)
    assert old[key][0] == "Questionable" and new[key][0] == "Out"
    modified = get(client, after["url"]).headers["last-modified"]
    released = int(parsedate_to_datetime(modified).timestamp())
    assert 0 < timestamp(change["tip"]) - released and datetime.fromtimestamp(released, NY).date() == day

    points = Counter()
    for game_id in change["minutes"]:
        teams = espn(client, "summary", event=game_id)["boxscore"]["players"]
        group = next(t for t in teams if t["team"]["name"] == "Magic")["statistics"][0]
        for a in group["athletes"]:
            if not a["didNotPlay"] and a["stats"]:
                points[a["athlete"]["displayName"]] += int(a["stats"][group["keys"].index("points")])
    player, total = points.most_common(1)[0]
    assert player == "Franz Wagner" and (key[0], "Wagner, Franz") not in new
    event = "KXNBAPTS-26NOV28ORLWAS"
    quotes = {}
    decision = released + 300
    # Use completed minute candles only. The archived book has no receipt times or depth.
    archived = (
        timestamp(get(client, BASE + "/historical/cutoff").json()["market_settled_ts"])
        > timestamp(change["tip"]) + 86400
    )
    path = "/historical/markets" if archived else "/markets"
    for m in pages(client, path, "markets", event_ticker=event, limit=1000):
        if m["yes_sub_title"].split(":")[0] != player or timestamp(m["open_time"]) >= released:
            continue
        ticker = m["ticker"]
        at = released // 60 * 60
        rows = {b["end_period_ts"]: b for b in market_candles(client, ticker, archived, at - 60, at + 300)}
        quotes[ticker] = {}
        for label, close in (("pre", at), ("post", at + 300)):
            bar = rows.get(close, {})
            quotes[ticker][label] = [cents(bar, field) for field in ("yes_bid", "yes_ask")]

    def narrow(quote):
        bid, ask = quote
        return bid is not None and ask is not None and 0 < bid < ask < 100 and ask - bid <= 5.000001

    eligible = [ticker for ticker, q in quotes.items() if narrow(q["pre"])]
    selected = min(
        eligible, key=lambda t: (abs(sum(quotes[t]["pre"]) / 2 - 50), int(t.split("-")[-1])), default=None
    )
    result = {
        "previous": before,
        "first_out": after,
        "last_modified": modified,
        "tip": change["tip"],
        "teammate": player,
        "prior_points": total,
        "event": event,
        "quotes": quotes,
        "selected": selected,
    }
    if selected and narrow(quotes[selected]["post"]):
        cap = quotes[selected]["post"][1]
        cutoff = timestamp(get(client, BASE + "/historical/cutoff").json()["trades_created_ts"])
        tape = window_trades(client, selected, decision, decision + 60, cutoff)
        result.update(
            price_gate=cap <= quotes[selected]["pre"][1] + 2,
            prints=len(tape),
            tape_check=execution("yes", cap, tape, selected),
        )
    return result


def audit():
    with paced_client() as client:
        if OUT.exists():
            captured = json.loads(OUT.read_text())
            markets, timestamp = captured["series"], captured["inventory_utc"]
        else:
            markets = {
                s: listings(client, s) for s in ("KXNBAPTS", "KXHIGHNY", "KXNETFLIXRANKMOVIE", "KXSPOTIFYW")
            }
            timestamp = datetime.now(UTC).isoformat()
        teams = espn(client, "teams", limit=50)["sports"][0]["leagues"][0]["teams"]
        team_ids = {t["team"]["name"].split()[-1]: t["team"]["id"] for t in teams}
        snapshots = []
        for offset in range(7):
            day = date(2026, 11, 24) + timedelta(days=offset)
            first, a = report_statuses(client, day, 3)
            last, b = report_statuses(client, day, 6)
            changes = []
            for (game, player), (status, team) in sorted(first.items()):
                if status == "Questionable" and last.get((game, player)) == ("Out", team):
                    changes.append(
                        dict(
                            game=game,
                            player=player,
                            team=team,
                            **prior_minutes(client, day, player, team_ids[team]),
                        )
                    )
            snapshots.append({"day": str(day), "first": a, "last": b, "changes": changes})
        trace = orlando_trace(client, [r for s in snapshots for r in s["changes"]])
        save(OUT, {"inventory_utc": timestamp, "series": markets, "injury_days": snapshots, "trace": trace})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "report"))
    if parser.parse_args().action == "build":
        audit()
    data = json.loads(OUT.read_text())
    for s, row in data["series"].items():
        print(s, len(row["november"]), len(row["open"]), row["latest_settled"])
    for day in data["injury_days"]:
        for change in day["changes"]:
            print(day["day"], change["game"], change["player"], change["minutes_per_team_game"])
    print("Orlando trace", json.dumps(data["trace"]))
