"""September-only fitting and a fixed October executable-price comparison."""

import csv
import json
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta, timezone
from statistics import mean

import numpy as np

from research.api_cost import timestamp
from research.forecast_band import FILES, NY, read_source

from .common import OUT, RAW, write


def inputs():
    forecast, climate = (read_source(None, f) for f in FILES)
    candidates = defaultdict(list)
    actual = defaultdict(list)
    station = defaultdict(list)
    for row in forecast:
        d = date.fromisoformat(row["valid_local_date"])
        if not date(2026, 9, 1) <= d <= date(2026, 10, 31):
            continue
        noon = datetime.combine(d, time(12), NY).timestamp()
        issued = max(
            timestamp(row[k]) for k in ("archive_utc", "snapshot_utc", "wmo_issue_utc")
        )
        if noon - 86400 <= issued <= noon - 300:
            candidates[str(d)].append((issued, int(row["forecast_daytime_high_f"])))
    for row in climate:
        d = row["climate_date"]
        val = row["reported_high_f"]
        issue = timestamp(row["report_issue_utc"])
        if (
            "2026-09-01" <= d <= "2026-10-31"
            and val.lstrip("-").isdigit()
            and datetime.fromtimestamp(issue, timezone(timedelta(hours=-5))).date()
            > date.fromisoformat(d)
        ):
            actual[d].append((issue, int(val)))
    for row in csv.DictReader((RAW / "nyc-asos.csv").read_text().splitlines()):
        when = datetime.fromisoformat(row["valid"]).replace(tzinfo=UTC)
        local = when.astimezone(NY)
        if (
            when.hour >= 5
            and local.hour * 60 + local.minute <= 11 * 60 + 45
            and row["tmpf"] != "M"
        ):
            station[str(local.date())].append((when.timestamp(), float(row["tmpf"])))
    result = []
    for sr in json.loads((OUT / "weather-satellite.json").read_text()):
        d = sr["day"]
        if "cloud" not in sr or not candidates[d] or not station[d] or not actual[d]:
            continue
        last = max(t for t, _ in candidates[d])
        v = {v for t, v in candidates[d] if t == last}
        assert len(v) == 1
        issue, y = min(actual[d])
        result.append(
            {
                "day": d,
                "forecast": v.pop(),
                "latest_forecast_utc": last,
                "high": max(t for _, t in station[d]),
                "obs_n": len(station[d]),
                "cloud": sr["cloud"],
                "target": y,
                "target_published": issue,
            }
        )
    return result


def design(rows, cloud):
    return np.array(
        [[1, r["high"] - r["forecast"]] + ([r["cloud"]] if cloud else []) for r in rows]
    )


def fit(rows, cloud):
    return np.linalg.lstsq(
        design(rows, cloud), [r["target"] - r["forecast"] for r in rows], rcond=None
    )[0]


def pred(r, coef, cloud):
    return r["forecast"] + float((design([r], cloud) @ coef).item())


def experiment():
    obs = inputs()
    # Use only reports known before the first October decision.
    cutoff = datetime(2026, 10, 1, 12, tzinfo=NY).timestamp()
    train = [
        r for r in obs if r["day"] < "2026-10-01" and r["target_published"] < cutoff
    ]
    test = [r for r in obs if r["day"] >= "2026-10-01"]
    quote = {r["day"]: r for r in json.loads((OUT / "weather-market.json").read_text())}
    fits = {}
    result = {}
    for name, cloud in [("control", False), ("candidate", True)]:
        coef = fit(train, cloud)
        err = np.array(
            [
                r["target"] - pred(r, fit(train[:i] + train[i + 1 :], cloud), cloud)
                for i, r in enumerate(train)
            ]
        )
        fits[name] = {
            "coefficients": coef.tolist(),
            "training_errors": err.tolist(),
            "training_days": [r["day"] for r in train],
        }
        for r in test:
            row = result.setdefault(r["day"], r.copy())
            point = pred(r, coef, cloud)
            row[name] = {"expected": max(r["high"], point)}
            q = quote.get(r["day"])
            if not q:
                row["market_state"] = "no original band"
                continue
            draws = np.maximum(np.floor(r["high"] + 0.5), np.floor(point + err + 0.5))
            outside = float(np.mean((draws < q["low"]) | (draws > q["high"])))
            row[name]["outside"] = outside
            if "cost" not in q:
                row["market_state"] = q["skip"]
                continue
            row["market_state"] = "priced"
            arm = row[name]
            arm["buy"] = outside * 100 >= q["cost"] + 5
            arm["fill"] = bool(arm["buy"] and q["fill"])
            arm["net"] = q["net"] if arm["fill"] else 0
    write("weather-fits.json", fits)
    write("weather-comparison.json", list(result.values()))
    for name in fits:
        a = [r[name] for r in result.values() if r["market_state"] == "priced"]
        print(
            name,
            "training",
            len(train),
            "test",
            len(test),
            "mae",
            mean(abs(r[name]["expected"] - r["target"]) for r in result.values()),
            "priced",
            len(a),
            "orders",
            sum(x["buy"] for x in a),
            "fills",
            sum(x["fill"] for x in a),
            "net",
            sum(x["net"] for x in a),
        )
    return list(result.values())


if __name__ == "__main__":
    experiment()
