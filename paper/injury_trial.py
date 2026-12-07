"""NBA teammate points after a direct, observed Questionable-to-Out transition."""

import json
import re
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

from paper.candidate_trials import ENDS, ET, book_batch, day, miss, submit, usable
from paper.trader import stamp
from paper.vocabulary import pages
from research.api_cost import save
from research.game_state import SPORTS
from research.web_idea_sources import ESPN, NBA, NICKNAMES, letters, pdf_text


def report_rows(text):
    datestr = game = team = tip = None
    injuries = {}
    absent = set()
    teams = re.compile(r"^.*?\b(" + "|".join(NICKNAMES) + r")\s+")
    for line in text.splitlines():
        line = " ".join(line.split())
        dt = re.match(r"^(\d\d/\d\d/\d{4})\s", line)
        if dt:
            datestr = datetime.strptime(dt[1], "%m/%d/%Y").date()
            game = team = tip = None
        clock = re.search(r"(\d{2}:\d{2}) \(ET\)", line)
        if clock:
            tip = clock[1]
        match = re.search(r"\b([A-Z]{2,3})@([A-Z]{2,3})\b", line)
        if match and datestr:
            game = f"KXNBAPTS-{datestr:%y%b%d}{match[1]}{match[2]}".upper()
            team = None
        name = teams.match(line)
        if name:
            team = name[1]
        if game and team and "NOT YET SUBMITTED" in line:
            absent.add((game, team))
        status = re.search(r"\s(Out|Questionable|Available|Probable|Doubtful)\b", line)
        if game and team and status:
            player = teams.sub("", line[: status.start()])
            if ", " in player:
                surname, first = player.split(", ", 1)
                injuries.setdefault(game, {})[letters(first + surname)] = {
                    "status": status[1],
                    "team": team,
                    "name": first + " " + surname,
                    "clock": tip,
                }
    return injuries, absent


