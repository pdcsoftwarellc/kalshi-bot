"""Morning Central Park forecast, compared with an unfiltered NO on the same band."""

import json
import re
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from paper.candidate_trials import book_batch, day, miss, submit, usable
from paper.trader import stamp
from paper.vocabulary import pages
from research.api_cost import save
from research.forecast_band import STANDARD, morning, vintages
from research.november_rule_trials import rounded_fee
from research.public_signal_replay import cents

IEM = "https://mesonet.agron.iastate.edu/api/1"
DAY = timedelta(days=1)


def matrix(text):
    """The UTC 00 column is the local evening daytime maximum in the NYC PFM."""
    if "Central Park-New York NY" not in text:
        return {}
    section = text.split("Central Park-New York NY", 1)[1].split("$$", 1)[0]
    rows = section.splitlines()
    dates = next((line for line in rows if line.startswith("Date ")), "")
    first = re.search(r"\d\d/\d\d/\d\d", dates)
    local = next((line for line in rows if re.match(r"E[DS]T 3hrly", line)), "")
    utc = next((line for line in rows if line.startswith("UTC 3hrly")), "")
    bounds = next((line for line in rows if re.match(r"(?:Max/Min|Min/Max)", line)), "")
    if not first or not local or not utc or not bounds:
        return {}
    local_day = datetime.strptime(first[0], "%m/%d/%y").date()
    hours = list(re.finditer(r"\b\d\d\b", local))
    utc_hours = {m.end(): int(m[0]) for m in re.finditer(r"\b\d\d\b", utc)}
    values = {m.end(): int(m[0]) for m in re.finditer(r"-?\d+", bounds)}
    highs = {}
    previous = -1
    for hour in hours:
        h = int(hour[0])
        if h < previous:
            local_day += DAY
        previous = h
        if utc_hours.get(hour.end()) == 0 and hour.end() in values:
            highs[str(local_day)] = values[hour.end()]
    return highs


def climate(text):
    found = re.search(r"THE CENTRAL PARK NY CLIMATE SUMMARY FOR ([A-Z]+ \d{1,2} \d{4})", text)
    high = re.search(r"^\s*MAXIMUM\s+(-?\d+)\b", text, re.MULTILINE)
    if found and high:
        return datetime.strptime(found[1], "%B %d %Y").date(), int(high[1])


