"""Forward paper trial for exact phrases from an issuer's previous earnings call."""
import csv
from collections import defaultdict
from datetime import date, datetime
from io import StringIO
from math import isfinite
from statistics import fmean
from zoneinfo import ZoneInfo

import httpx

FRED_CLOSES = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500"
EASTERN = ZoneInfo("America/New_York")
FEE_CENTS = 1                     # Same conservative allowance per one-contract fill as the replay.


def phrase(text):
    return " ".join((text or "").casefold().split())


def market_regime(csv_text, now):
    """Rebuild the last confirmed five-close streak from completed S&P 500 sessions."""
    today = datetime.fromtimestamp(now, EASTERN).date()
    values = []
    dates = []
    for row in csv.DictReader(StringIO(csv_text)):
        day = date.fromisoformat(row["observation_date"])
        if day >= today or row["SP500"] in ("", "."):
            continue
        close = float(row["SP500"])
        if not isfinite(close) or close <= 0 or (dates and day <= dates[-1]):
            raise ValueError("invalid index history")
        if dates and (day - dates[-1]).days > 5:
            # An extended gap breaks continuity. Rebuild the averages from here.
            values.clear()
            dates.clear()
        values.append(close)
        dates.append(day)
    as_of = dates[-1].isoformat() if dates else None
    if len(values) >= 204 and (today - dates[-1]).days <= 4:
        run = 0
        for i in range(len(values)-1, 198, -1):
            average = fmean(values[i-199:i+1])
            direction = int(values[i] > average) - int(values[i] < average)
            run = run + direction if run * direction > 0 else direction
            if abs(run) == 5:
                return {"regime": "bear" if run < 0 else "clear", "as_of": as_of}
    return {"regime": "unknown", "as_of": as_of}


def fetch_closes():
    response = httpx.get(FRED_CLOSES, timeout=5, follow_redirects=True)
    response.raise_for_status()
    return response.text


def previous_call(api, event, now):
    """Find the latest earlier dated call for this exact series across both market archives."""
    series, current_day = event.split("-")
    current_day = datetime.strptime(current_day, "%y%b%d").date()
    markets = {}
    for path in ("/historical/markets", "/markets"):
        cursor = ""
        while True:
            page = api.get(path, series_ticker=series, limit=1000, cursor=cursor)
            for row in page["markets"]:
                past_event = row["event_ticker"]
                if past_event.partition("-")[0] != series or past_event == event:
                    continue
                try:
                    day = datetime.strptime(past_event.partition("-")[2], "%y%b%d").date()
                except ValueError:
                    continue  # Some archived event tickers contain only a month.
                if day < current_day:
                    markets[row["ticker"]] = (day, row)
            cursor = page.get("cursor")
            if not cursor:
                break
    if not markets:
        return None, {}
    last_day = max(day for day, _ in markets.values())
    terms = defaultdict(list)
    prior_event = None
    for day, row in markets.values():
        if day != last_day:
            continue
        prior_event = row["event_ticker"]
        side = row.get("result")
        settled = row.get("settlement_ts")
        value = row.get("settlement_value_dollars")
        eligible = (row.get("status") in ("finalized", "settled") and side in ("yes", "no")
                    and settled and datetime.fromisoformat(settled.replace("Z", "+00:00")).timestamp() < now
                    and value is not None and float(value) == int(side == "yes"))
        terms[phrase(row.get("yes_sub_title"))].append(side if eligible else None)
    return prior_event, {term: results[0] for term, results in terms.items()
                         if term and len(results) == 1 and results[0]}


class EarningsTrial:
    def __init__(self, api):
        self.api = api
        self.history = {}
        self.last_check = 0
        self.guard = {"regime": "unknown", "as_of": None}

    def match(self, event, term, now):
        if not term:
            return {"status": "missing phrase"}
        if event not in self.history or self.history[event][0] <= now:
            try:
                prior, terms = previous_call(self.api, event, now)
                self.history[event] = (now + 6*3600, prior, terms)
            except (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError):
                self.history[event] = (now + 900, None, None)
        _, prior, terms = self.history[event]
        if terms is None:
            return {"status": "history unavailable"}
        side = terms.get(term)
        return {"phrase": term, "prior": prior, "side": side, "status": "matched" if side else "no prior match"}

    def regime(self, now):
        today = datetime.fromtimestamp(now, EASTERN).date()
        checked_day = datetime.fromtimestamp(self.last_check, EASTERN).date()
        if today != checked_day or now-self.last_check >= 3600:
            try:
                self.guard = market_regime(fetch_closes(), now)
            except (csv.Error, httpx.HTTPError, KeyError, ValueError, TypeError):
                self.guard = {"regime": "unknown", "as_of": None}
            self.last_check = now
        return self.guard


def trial_summary(orders):
    """One contract per selected word, including zero P&L for an expired bid. Count calls separately."""
    pairs = defaultdict(dict)
    for order in orders:
        if order["rule"] in ("mention_no", "mention_mirror"):
            pairs[order["ticker"]][order["side"]] = order
    decisions = defaultdict(list)
    for pair in pairs.values():
        signal = pair.get("no", {}).get("earnings_repeat")
        if signal:
            decisions[signal["status"]].append((signal, pair))
    result = {}
    for status, records in decisions.items():
        calls = {pair["no"]["event"] for _, pair in records}
        row = dict(quoted=len(records), calls=len(calls), finished=0, fills=0,
                   repeat_cents=0., yes_cents=0., no_cents=0.)
        for signal, pair in records:
            if (not signal.get("side") or len(pair) != 2
                    or any(o["status"] not in ("settled", "expired") for o in pair.values())):
                continue
            row["finished"] += 1
            nets = {side: o["net"] + o.get("maker_fee_cents", 0) - FEE_CENTS
                    if o["status"] == "settled" else 0. for side, o in pair.items()}
            row["fills"] += pair[signal["side"]]["status"] == "settled"
            row["repeat_cents"] += nets[signal["side"]]
            row["yes_cents"] += nets["yes"]
            row["no_cents"] += nets["no"]
        result[status] = row
    return result
