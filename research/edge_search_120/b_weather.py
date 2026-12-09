"""Recover timestamped NWS bulletins and MADIS METARs from public source archives."""

import gzip
import hashlib
import io
import math
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from scipy.io import netcdf_file

from research.edge_search_120.b_common import (
    ABBR,
    AFOS,
    CACHE,
    FIRST,
    HIGH,
    LAST,
    LOW,
    OUT,
    SERIES,
    SOURCE,
    TZ,
    days,
    dump,
    event,
    sha,
)

ISSUE = re.compile(
    r"^(\d{1,4}) (AM|PM) (\w{3}) \w{3} (\w{3}) (\d{1,2}) (\d{4})", re.MULTILINE
)
TARGET = re.compile(r"CLIMATE SUMMARY FOR ((?:[A-Z]{3,9}) \d{1,2} \d{4})")
WMO = re.compile(
    r"^([A-Z]{4}\d{2}) (K[A-Z]{3}) (\d{2})(\d{2})(\d{2})(?: (\w{3}))?\s*\n(CLI[A-Z]{3})",
    re.MULTILINE,
)
VALID = re.compile(r"VALID TODAY AS OF\s+(\d{1,4})(?::(\d{2}))?\s*(AM|PM) LOCAL TIME")
VALUE = re.compile(r"^\s*MAXIMUM\s+(-?\d+)(?:R|\s)", re.MULTILINE)
MINIMUM = re.compile(r"^\s*MINIMUM\s+(-?\d+)(?:R|\s)", re.MULTILINE)