class Injury:
    def __init__(self, api, client, directory):
        self.api, self.client = api, client
        self.raw = Path(directory) / "injury-sources"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.games = {}
        self.catalog = {}
        self.history = defaultdict(lambda: deque(maxlen=12))
        self.next_catalog = self.next_book = self.next_pdf = 0

    def get(self, path, **params):
        r = self.client.get(ESPN + path, params=params)
        r.raise_for_status()
        return r.json()

    def team_stats(self, team, game_date):
        code = team["id"]
        path = self.raw / f"team-{game_date}-{code}.json"
        # Today's inputs are frozen before the news; refresh the roster on later polls.
        if path.exists():
            data = json.loads(path.read_text())
        else:
            season = game_date.year + int(game_date.month >= 7)
            schedule = self.get(f"teams/{code}/schedule", season=season)["events"]
            prior = sorted(
                (
                    e
                    for e in schedule
                    if e["seasonType"]["type"] == 2
                    and day(stamp(e["date"])) < game_date
                    and e["competitions"][0]["status"]["type"]["completed"]
                ),
                key=lambda e: e["date"],
            )[-10:]
            stats = {}
            for e in prior:
                path_box = self.raw / f"box-{e['id']}.json"
                if not path_box.exists():
                    b = self.get("summary", event=e["id"])["boxscore"]["players"]
                    if len(b) != 2 or not all(t["statistics"] and t["statistics"][0]["athletes"] for t in b):
                        raise ValueError("Incomplete prior box score")
                    save(path_box, b)
                box = json.loads(path_box.read_text())
                group = next(t for t in box if t["team"]["id"] == code)["statistics"][0]
                for a in group["athletes"]:
                    if a["didNotPlay"] or not a["stats"]:
                        continue
                    name = a["athlete"]["displayName"]
                    row = stats.setdefault(a["athlete"]["id"], {"name": name, "minutes": 0, "points": 0})
                    minutes = a["stats"][group["keys"].index("minutes")]
                    if (
                        minutes == "--"
                        and not a["active"]
                        and a["stats"][group["keys"].index("points")] == "0"
                    ):
                        continue
                    row["minutes"] += float(minutes)
                    row["points"] += int(a["stats"][group["keys"].index("points")])
            data = {"games": [e["id"] for e in prior], "players": stats}
            # A team playing tonight can add a completed game to tomorrow's trailing ten.
            if game_date <= day(time.time()):
                save(path, data)
        roster = self.get(f"teams/{code}/roster")["athletes"]
        return {
            "games": data["games"],
            "players": {
                letters(a["displayName"]): dict(
                    data["players"].get(a["id"], {"points": 0, "minutes": 0}), name=a["displayName"]
                )
                for a in roster
            },
        }

    def refresh(self, now):
        alias = SPORTS["nba"]["alias"]
        catalog = {}
        for m in pages(self.api, "/markets", "markets", series_ticker="KXNBAPTS", status="open", limit=1000):
            name = (m.get("yes_sub_title") or "").split(":")[0]
            if not name or not m["ticker"].split("-")[-1].isdigit():
                continue
            catalog[m["ticker"]] = {
                "event": m["event_ticker"],
                "name": letters(name),
                "threshold": int(m["ticker"].split("-")[-1]),
                "close": stamp(m["close_time"]),
            }
        self.catalog = catalog
        boards = {m["event"] for m in catalog.values()}
        games = {}
        for target in [day(now), day(now) + timedelta(days=1)]:
            for e in self.get("scoreboard", dates=target.strftime("%Y%m%d"))["events"]:
                teams = {r["homeAway"]: r["team"] for r in e["competitions"][0]["competitors"]}
                tip = stamp(e["date"])
                if target > ENDS["injury"] or e["status"]["type"]["state"] != "pre" or tip < now + 25 * 60:
                    continue
                key = f"KXNBAPTS-{target:%y%b%d}".upper() + "".join(
                    alias.get(teams[k]["abbreviation"], teams[k]["abbreviation"]) for k in ("away", "home")
                )
                # Capture eligible games even when their prop board is missing.
                previous = self.games.get(key, {})
                info = previous.get("teams", {})
                if not info or now - previous.get("roster_at", 0) > 1800:
                    # Tomorrow's matchup can follow a game that has not finished yet.
                    info = {t["name"].split()[-1]: self.team_stats(t, target) for t in teams.values()}
                    checked = time.time()
                else:
                    checked = previous["roster_at"]
                games[key] = {"tip": tip, "teams": info, "roster_at": checked, "listed": key in boards}
        self.games = games
        for ticker in self.history.keys() - catalog.keys():
            del self.history[ticker]
        self.next_catalog = time.time() + 180

    def books(self, tickers):
        for ticker, q in book_batch(self.api, sorted(tickers), "yes").items():
            self.history[ticker].append(q)

    def consider(self, state, old, new, absent, received, slot):
        for game, players in new.items():
            if game in state["events"] or game not in self.games:
                continue
            g = self.games[game]
            if g["tip"] < received + 35 * 60:
                continue
            choices = []
            for key, r in players.items():
                old_row = old.get(game, {}).get(key, {})
                if (
                    r["status"] != "Out"
                    or old_row.get("status") != "Questionable"
                    or old_row.get("team") != r["team"]
                ):
                    continue
                team = g["teams"].get(r["team"])
                if g["roster_at"] > received:
                    state.setdefault("unmatched", {})[f"{slot}/{game}/{key}"] = "roster received after report"
                    continue
                if not team or (game, r["team"]) in absent:
                    continue
                if len(team["games"]) != 10 or key not in team["players"]:
                    state.setdefault("unmatched", {})[f"{slot}/{game}/{key}"] = (
                        "prior minutes or roster unavailable"
                    )
                    continue
                minutes = team["players"][key]["minutes"]
                if minutes >= 300 and r["clock"] == datetime.fromtimestamp(g["tip"], ET).strftime("%I:%M"):
                    choices.append((-minutes, r["name"], key, team))
            if not choices:
                continue
            neg, name, key, team = min(choices, key=lambda x: (x[0], x[1]))
            r = state["events"][game] = {
                "day": str(day(g["tip"])),
                "report": slot,
                "received": received,
                "tip": g["tip"],
                "out": name,
                "minutes": -neg,
                "prior_games": team["games"],
                "roster_asof": g["roster_at"],
                "side": "yes",
                "eligible": True,
                "candidate": False,
                "control": False,
                "status": "decision",
                "at": received + 300,
            }
            available = [
                (p["points"], p["name"], k)
                for k, p in team["players"].items()
                if k != key and players.get(k, {}).get("status", "Available") == "Available"
            ]
            if not available:
                miss(r, "no available teammate")
                continue
            points, mate, ident = min(available, key=lambda x: (-x[0], x[1]))
            r.update(teammate=mate, points=points)
            candidates = []
            for ticker, m in self.catalog.items():
                if m["event"] != game or m["name"] != ident:
                    continue
                q = next(
                    (q for q in reversed(self.history[ticker]) if received - 30 <= q["received"] < received),
                    None,
                )
                if usable(q):
                    candidates.append((abs(q["bid"] + q["ask"] - 100), m["threshold"], ticker, q))
            if not candidates:
                miss(r, "missing narrow pre-news book")
                continue
            _, _, ticker, q = min(candidates)
            r.update(ticker=ticker, pre=q, close=self.catalog[ticker]["close"])

    def poll_report(self, state, now):
        slot = int(now // 900) * 900
        previous = state.get("report", {})
        if now < self.next_pdf and previous.get("slot") == slot:
            return
        if now < getattr(self, "retry_pdf", 0):
            return
        dt = datetime.fromtimestamp(slot, ET)
        name = dt.strftime("Injury-Report_%Y-%m-%d_%I_%M%p.pdf")
        meta = self.raw / (name + ".json")
        cached = json.loads(meta.read_text()) if meta.exists() else {}
        headers = {"If-None-Match": cached["etag"]} if cached.get("etag") else {}
        resp = self.client.get(NBA + name, headers=headers)
        received = time.time()
        if resp.status_code in (403, 404):
            self.retry_pdf = received + 8
            return
        self.next_pdf = received + 45
        if resp.status_code != 304:
            resp.raise_for_status()
            if not resp.content.startswith(b"%PDF"):
                raise ValueError("NBA report did not contain a PDF")
            digest = sha256(resp.content).hexdigest()
            if digest != cached.get("sha256"):
                first = (
                    previous["received"]
                    if previous.get("slot") == slot and previous.get("sha256") == digest
                    else received
                )
                cached = {"received": first, "sha256": digest, "etag": resp.headers.get("etag")}
                (self.raw / (digest + ".pdf")).write_bytes(resp.content)
                save(meta, cached)
        if cached.get("sha256") == previous.get("sha256") and previous.get("slot") == slot:
            return
        record = {k: cached[k] for k in ("sha256", "received")}
        text = pdf_text(self.raw / (record["sha256"] + ".pdf"))
        if not re.search(r"Injury Report:\s*" + dt.strftime("%m/%d/%y %I:%M %p"), text):
            raise ValueError("NBA report edition mismatch")
        new, absent = report_rows(text)
        if previous.get("slot") in (slot - 900, slot):
            self.consider(state, previous["players"], new, absent, record["received"], slot)
        elif previous:
            state.setdefault("gaps", []).append([previous["slot"], slot])
        state["report"] = dict(slot=slot, players=new, **record)
        state["feed"] = {
            "report": name,
            "received": record["received"],
            "games": len(self.games),
            "listed_strikes": len(self.catalog),
            "reported_players": sum(map(len, new.values())),
            "sampled_books": len(self.history),
        }

    def step(self, state, now):
        sensitive = any(
            r["status"] == "depth" or (r["status"] == "decision" and abs(r["at"] - now) < 70)
            for r in state["events"].values()
        )
        if now >= self.next_catalog and not sensitive and (not self.games or 25 < now % 900 < 830):
            self.refresh(now)
        pending = [r for r in state["events"].values() if r["status"] == "decision"]
        tickers = {r["ticker"] for r in pending if r["at"] - 8 <= now <= r["at"]}
        if tickers:
            self.books(tickers)
        for r in pending:
            at = r["at"]
            if time.time() < at:
                continue
            q = next((q for q in reversed(self.history[r["ticker"]]) if at - 5 <= q["received"] <= at), None)
            r["decision_book"] = q
            if not usable(q) or q["ask_size"] < 1 or time.time() > at + 5:
                miss(r, "missing timely decision depth")
            else:
                cap = q["ask"]
                r["control"] = True
                submit(r, cap, cap <= r["pre"]["ask"] + 2, time.time(), min(at + 60, r["tip"], r["close"]))
        # Collect pre-news books before checking each new report, and throughout publication delays.
        if time.time() >= self.next_book:
            previous = state.get("report", {})
            watched = (
                set(self.games)
                if now % 900 >= 865 or previous.get("slot") != int(now // 900) * 900
                else set()
            )
            for game, rows in previous.get("players", {}).items():
                teams = self.games.get(game, {}).get("teams", {})
                if any(
                    r["status"] == "Questionable"
                    and teams.get(r["team"], {}).get("players", {}).get(k, {}).get("minutes", 0) >= 300
                    for k, r in rows.items()
                ):
                    watched.add(game)
            self.books([t for t, m in self.catalog.items() if m["event"] in watched])
            self.next_book = time.time() + 8
        self.poll_report(state, time.time())
