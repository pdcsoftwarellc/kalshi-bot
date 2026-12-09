"""Public GET cache for the five-rule exploratory study."""

import gzip
import hashlib
import json
import subprocess
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/five-rule-review"
OUT = ROOT / "research/results/five-rule-review"
EXCHANGE = "https://external-api.kalshi.com/trade-api/v2"
NBA = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
WBB = NBA.replace("/nba/", "/womens-college-basketball/")


def get(url, **params):
    if params:
        url += "?" + urlencode(params)
    key = hashlib.sha256(url.encode()).hexdigest()
    path = RAW / (key + ".json.gz")
    if path.exists():
        with gzip.open(path, "rt") as f:
            return json.load(f)
    urls = [url]
    if "api.elections.kalshi.com" in url:
        urls.append(url.replace("api.elections.kalshi.com", "external-api.kalshi.com"))
        if "?" in url:
            urls.extend(
                [
                    u.split("?")[0]
                    + "?"
                    + urlencode(sorted(parse_qsl(u.split("?")[1])))
                    for u in urls.copy()
                ]
            )
    for attempt_url in dict.fromkeys(urls):
        try:
            reply = subprocess.check_output(
                [
                    "curl",
                    "-fsSL",
                    "--retry",
                    "2",
                    "--retry-delay",
                    "1",
                    "--max-time",
                    "25",
                    attempt_url,
                ]
            )
            break
        except subprocess.CalledProcessError as exc:
            failure = exc
    else:
        raise failure
    data = json.loads(reply)
    RAW.mkdir(exist_ok=True, parents=True)
    path.write_bytes(gzip.compress(reply, mtime=0))
    return data


def write(name, data):
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / name).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