def get(url, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        for i in range(5):
            try:
                r = httpx.get(url, timeout=60, follow_redirects=True)
                r.raise_for_status()
                tmp = path.with_suffix(".part")
                tmp.write_bytes(r.content)
                tmp.replace(path)
                break
            except (httpx.TransportError, httpx.HTTPStatusError):
                if i == 4:
                    raise
                time.sleep(2**i)
    return {"url": url, "file": str(path.relative_to(CACHE)), "sha256": sha(path)}


def hour(clock, ampm):
    token = clock.replace(":", "")
    h, m = (int(token), 0) if len(token) <= 2 else (int(token[:-2]), int(token[-2:]))
    if not 1 <= h <= 12 or not 0 <= m < 60:
        raise ValueError(clock)
    return h % 12 + (12 if ampm == "PM" else 0), m


def cli(station):
    url = (
        AFOS
        + "?"
        + urlencode(
            {
                "pil": "CLI" + station,
                "sdate": str(FIRST),
                "edate": str(LAST + timedelta(days=1)) + "T13:00Z",
                "fmt": "text",
                "limit": 9999,
            }
        )
    )
    path = CACHE / "weather" / ("CLI" + station + "-all.txt")
    ref = get(url, path)
    data = path.read_text(errors="replace").replace("\r", "")
    groups = defaultdict(list)
    for block in data.split("\x03"):
        w, issue, target, high, low = (
            pat.search(block) for pat in (WMO, ISSUE, TARGET, VALUE, MINIMUM)
        )
        if not all([w, issue, target, high, low]) or w[7] != "CLI" + station:
            continue
        try:
            d = datetime.strptime(target[1], "%B %d %Y").date()
            iday = datetime.strptime(" ".join(issue.groups()[3:]), "%b %d %Y").date()
            z = timezone(timedelta(hours=ABBR[issue[3]]))
            ih, im = hour(issue[1], issue[2])
            local = datetime.combine(iday, datetime.min.time(), z).replace(
                hour=ih, minute=im
            )
            if local.astimezone(TZ[station]).utcoffset() != local.utcoffset():
                continue
            header = local.astimezone(UTC).replace(hour=int(w[4]), minute=int(w[5]))
            dated_headers = [
                header + timedelta(days=offset)
                for offset in range(-2, 3)
                if (header + timedelta(days=offset)).day == int(w[3])
            ]
            if len(dated_headers) != 1:
                continue
            header = dated_headers[0]
            consistent_issue = abs((local - header).total_seconds()) <= 15 * 60
        except (KeyError, ValueError, OverflowError):
            continue
        if not FIRST <= d <= LAST:
            continue
        valid = VALID.search(block)
        vh, vm = hour(valid[1] + (valid[2] or ""), valid[3]) if valid else (None, None)
        corrected = bool(
            w[6]
            and w[6].startswith("CC")
            or "...CORRECTED" in block
            or "CLIMATE REPORT...CORRECTED" in block
        )
        ts = int(header.timestamp())
        groups[str(d)].append(
            {
                "issue": ts,
                "text_issue": int(local.timestamp()),
                "product": f"{header:%Y%m%d%H%M}-{w[2]}-{w[1]}-{w[7]}"
                + ("-" + w[6] if w[6] else ""),
                "printed_product": f"{local.astimezone(UTC):%Y%m%d%H%M}-{w[2]}-{w[1]}-{w[7]}"
                + ("-" + w[6] if w[6] else ""),
                "issue_clock_consistent": consistent_issue,
                "maximum": int(high[1]),
                "minimum": int(low[1]),
                "initial_afternoon": bool(
                    valid
                    and consistent_issue
                    and d == iday
                    and (12, 0) <= (ih, im) <= (20, 0)
                    and (vh, vm) <= (ih, im)
                    and not corrected
                ),
                "final_report": bool(not valid and d < iday),
                "corrected": corrected,
                "valid_local": f"{vh:02}:{vm:02}" if valid else None,
                "source_sha256": hashlib.sha256(block.encode()).hexdigest(),
            }
        )
    return station, dict(groups), ref


def cleanchar(x):
    return x.tobytes().split(b"\0", 1)[0].strip().decode("ascii", "replace")


def ctemp(s):
    return (-1 if s[0] == "1" else 1) * int(s[1:]) / 10


def metar(d):
    base = f"{d:%Y%m%d}_1200.gz"
    url = f"{SOURCE}/{d:%Y/%m/%d}/point/metar/netcdf/{base}"
    path = CACHE / "weather" / base
    ref = get(url, path)
    with netcdf_file(io.BytesIO(gzip.decompress(path.read_bytes())), mmap=False) as f:
        vs = f.variables
        result = defaultdict(list)
        for i, station in enumerate(vs["stationName"][:]):
            st = cleanchar(station)
            if st[1:] not in LOW.values() or not st.startswith("K"):
                continue
            raw = cleanchar(vs["rawMETAR"][i])
            typ = cleanchar(vs["reportType"][i])
            obs, rec = [int(vs[k][i]) for k in ("timeObs", "timeReceived")]
            if not 0 < obs < 4e9 or not 0 < rec < 4e9:
                continue
            observed = datetime.fromtimestamp(obs, UTC)
            climate = timezone(timedelta(hours=-5))
            if (
                observed.date() != d
                or not (11, 45) <= (observed.hour, observed.minute) <= (12, 10)
                or not 0 <= rec - obs <= 1200
            ):
                continue
            if not (
                (observed - timedelta(hours=6)).astimezone(climate).date()
                == d
                == observed.astimezone(climate).date()
            ):
                continue
            parts = raw.split(" RMK ")
            if (
                len(parts) != 2
                or typ != "METAR"
                or bool(vs["correction"][i])
                or " COR " in (" " + raw + " ")
                or not re.search(
                    r"\b" + st + r" " + observed.strftime("%d%H%M") + r"Z\b", parts[0]
                )
            ):
                continue
            minimum = re.findall(r"(?:^|\s)2([01]\d{3})(?=\s|$)", parts[1])
            spot = re.findall(r"(?:^|\s)T([01]\d{3})[01]\d{3}(?=\s|$)", parts[1])
            if len(minimum) != 1 or len(spot) != 1:
                continue
            lo, temp = ctemp(minimum[0]), ctemp(spot[0])
            if lo > temp:
                continue
            k = float(vs["minTemp6Hour"][i])
            if 140 < k < 360 and abs((k - 273.15) - lo) > 0.15:
                continue
            result[st[1:]].append(
                {
                    "observed": obs,
                    "received": rec,
                    "raw": raw,
                    "min_F": round(lo * 1.8 + 32, 3),
                    "spot_F": round(temp * 1.8 + 32, 3),
                    "madis_encoded_K": round(k, 3) if 140 < k < 360 else None,
                }
            )
    return str(d), dict(result), ref


def run():
    assert (OUT / "owned-inventory.json.gz").exists(), "Inventory first"
    weather = {}
    refs = {}
    with ThreadPoolExecutor(3) as pool:
        for station, groups, ref in pool.map(cli, sorted(set(SERIES.values()))):
            refs[ref["file"]] = ref
            for s, st in HIGH.items():
                if st != station:
                    continue
                for d in days():
                    rows = groups.get(str(d), [])
                    potential = sorted(
                        (r for r in rows if r["initial_afternoon"]),
                        key=lambda r: (r["issue"], r["product"]),
                    )
                    r = (
                        potential[0]
                        if potential
                        and len(
                            {
                                a["maximum"]
                                for a in potential
                                if a["issue"] == potential[0]["issue"]
                            }
                        )
                        == 1
                        else None
                    )
                    finals = sorted(
                        (r for r in rows if r["final_report"]), key=lambda r: r["issue"]
                    )
                    weather[event(s, d)] = {
                        "kind": "B1",
                        "station": "K" + st,
                        "products": rows,
                        "obs": r,
                        "decision": r["issue"] + 300 if r else None,
                        "first_final_cli": finals[0] if finals else None,
                        "final_cli": finals[-1] if finals else None,
                    }
            for s, st in LOW.items():
                if st == station:
                    for d in days():
                        finals = sorted(
                            (r for r in groups.get(str(d), []) if r["final_report"]),
                            key=lambda r: r["issue"],
                        )
                        weather[event(s, d)] = {
                            "kind": "B2",
                            "station": "K" + st,
                            "first_final_cli": finals[0] if finals else None,
                            "final_cli": finals[-1] if finals else None,
                        }
        for ds, groups, ref in pool.map(metar, days()):
            d = date.fromisoformat(ds)
            refs[ref["file"]] = ref
            for s, st in LOW.items():
                records = sorted(
                    groups.get(st, []),
                    key=lambda r: (r["received"], r["observed"], r["raw"]),
                )
                r = (
                    records[0]
                    if records
                    and len(
                        {
                            x["raw"]
                            for x in records
                            if x["received"] == records[0]["received"]
                        }
                    )
                    == 1
                    else None
                )
                weather[event(s, d)].update(
                    obs=r,
                    decision=math.ceil((r["received"] + 300) / 60) * 60 if r else None,
                    records=records,
                )
    dump(OUT / "weather-inputs.json.gz", weather)
    dump(OUT / "weather-sources.json", refs)
    for k in ["B1", "B2"]:
        print(
            k,
            sum(v["kind"] == k for v in weather.values()),
            sum(bool(v["obs"]) for v in weather.values() if v["kind"] == k),
        )


if __name__ == "__main__":
    run()
