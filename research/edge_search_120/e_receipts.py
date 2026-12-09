"""Rebuild point-in-time AAA price receipts with public Git and Internet Archive GETs.

The inputs contain no contracts, market quotes, trades, or settlement results.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import io
import json
import re
import subprocess
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/raw/edge-search-120-gas-receipts"
OUT = ROOT / "research/results/edge-search-120/e_gas"
START = date(2026, 11, 1)
END = date(2026, 12, 7)
ASOF = datetime.fromisoformat("2026-12-08T00:47:00+00:00")
ET = ZoneInfo("America/New_York")
REPOS = {
    "gas-tracker": ("jacobschulman/gas-tracker", "scrape.yml"),
    "AAAGas": ("jgreathouse9/AAAGas", "state-scraper.yml"),
    "gastax": ("Bipartisan-Policy-Center/gastax", "update-gas-prices.yml"),
}
PINS = {
    "gas-tracker": "74d3c9509007e2bd3af592ae7e3aa8db14cb7659",
    "AAAGas": "2b1199135207e5915da26b14497a0ecbe0093ae3",
    "gastax": "f426126d48558a2b08496f361d1d8ad1e0bc44ae",
}
CNAMES = {
    "California": "CA",
    "Texas": "TX",
    "Florida": "FL",
    "New York": "NY",
    "Illinois": "IL",
    "Pennsylvania": "PA",
    "Ohio": "OH",
    "Georgia": "GA",
    "Arizona": "AZ",
    "Washington": "WA",
    "New Jersey": "NJ",
    "North Carolina": "NC",
    "Virginia": "VA",
    "Massachusetts": "MA",
    "Michigan": "MI",
    "Colorado": "CO",
    "Tennessee": "TN",
    "Indiana": "IN",
    "Missouri": "MO",
    "Maryland": "MD",
    "Wisconsin": "WI",
    "Minnesota": "MN",
    "South Carolina": "SC",
    "Alabama": "AL",
    "Louisiana": "LA",
    "Kentucky": "KY",
    "Oregon": "OR",
    "Oklahoma": "OK",
    "Connecticut": "CT",
    "Utah": "UT",
    "Iowa": "IA",
    "Nevada": "NV",
    "Arkansas": "AR",
    "Mississippi": "MS",
    "Kansas": "KS",
    "New Mexico": "NM",
    "Nebraska": "NE",
    "Idaho": "ID",
    "West Virginia": "WV",
    "Hawaii": "HI",
    "New Hampshire": "NH",
    "Maine": "ME",
    "Montana": "MT",
    "Rhode Island": "RI",
    "Delaware": "DE",
    "South Dakota": "SD",
    "North Dakota": "ND",
    "Alaska": "AK",
    "Vermont": "VT",
    "Wyoming": "WY",
    "District of Columbia": "DC",
    "District of Columbia (Washington, DC)": "DC",
}
FETCH_LOCK = threading.Lock()
NEXT = 0.0


def digest(b):
    return hashlib.sha256(b).hexdigest()


def write(file, x):
    file.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(
        x, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    file.write_bytes(gzip.compress(body, mtime=0) if file.suffix == ".gz" else body)


def read(file):
    b = file.read_bytes()
    return json.loads(gzip.decompress(b) if file.suffix == ".gz" else b)


def utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def git(repo, *args):
    return subprocess.check_output(
        ["git", "--git-dir=" + str(CACHE / (repo + ".git")), *args],
        stderr=subprocess.PIPE,
    )


def git_receipts():
    CACHE.mkdir(parents=True, exist_ok=True)
    mirrors = []
    meta = {}
    for short, (repo, workflow) in REPOS.items():
        dest = CACHE / (short + ".git")
        if not dest.exists():
            subprocess.run(
                [
                    "git",
                    "-c",
                    "credential.helper=",
                    "clone",
                    "--bare",
                    "--filter=blob:none",
                    "--single-branch",
                    "--shallow-since=2026-07-01",
                    "https://github.com/" + repo + ".git",
                    str(dest),
                ],
                check=True,
            )
        sourcepath = CACHE / (short + "-runs.json.gz")
        if not sourcepath.exists():
            resp = httpx.get(
                f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs",
                params={"per_page": 100, "created": "2026-10-01..2026-12-07"},
                timeout=30,
            )
            resp.raise_for_status()
            assert resp.json()["total_count"] <= 100
            sourcepath.write_bytes(gzip.compress(resp.content, mtime=0))
        runs = read(sourcepath)["workflow_runs"]
        meta[short] = {
            "repo": repo,
            "pinned_head": git(short, "rev-parse", PINS[short]).decode().strip(),
            "workflow": workflow,
            "runs_sha256": digest(gzip.decompress(sourcepath.read_bytes())),
            "failed_or_incomplete_runs": [
                {
                    "url": r["html_url"],
                    "started": r.get("run_started_at"),
                    "status": r.get("conclusion"),
                }
                for r in runs
                if r["conclusion"] != "success" and r["created_at"][:10] >= "2026-10-31"
            ],
        }
        if short == "gastax":
            meta[short]["reason"] = (
                "Source scraper rounds prices to two decimal dollars."
            )
            continue
        candidates = (
            git(
                short,
                "log",
                "--since=2026-10-30",
                "--until=2026-12-08T00:47:00Z",
                "--format=%H%x09%P%x09%cI%x09%s",
                PINS[short],
            )
            .decode()
            .splitlines()
        )
        for line in candidates:
            sha, parents, ct, subject = line.split("\t", 3)
            if short == "gas-tracker":
                if not subject.startswith("data: update gas prices "):
                    continue
                path = "api/v1/latest.json"
            else:
                if not subject.startswith("Update MasterGas.csv with data for "):
                    continue
                path = "Prices/MasterGas.csv"
            matches = [
                r
                for r in runs
                if r["head_sha"] in parents.split()
                and r["conclusion"] == "success"
                and utc(r["run_started_at"]) <= utc(ct) <= utc(r["updated_at"]) <= ASOF
            ]
            if len(matches) != 1:
                continue
            run = matches[0]
            raw = git(short, "show", sha + ":" + path)
            if short == "gas-tracker":
                j = json.loads(raw, parse_float=Decimal)
                claimed = j["date"]
                vector = {
                    st: format(vals["regular"], "f")
                    for st, vals in j["states"].items()
                    if vals.get("regular") is not None
                }
            else:
                claimed = subject[-10:]
                vector = {
                    CNAMES[row["State"]]: row["Regular"].lstrip("$")
                    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
                    if row.get("Date") == claimed and row["State"] in CNAMES
                }
            if "CA" not in vector:
                continue
            mirrors.append(
                {
                    "kind": short,
                    "nominal_utc_date": claimed,
                    "values": vector,
                    "source_field": "AAA state-summary regular",
                    "receipt": run["updated_at"],
                    "workflow_started": run["run_started_at"],
                    "commit_time": ct,
                    "sha": sha,
                    "blob_sha256": digest(raw),
                    "source": f"https://github.com/{repo}/blob/{sha}/{path}",
                    "run": run["html_url"],
                    "runner_head": run["head_sha"],
                }
            )
    write(OUT / "github_inputs.json.gz", {"meta": meta, "rows": mirrors})
    print("verified workflow receipts", Counter(r["kind"] for r in mirrors), flush=True)


def get_ia(client, url, **kw):
    global NEXT
    for i in range(4):
        with FETCH_LOCK:
            time.sleep(max(0.0, NEXT - time.monotonic()))
            NEXT = time.monotonic() + 0.75
        try:
            r = client.get(url, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** (i + 1))
                continue
            return r
        except httpx.TransportError:
            if i == 3:
                raise
    raise ValueError("persistent HTTP throttle")


def plain(s):
    return " ".join(html.unescape(re.sub("<[^>]+>", " ", s)).split())


def parse_aaa(raw, kind):
    body = raw.decode("utf-8", "replace")
    text = plain(body)
    days = {
        datetime.strptime(x, "%m/%d/%y").date().isoformat()
        for x in re.findall(r"Price as of\s+(\d{1,2}/\d{1,2}/\d{2})(?!\d)", text, re.I)
    }
    if len(days) != 1:
        return None
    today = days.pop()
    if kind == "national_map":
        matches = re.findall(
            r'(?:^|[;"\x27])([A-Z]{2}),([^,;]+),\$([0-9]+\.[0-9]+),https?://gasprices\.aaa\.com/?\?state=([A-Z]{2})',
            body,
        )
        prices = {
            st: price
            for st, name, price, link in matches
            if link == st and CNAMES.get(name) == st
        }
        if len(prices) >= 48 and "CA" in prices:
            return {"aaa_asof": today, "current": prices, "yesterday": {}}
        return None
    tables = re.findall(r"<table\b[^>]*>.*?</table\s*>", body, flags=re.S | re.I)
    if kind == "state":
        ca = re.search(r"California Avg\.\s*\$([0-9]+\.[0-9]+)", text, re.I)
        if ca is None:
            return None
        for table in tables:
            t = plain(table)
            match = re.search(r"Current Avg\.\s*\$([0-9]+\.[0-9]+)", t, re.I)
            prior = re.search(r"Yesterday Avg\.\s*\$([0-9]+\.[0-9]+)", t, re.I)
            if match and prior and Decimal(match[1]) == Decimal(ca[1]):
                return {
                    "aaa_asof": today,
                    "current": {"CA": match[1]},
                    "yesterday": {"CA": prior[1]},
                }
    else:
        for table in tables:
            if not re.search(r"\bState\s+Regular\b", plain(table), re.I):
                continue
            prices = {}
            for row in re.findall(r"<tr\b[^>]*>.*?</tr\s*>", table, re.S | re.I):
                cells = [
                    plain(c)
                    for c in re.findall(r"<td\b[^>]*>(.*?)</td\s*>", row, re.S | re.I)
                ]
                if (
                    len(cells) >= 2
                    and cells[0] in CNAMES
                    and re.fullmatch(r"\$\d+\.\d+", cells[1])
                ):
                    prices[CNAMES[cells[0]]] = cells[1][1:]
            if len(prices) >= 48 and "CA" in prices:
                return {"aaa_asof": today, "current": prices, "yesterday": {}}
    return None


def archive(national=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    candidates = {}
    with httpx.Client(follow_redirects=True, timeout=28) as client:
        indexes = (
            [("national", "national_map", "gasprices.aaa.com/")]
            if national
            else [
                ("ca", "state", "gasprices.aaa.com/?state=CA"),
                ("summary", "summary", "gasprices.aaa.com/state-gas-price-averages/"),
            ]
        )
        for name, kind, url in indexes:
            index = CACHE / (name + "-index.json")
            if not index.exists():
                params = {
                    "url": url,
                    "from": "20261031",
                    "to": "20261207",
                    "output": "json",
                    "filter": "statuscode:200",
                    "fl": "timestamp,original,digest,statuscode,mimetype",
                }
                try:
                    r = client.get(
                        "https://web.archive.org/cdx/search/cdx",
                        params=params,
                        timeout=30,
                    )
                    r.raise_for_status()
                    index.write_bytes(r.content)
                except httpx.HTTPError as ex:
                    print("CDX temporarily unavailable", name, str(ex)[:90], flush=True)
                    continue
            ls = read(index)
            if len(ls) > 2000:
                raise RuntimeError("CDX pagination required")
            for ts, original, dg, status, mime in ls[1:]:
                if mime != "text/html":
                    continue
                if kind == "state" and not re.search(
                    r"[?&]state=CA(?:&|$)", original, re.I
                ):
                    continue
                candidates[(ts, original)] = (kind, ts, original, dg)

        def one(item):
            kind, ts, orig, dg = item
            key = digest((ts + " " + orig).encode())
            capt = CACHE / ("archive-" + key + ".json.gz")
            if capt.exists():
                return read(capt)
            url = f"https://web.archive.org/web/{ts}id_/{orig}"
            metadata = {"kind": kind, "capture": ts, "source": url, "cdx_digest": dg}
            try:
                r = get_ia(client, url)
                received = r.headers.get("memento-datetime")
                when = datetime.strptime(ts, "%Y%m%d%H%M%S").replace(
                    tzinfo=timezone.utc
                )
                if (
                    r.status_code != 200
                    or not received
                    or parsedate_to_datetime(received) != when
                ):
                    return {
                        **metadata,
                        "error": "HTTP or Memento capture mismatch",
                        "http": r.status_code,
                        "memento_datetime": received,
                    }
                parsed = parse_aaa(r.content, kind)
                if parsed is None:
                    return {
                        **metadata,
                        "error": "could not identify dated regular-price table",
                        "sha256": digest(r.content),
                    }
                metadata.update(
                    parsed,
                    sha256=digest(r.content),
                    receipt=when.isoformat(),
                    memento_datetime=received,
                )
                # Keep archive identity and exact price fields. The linked memento supplies the full body.
                write(capt, metadata)
                return metadata
            except (httpx.HTTPError, ValueError) as ex:
                return {**metadata, "error": str(ex)}

        rows = []
        with ThreadPoolExecutor(3) as pool:
            for n, row in enumerate(
                pool.map(one, sorted(candidates.values(), key=lambda r: r[1]))
            ):
                rows.append(row)
                if (n + 1) % 10 == 0:
                    print("mementos read", n + 1, "/", len(candidates), flush=True)
    write(
        OUT / ("homepage_inputs.json.gz" if national else "archive_inputs.json.gz"),
        {
            "rows": rows,
            "indices": {
                p.name: digest(p.read_bytes()) for p in CACHE.glob("*-index.json")
            },
        },
    )
    print(
        "mementos",
        len(rows),
        "parsed",
        Counter(r["kind"] for r in rows if "receipt" in r),
        "errors",
        Counter(r.get("error") for r in rows if "error" in r),
        flush=True,
    )


def build(national=False):
    all_archive = read(OUT / "archive_inputs.json.gz")["rows"]
    all_mirrors = read(OUT / "github_inputs.json.gz")["rows"]
    refs = {}
    official = defaultdict(lambda: defaultdict(list))
    snapshots = defaultdict(list)
    for r in all_archive:
        if "receipt" not in r or utc(r["receipt"]) > ASOF:
            continue
        ref = r["source"]
        refs[ref] = {k: v for k, v in r.items() if k not in ("current", "yesterday")}
        day = date.fromisoformat(r["aaa_asof"])
        snapshots[day].append(r)
        for role, offset in (("current", 0), ("yesterday", -1)):
            for state, price in r[role].items():
                official[(day + timedelta(days=offset), state)][Decimal(price)].append(
                    {
                        "receipt": r["receipt"],
                        "source": ref,
                        "kind": "aaa_" + r["kind"],
                        "field": role,
                        "asof": r["aaa_asof"],
                    }
                )
    verified = defaultdict(lambda: defaultdict(list))
    homepage_corroborated = []
    if national:
        all_home = (
            read(OUT / "homepage_inputs.json.gz")["rows"]
            + read(OUT / "commoncrawl_inputs.json.gz")["rows"]
        )
        for r in all_home:
            if "receipt" not in r or utc(r["receipt"]) > ASOF:
                continue
            # The headline date is national. Require the full price vector to match a dated
            # state-summary page near the capture before advancing any state's bound.
            date_label = date.fromisoformat(r["aaa_asof"])
            matches = []
            for d in (
                date_label - timedelta(days=1),
                date_label,
                date_label + timedelta(days=1),
            ):
                samples = [x for x in snapshots.get(d, []) if x["kind"] == "summary"]
                for other in samples:
                    common = set(other["current"]) & set(r["current"])
                    if len(common) >= 48 and all(
                        Decimal(other["current"][k]) == Decimal(r["current"][k])
                        for k in common
                    ):
                        matches.append(d)
                        break
            ref = r["source"]
            refs[ref] = {
                k: v for k, v in r.items() if k not in ("current", "yesterday")
            }
            effective = matches[0] if len(matches) == 1 else None
            homepage_corroborated.append(
                {
                    "source": ref,
                    "receipt": r["receipt"],
                    "aaa_national_date": r["aaa_asof"],
                    "effective_state_date": effective.isoformat()
                    if effective
                    else None,
                    "CA": r["current"]["CA"],
                }
            )
            if effective:
                for state, price in r["current"].items():
                    verified[(effective, state)][Decimal(price)].append(
                        {
                            "receipt": r["receipt"],
                            "source": ref,
                            "kind": (
                                "commoncrawl_" if r["kind"].startswith("cc_") else ""
                            )
                            + "aaa_homepage_matched_full_vector",
                            "field": "current",
                            "asof": r["aaa_asof"],
                        }
                    )
    mirror_registry = []
    for r in all_mirrors:
        t = utc(r["receipt"])
        local = t.astimezone(ET).date()
        window = [local - timedelta(days=1), local, local + timedelta(days=1)]
        matching = []
        for day in window:
            comparisons = []
            for official_row in snapshots.get(day, []):
                common = set(official_row["current"]) & set(r["values"])
                if len(common) < 48:
                    continue
                comparisons.append(
                    all(
                        Decimal(official_row["current"][st]) == Decimal(r["values"][st])
                        for st in common
                    )
                )
            if any(comparisons):
                matching.append(day)
        # Match the entire independently dated state vector, not just a potentially repeated CA value.
        ref = r["source"]
        refs[ref] = {k: v for k, v in r.items() if k != "values"}
        effective = matching[0] if len(matching) == 1 else None
        mirror_registry.append(
            {
                k: v
                for k, v in {
                    "source": ref,
                    "receipt": r["receipt"],
                    "nominal_utc_date": r["nominal_utc_date"],
                    "effective_date_full_vector_matched": effective.isoformat()
                    if effective
                    else None,
                    "california": r["values"]["CA"],
                    "repository": r["kind"],
                }.items()
            }
        )
        if effective:
            for state, value in r["values"].items():
                verified[(effective, state)][Decimal(value)].append(
                    {
                        "receipt": r["receipt"],
                        "source": ref,
                        "kind": "github_matched_full_vector",
                        "field": "current",
                        "asof": effective.isoformat(),
                    }
                )

    def covers(day, st, mirrors):
        di = official[(day, st)]
        if len(di) != 1:
            return None
        value = next(iter(di))
        extras = verified[(day, st)][value] if mirrors else []
        if mirrors == "home_only":
            extras = [r for r in extras if "homepage" in r["kind"]]
        candidates = di[value] + extras
        best = min(candidates, key=lambda x: (utc(x["receipt"]), x["source"]))
        return {"value": format(value, "f"), "value_date": day.isoformat(), **best}

    def pair(d, st, mirrors):
        current = covers(d, st, mirrors)
        prior = covers(d - timedelta(days=1), st, mirrors)
        if not current or not prior:
            return None
        at = max(utc(current["receipt"]), utc(prior["receipt"]))
        return {
            "receipt_utc": at.isoformat(),
            "current": current,
            "previous": prior,
            "change_cents": format(
                (Decimal(current["value"]) - Decimal(prior["value"])) * 100, "f"
            ),
            "same_et_day": at.astimezone(ET).date() == d,
        }

    output = []
    for offset in range((END - START).days + 1):
        d = START + timedelta(days=offset)
        states = {}
        for state in sorted(set(CNAMES.values())):
            first = pair(d, state, False)
            mirr = pair(d, state, True)
            if first or mirr:
                states[state] = {
                    "official": first,
                    "with_dated_vector_corroboration": mirr,
                }
        conflicts = (
            [format(v, "f") for v in sorted(official[(d, "CA")])]
            if len(official[(d, "CA")]) > 1
            else []
        )
        output.append(
            {
                "date": d.isoformat(),
                "state": "CA",
                "official": pair(d, "CA", False),
                "with_dated_vector_corroboration": pair(d, "CA", True),
                "conflicting_california_values": conflicts,
                "unverified_mirror_receipts": [
                    r
                    for r in mirror_registry
                    if r["nominal_utc_date"] == d.isoformat()
                    and not r["effective_date_full_vector_matched"]
                ],
                "states_from_same_summary_page": {
                    st: v for st, v in states.items() if st != "CA"
                },
            }
        )
    data = {
        "window": [START.isoformat(), END.isoformat()],
        "study_cutoff_utc": ASOF.isoformat(),
        "precision": "Raw dollar strings; change is decimal dollars times 100; neither price nor change rounded.",
        "receipt_semantics": "Official values from timestamp-matched Internet Archive mementos with the AAA page as-of date. Current/previous bound is the later of the two measured receipts. Historical first release, admissible market timing and executions are not determined by these sources. GitHub earlier receipts lack an as-of date; corroborating the complete state vector from an independently dated official archive uses later validation and does not make that date decision-visible. Conflicting official values are omitted.",
        "sources": refs,
        "mirrors": mirror_registry,
        "rows": output,
        "by_date": {
            r["date"]: {
                key: r[key]
                for key in (
                    "official",
                    "with_dated_vector_corroboration",
                    "unverified_mirror_receipts",
                    "conflicting_california_values",
                )
            }
            for r in output
        },
    }
    if national:
        for r in data["rows"]:
            home = pair(date.fromisoformat(r["date"]), "CA", "home_only")
            r["official_plus_dated_homepage"] = home
            data["by_date"][r["date"]]["official_plus_dated_homepage"] = home
        data["homepage_corroborated"] = homepage_corroborated
        data["base_v1_sha256"] = digest((OUT / "receipts_v1.json.gz").read_bytes())
    write(OUT / ("receipts_v2.json.gz" if national else "receipts.json.gz"), data)
    for key in ("official", "with_dated_vector_corroboration"):
        valid = [x for x in output if x[key]]
        early = [
            x
            for x in valid
            if x[key]["same_et_day"]
            and utc(x[key]["receipt_utc"]).astimezone(ET).hour < 4
        ]
        print(
            key,
            len(valid),
            "same local day",
            sum(x[key]["same_et_day"] for x in valid),
            "by 04 ET",
            len(early),
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "phase", choices=["git", "archive", "build", "home", "build-v2"]
    )
    action = {
        "git": git_receipts,
        "archive": archive,
        "build": build,
        "home": lambda: archive(True),
        "build-v2": lambda: build(True),
    }[parser.parse_args().phase]
    action()
