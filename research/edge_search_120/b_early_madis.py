"""Resolve older candidate METAR hours to NOAA MADIS original text and actual receipt."""

import csv
import gzip
import io
import math
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import urlencode

from scipy.io import netcdf_file

from research.edge_search_120.b_common import CACHE, SOURCE, dump, load
from research.edge_search_120.b_earlier_development import OUT
from research.edge_search_120.b_prior_weather import STANDARD, to_f
from research.edge_search_120.b_weather import cleanchar, get


def extreme(raw, obs, midnight):
    if " RMK " not in raw:
        return {}
    rem = raw.partition(" RMK ")[2]
    spot = re.findall(r"(?:^|\s)T([01]\d{3})[01]\d{3}(?=\s|$)", rem)
    high = re.findall(r"(?:^|\s)1([01]\d{3})(?=\s|$)", rem)
    values = {}
    if len(spot) == 1:
        values["spot"] = to_f(spot[0])
    if len(high) == 1 and midnight <= obs - 21600:
        values["six_hour_high"] = to_f(high[0])
    return values


def madis_hour(h):
    tm = datetime.fromtimestamp(h, UTC)
    file = f"{tm:%Y%m%d_%H}00.gz"
    p = CACHE / "weather" / file
    ref = get(f"{SOURCE}/{tm:%Y/%m/%d}/point/metar/netcdf/{file}", p)
    observations = defaultdict(list)
    with netcdf_file(io.BytesIO(gzip.decompress(p.read_bytes())), mmap=False) as f:
        variables = f.variables
        for i, station in enumerate(variables["stationName"][:]):
            st = cleanchar(station)
            if not st.startswith("K") or st[1:] not in STANDARD:
                continue
            raw = cleanchar(variables["rawMETAR"][i])
            kind = cleanchar(variables["reportType"][i])
            rec = int(variables["timeReceived"][i])
            obs = int(variables["timeObs"][i])
            if (
                kind not in ("METAR", "SPECI")
                or bool(variables["correction"][i])
                or " COR " in (" " + raw + " ")
            ):
                continue
            if not h - 900 <= obs < h + 2700 or not obs <= rec < 4000000000:
                continue
            if not re.search(
                r"\b"
                + st
                + " "
                + datetime.fromtimestamp(obs, UTC).strftime("%d%H%M")
                + r"Z\b",
                raw,
            ):
                continue
            observations[st].append(
                {"received": rec, "observed": obs, "raw": raw, "kind": kind}
            )
    return h, (dict(observations), ref)


def build():
    sources = load(OUT / "development-sources.json.gz")
    needs = {
        e: r
        for e, r in sources.items()
        if r["ingest_source"] == "needs older MADIS" or r["available_reports"] == 0
    }
    if not needs:
        dump(OUT / "complete-development-sources.json.gz", sources)
        return
    first = min(r["target_date"] for r in needs.values())
    last = max(r["target_date"] for r in needs.values())
    a = datetime.fromisoformat(first)
    b = datetime.fromisoformat(last) + timedelta(days=2)
    cities = sorted({r["city"] for r in needs.values()})
    args = [("station", s[1:]) for s in cities] + [
        ("data", "metar"),
        ("year1", str(a.year)),
        ("month1", str(a.month)),
        ("day1", str(a.day)),
        ("year2", str(b.year)),
        ("month2", str(b.month)),
        ("day2", str(b.day)),
        ("tz", "Etc/UTC"),
        ("format", "onlycomma"),
        ("latlon", "no"),
        ("elev", "no"),
        ("missing", "M"),
        ("trace", "T"),
        ("direct", "no"),
        ("report_type", "3"),
        ("report_type", "4"),
    ]
    p = CACHE / "early" / f"iem-{first}-{last}.csv"
    ref = get(
        "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?" + urlencode(args),
        p,
    )
    ix = defaultdict(list)
    with p.open() as fp:
        for r in csv.DictReader(fp):
            st = "K" + r["station"]
            obs = datetime.fromisoformat(r["valid"]).replace(tzinfo=UTC).timestamp()
            day = (
                datetime.fromtimestamp(obs, timezone(timedelta(hours=STANDARD[st[1:]])))
                .date()
                .isoformat()
            )
            ix[st, day].append((obs, r["metar"]))
    needed = {}
    for e, r in needs.items():
        st = r["city"]
        midnight = (
            datetime.fromisoformat(r["target_date"])
            .replace(tzinfo=timezone(timedelta(hours=STANDARD[st[1:]])))
            .timestamp()
        )
        hours = set()
        usable = []
        proofs = 0
        cutoff = r["afternoon_issue"] - 900
        for obs, raw in ix[st, r["target_date"]]:
            if obs > cutoff:
                continue
            vals = extreme(raw, obs, midnight)
            if vals:
                usable.append(obs)
            if vals and max(vals.values()) >= r["minimum_proving_high_f"]:
                hours.add(int((obs + 900) // 3600 * 3600))
                proofs += 1
        r.update(
            ingest_source="IEM index plus NOAA MADIS original",
            index_usable_reports=len(usable),
            index_eligible_hours=sorted(hours),
            index_proving_observations=proofs,
            available_reports=None,
            earliest_available_report=None,
        )
        needed[e] = {
            "midnight": midnight,
            "remaining": sorted(hours),
            "verified_hours": [],
        }
    saved = {}
    while True:
        batch = set()
        for e, rounds in needed.items():
            r = needs[e]
            q = rounds["remaining"]
            proof = r["first_proof"]
            if q and (not proof or q[0] - 900 <= proof["received"]):
                batch.add(q[0])
        if not batch:
            break
        todo = sorted(batch - saved.keys())
        if todo:
            with ThreadPoolExecutor(2) as pool:
                saved.update(pool.map(madis_hour, todo))
        for e, rounds in needed.items():
            if not rounds["remaining"] or rounds["remaining"][0] not in batch:
                continue
            r = needs[e]
            hour = rounds["remaining"].pop(0)
            rounds["verified_hours"].append(hour)
            for o in saved[hour][0].get(r["city"], []):
                rec = o["received"]
                obs = o["observed"]
                if not rounds["midnight"] <= obs <= rec <= r["afternoon_issue"] - 900:
                    continue
                vals = extreme(o["raw"], obs, rounds["midnight"])
                old = r["first_proof"]
                if vals and max(vals.values()) >= r["minimum_proving_high_f"]:
                    r["earlier_reports_proving_boundary"] += 1
                    if old is None or (rec, obs, o["raw"]) < (
                        old["received"],
                        old["observed"],
                        old["raw"],
                    ):
                        r["first_proof"] = dict(o, values=vals)
                        r["decision"] = math.ceil((rec + 300) / 60) * 60
        print(
            "older cities",
            len(needs),
            "verified proofs",
            sum(bool(r["first_proof"]) for r in needs.values()),
            "MADIS files",
            len(saved),
            flush=True,
        )
    for e, r in needs.items():
        r["madis_files_checked"] = needed[e]["verified_hours"]
    dump(OUT / "complete-development-sources.json.gz", sources)
    dump(
        OUT / "older-source-requests.json.gz",
        {
            "IEM": ref,
            "MADIS": {k: v[1] for k, v in saved.items()},
            "filter": "Original reports only. MADIS correction flag or COR marker excludes a report.",
        },
    )


if __name__ == "__main__":
    build()