class Forecast:
    def __init__(self, api, client, directory):
        self.api, self.client = api, client
        self.file = Path(directory) / "forecast-inputs.json"
        self.history = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.next_refresh = 0
        self.prepared = None

    def collect(self, pil, d, current):
        key = f"{pil}-{d}"
        cache = self.history.setdefault(key, {"products": {}})
        if cache.get("complete") and cache.get("wmo_verified"):
            return
        response = self.client.get(IEM + "/nws/afos/list.json", params={"pil": pil, "date": str(d)})
        response.raise_for_status()
        for item in response.json()["data"]:
            ident = item["product_id"]
            previous = cache["products"].get(ident, {})
            if "issue" in previous:
                continue
            issued = datetime.strptime(ident[:12], "%Y%m%d%H%M").replace(tzinfo=UTC).timestamp()
            raw = self.client.get(item["text_link"])
            raw.raise_for_status()
            match = re.search(r"^[A-Z]{4}\d{2} KOKX (\d{2})(\d{2})(\d{2})", raw.text, re.MULTILINE)
            if not match:
                raise ValueError("Missing WMO issuance time for " + ident)
            base = datetime.fromtimestamp(issued, UTC)
            # Product IDs use archive time. The WMO day can cross midnight or month end.
            number, hour, minute = map(int, match.groups())
            civil = next(base + delta * DAY for delta in (0, -1, 1) if (base + delta * DAY).day == number)
            wmo = civil.replace(hour=hour, minute=minute, second=0).timestamp()
            available = max(issued, wmo, stamp(item["entered"]))
            if pil == "PFMOKX":
                values = matrix(raw.text)
            else:
                cli = climate(raw.text)
                values = (
                    {str(cli[0]): cli[1]}
                    if cli and datetime.fromtimestamp(issued, STANDARD).date() > cli[0]
                    else {}
                )
            cache["products"][ident] = {
                "at": available,
                "issue": wmo,
                "received": previous.get("received", time.time()),
                "values": values,
            }
        cache["complete"] = d < current
        cache["wmo_verified"] = True
        save(self.file, self.history)

    def refresh(self, state, now):
        current = datetime.fromtimestamp(now, UTC).date()
        if "seed" not in self.history:
            chosen, cli = vintages(self.client)
            seed = {}
            # Only old dates for calibration. Venue P&L never enters these inputs.
            for d, (when, point, _) in chosen.items():
                if d >= date(2026, 7, 1) and d in cli:
                    seed[str(d)] = [when, point, sorted(cli[d])]
            self.history["seed"] = seed
            save(self.file, self.history)
        last_seed = date(2026, 11, 2)
        # Backfill the November gap once. Only the two recent UTC dates need routine reads.
        start = max(last_seed, current - timedelta(days=100))
        for offset in range((current - start).days + 1):
            d = start + offset * DAY
            for pil in ("PFMOKX", "CLINYC"):
                self.collect(pil, d, current)
        state["feed"] = {
            "source": "IEM PFMOKX / CLINYC",
            "checked": time.time(),
            "utc_days": (current - start).days + 1,
        }
        self.next_refresh = time.time() + 120

    def values(self, d, at):
        seed = self.history["seed"]
        forecasts, clis = {}, {}
        for k, (t, p, cli) in seed.items():
            forecasts[k] = [(t, p, "seed")]
            clis[k] = [(u, v) for u, v in cli if u <= at - 300]
        for key, entry in self.history.items():
            if key == "seed":
                continue
            for ident, obj in entry["products"].items():
                for k, v in obj["values"].items():
                    target = date.fromisoformat(k)
                    if key.startswith("PFM"):
                        t = obj["at"]
                        if morning(target) - 86400 <= t <= morning(target) - 300:
                            if target == d and obj["received"] > at - 300:
                                continue
                            forecasts.setdefault(k, []).append((t, v, ident))
                    elif obj["at"] <= at - 300 and obj["received"] <= at - 300:
                        clis.setdefault(k, []).append((obj["at"], v))

        def latest(rows):
            if not rows:
                return
            t = max(r[0] for r in rows)
            matches = [r for r in rows if r[0] == t]
            if len({r[1] for r in matches}) == 1:
                return matches[-1]

        errors = []
        for k in sorted(clis, reverse=True):
            if k >= str(d):
                continue
            f, c = latest(forecasts.get(k, [])), latest(clis[k])
            if f and c:
                errors.append(c[1] - f[1])
            if len(errors) == 90:
                break
        return latest(forecasts.get(str(d), [])), errors

    def prepare(self, d, at):
        forecast, errors = self.values(d, at)
        result = {
            "day": str(d),
            "at": at,
            "eligible": False,
            "control": False,
            "candidate": False,
            "side": "no",
            "status": "done",
        }
        if not forecast or len(errors) < 60:
            return dict(result, reason="missing timely forecast or calibration", errors=len(errors))
        point = forecast[1]
        event = f"KXHIGHNY-{d:%y%b%d}".upper()
        markets = [
            m
            for m in pages(self.api, "/markets", "markets", event_ticker=event, limit=100)
            if m["event_ticker"] == event
            and m["strike_type"] == "between"
            and m["floor_strike"] <= point <= m["cap_strike"]
            and m["cap_strike"] - m["floor_strike"] == 1
            and stamp(m["open_time"]) <= at < stamp(m["close_time"])
        ]
        result.update(forecast=point, source=forecast[2], errors=len(errors))
        if len(markets) != 1:
            return dict(result, reason="no unique listed band")
        m = markets[0]
        return dict(
            result,
            ticker=m["ticker"],
            eligible=True,
            close=stamp(m["close_time"]),
            outside=sum(not m["floor_strike"] <= point + e <= m["cap_strike"] for e in errors),
        )

    def step(self, state, now):
        d = day(now)
        at = morning(d)
        events = state["events"]
        previous = state.get("last_weather_day")
        if previous and previous != str(d):
            missed = date.fromisoformat(previous) + DAY
            while missed < d:
                events.setdefault(
                    str(missed),
                    {
                        "day": str(missed),
                        "eligible": False,
                        "status": "done",
                        "reason": "worker offline at decision",
                    },
                )
                missed += DAY
        state["last_weather_day"] = str(d)
        if str(d) not in events and now > at + 5:
            events[str(d)] = {
                "day": str(d),
                "status": "done",
                "eligible": False,
                "reason": "decision not observed",
            }
        if at - 90 <= now < at and (not self.prepared or self.prepared["day"] != str(d)):
            self.prepared = self.prepare(d, at)
        if str(d) not in events and at <= now <= at + 5:
            r = (
                dict(self.prepared)
                if self.prepared and self.prepared["day"] == str(d)
                else {"day": str(d), "eligible": False, "status": "done", "reason": "preparation missed"}
            )
            if r.get("eligible"):
                ticker = r["ticker"]
                bars = self.api.get(
                    f"/series/KXHIGHNY/markets/{ticker}/candlesticks",
                    start_ts=at - 60,
                    end_ts=at,
                    period_interval=1,
                )["candlesticks"]
                exact = [b for b in bars if b["end_period_ts"] == at]
                if not exact and time.time() < at + 3:
                    return  # Retry a candle that is still being published inside the decision window.
                q = book_batch(self.api, [ticker], "no").get(ticker)
                b, a = (cents(exact[0], k) if exact else None for k in ("yes_bid", "yes_ask"))
                quote_source = "candle"
                if not usable({"bid": b, "ask": a}) and usable(q):
                    b = round(100 - q["ask"], 4)
                    a = round(100 - q["bid"], 4)
                    quote_source = "book"
                r.update(yes_bid=b, yes_ask=a, book=q, quote_source=quote_source)
                if not usable({"bid": b, "ask": a}):
                    miss(r, "missing decision-minute spread")
                else:
                    cap = round(100 - b, 4)
                    gate = 100 * r["outside"] >= (cap + rounded_fee(cap) + 5) * r["errors"]
                    r.update(candidate=gate, control=True)
                    placed = time.time()
                    if not usable(q) or q["ask_size"] < 1 or q["ask"] > cap or placed > at + 5:
                        miss(r, "missing fresh depth at decision cap")
                    else:
                        submit(r, cap, gate, placed, min(at + 60, r["close"]))
            events[str(d)] = r
        if now >= self.next_refresh and not at - 100 <= now <= at + 65:
            self.refresh(state, now)
