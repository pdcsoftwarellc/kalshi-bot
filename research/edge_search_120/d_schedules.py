"""Verify predecision kickoff knowledge against dated public fixture revisions."""

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from research.edge_search_120.c_public import dump, load, timestamp
from research.edge_search_120.d_data import DATA, OUT

TEAMS = {
    "D1": [
        ("1. FC Köln", "FC Koln"),
        ("1. FC Union Berlin", "Union Berlin"),
        ("1. FSV Mainz 05", "Mainz"),
        ("Bayer 04 Leverkusen", "Leverkusen"),
        ("Borussia Dortmund", "Dortmund"),
        ("Borussia Mönchengladbach", "M'gladbach"),
        ("Eintracht Frankfurt", "Ein Frankfurt"),
        ("FC Augsburg", "Augsburg"),
        ("FC Bayern München", "Bayern Munich"),
        ("FC Schalke 04", "Schalke 04"),
        ("Hamburger SV", "Hamburg"),
        ("RB Leipzig", "RB Leipzig"),
        ("SC Freiburg", "Freiburg"),
        ("SC Paderborn 07", "Paderborn"),
        ("SV 07 Elversberg", "Elversberg"),
        ("SV Werder Bremen", "Werder Bremen"),
        ("TSG 1899 Hoffenheim", "Hoffenheim"),
        ("VfB Stuttgart", "Stuttgart"),
    ],
    "I1": [
        ("AC Milan", "Milan"),
        ("AC Monza", "Monza"),
        ("ACF Fiorentina", "Fiorentina"),
        ("AS Roma", "Roma"),
        ("Atalanta BC", "Atalanta"),
        ("Bologna FC 1909", "Bologna"),
        ("Cagliari Calcio", "Cagliari"),
        ("Como 1907", "Como"),
        ("FC Internazionale Milano", "Inter"),
        ("Frosinone Calcio", "Frosinone"),
        ("Genoa CFC", "Genoa"),
        ("Juventus FC", "Juventus"),
        ("Parma Calcio 1913", "Parma"),
        ("SS Lazio", "Lazio"),
        ("SSC Napoli", "Napoli"),
        ("Torino FC", "Torino"),
        ("US Lecce", "Lecce"),
        ("US Sassuolo Calcio", "Sassuolo"),
        ("Udinese Calcio", "Udinese"),
        ("Venezia FC", "Venezia"),
    ],
    "F1": [
        ("AJ Auxerre", "Auxerre"),
        ("AS Monaco FC", "Monaco"),
        ("Angers SCO", "Angers"),
        ("ES Troyes AC", "Troyes"),
        ("FC Lorient", "Lorient"),
        ("Le Havre AC", "Le Havre"),
        ("Le Mans FC", "Le Mans"),
        ("Lille OSC", "Lille"),
        ("OGC Nice", "Nice"),
        ("Olympique Lyonnais", "Lyon"),
        ("Olympique de Marseille", "Marseille"),
        ("Paris FC", "Paris FC"),
        ("Paris Saint-Germain FC", "Paris SG"),
        ("RC Strasbourg Alsace", "Strasbourg"),
        ("Racing Club de Lens", "Lens"),
        ("Stade Brestois 29", "Brest"),
        ("Stade Rennais FC 1901", "Rennes"),
        ("Toulouse FC", "Toulouse"),
    ],
}


def fetch(c, key, url, **params):
    dest = DATA / "schedules" / (key + ".json.gz")
    if dest.exists():
        return load(dest)
    r = c.get(url, params=params)
    r.raise_for_status()
    data = r.json()
    dump(dest, data)
    return data


def main():
    fixtures = load(OUT / "fixtures.json.gz")["divisions"]
    claims = {}
    sources = []
    with httpx.Client(follow_redirects=True, timeout=25) as c:
        for div, league in {"D1": "de", "I1": "it", "F1": "fr"}.items():
            filename = f"2026-27/{league}.1.json"
            names = dict(TEAMS[div])
            commits = fetch(
                c,
                div + "-commits",
                "https://api.github.com/repos/openfootball/football.json/commits",
                path=filename,
                per_page=100,
                until="2026-12-07T23:46:17Z",
            )
            history = {}
            for co in sorted(commits, key=lambda x: x["commit"]["committer"]["date"]):
                sha = co["sha"]
                published = timestamp(co["commit"]["committer"]["date"])
                url = "https://raw.githubusercontent.com/openfootball/football.json/" + sha + "/" + filename
                src = fetch(c, div + "-" + sha, url)
                sources.append({"sha": sha, "path": filename, "commit_time": published, "url": url})
                for x in src["matches"]:
                    if x["team1"] not in names or x["team2"] not in names:
                        continue
                    key = (names[x["team1"]], names[x["team2"]])
                    z = ZoneInfo({"D1": "Europe/Berlin", "I1": "Europe/Rome", "F1": "Europe/Paris"}[div])
                    val = x.get("time")
                    try:
                        dt = (
                            datetime.fromisoformat(x["date"] + "T" + val).replace(tzinfo=z).timestamp()
                            if val
                            else None
                        )
                    except ValueError:
                        dt = None
                    history.setdefault(key, []).append((published, dt, sha))
            for r in fixtures[div]:
                if r["date"] < "2026-08-01":
                    continue
                snapshots = [t for t in history.get((r["home"], r["away"]), []) if t[0] <= r["dt"] - 1800]
                last = max(snapshots, default=(None, None, None))
                claims[div + "|" + r["home"] + "|" + r["away"]] = {
                    "last_commit_ts": last[0],
                    "known_start": last[1],
                    "sha": last[2],
                    "agrees": last[1] is not None and last[1] == r["dt"],
                }
    dump(OUT / "schedule_evidence.json.gz", {"claims": claims, "sources": sources})
    print("published schedules agreeing", sum(v["agrees"] for v in claims.values()), "of", len(claims))


if __name__ == "__main__":
    main()
