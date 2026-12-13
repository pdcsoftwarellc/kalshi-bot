"""Monthly multi-city rain threshold ladder (KXRAIN*M) paper worker.

Paper-only (no live order submission). Tracks Kalshi's 0%-maker-fee monthly
cumulative precipitation threshold markets (`fee_type="quadratic"`,
`fee_multiplier=1`) across 10 core cities and 3 shadow cities.

2026 tape-audited backtest (frozen before outcomes, SHA-256 60ce5c1f):
  - All 10 core cities: 244 eligible, 216 resting NO fills, +$10.77 (+9.68% ROI)
    vs matched resting YES control -$18.10 (-17.90% ROI); Taker NO +6.97% vs
    Taker YES -22.14%.
  - Dev (+9.48%) vs Untouched Validation (+9.79%); 5 Geo-Dev cities (+12.75%)
    vs 5 Geo-OOS cities (+7.29%); survives +2c slippage (+5.58%) and best-month
    removal (+4.47%). Month-clustered 95% CI [-10.62%, +28.31%] (K=12 months,
    P(>0)=82.7%) -> paper-only until >= 6 forward months & >= 100 core fills.
  - Full-month GTC strictly dominated 24h-14d resting caps under exact Manski
    bounds (late-month >14d fills won 11/12 = 91.7%, +48.65% ROI).

Frozen paper rule:
  - Evaluate once per market at `entry_ts = open_time + 72h` (10-min grace).
  - Read live direct orderbook (`/markets/{ticker}/orderbook`); require
    0 < yes_bid < yes_ask < 100, spread <= 10c, and yes_mid in [15c, 85c].
  - Rest 1-contract paper `rainm_no` at `no_bid = 100 - yes_ask` (full-month
    GTC) plus matched `rainm_yes_control` at `yes_bid`.
  - Flag mid-month late-added strikes (`days_to_close < 20`), log non-blocking
    7-day 3-model Open-Meteo precipitation + IEM NWS CLI MTD telemetry, and
    record 24h/72h post-fill mid markouts.

  .venv/bin/python -m paper.rain_monthly run --hours inf
  .venv/bin/python -m paper.rain_monthly report
  .venv/bin/python -m paper.rain_monthly next
"""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import statistics
import sys
import time
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paper import rain, rules
from paper.ledger import ledger_writer
from paper.trader import Api, OUT, stamp

FILE = "rain_monthly.json"
CORE_SERIES = (
    "KXRAINNYCM", "KXRAINLAXM", "KXRAINSEAM", "KXRAINSFOM", "KXRAINHOUM",
    "KXRAINMIAM", "KXRAINCHIM", "KXRAINDALM", "KXRAINDENM", "KXRAINAUSM",
)
SHADOW_SERIES = (
    "KXRAINPHXM", "KXRAINLVM", "KXRAINNAPAM",
)
ALL_SERIES = CORE_SERIES + SHADOW_SERIES
CORE_SET = frozenset(CORE_SERIES)

# (iem_station, lat, lon, tz_name)
STATIONS = {
    "KXRAINNYCM":  ("KNYC", 40.7789, -73.9692, "America/New_York"),
    "KXRAINLAXM":  ("KLAX", 33.9425, -118.4081, "America/Los_Angeles"),
    "KXRAINSEAM":  ("KSEA", 47.4502, -122.3088, "America/Los_Angeles"),
    "KXRAINSFOM":  ("KSFO", 37.6188, -122.3754, "America/Los_Angeles"),
    "KXRAINHOUM":  ("KHOU", 29.6454, -95.2789, "America/Chicago"),
    "KXRAINMIAM":  ("KMIA", 25.7959, -80.2870, "America/New_York"),
    "KXRAINCHIM":  ("KORD", 41.9742, -87.9073, "America/Chicago"),
    "KXRAINDALM":  ("KDFW", 32.8998, -97.0403, "America/Chicago"),
    "KXRAINDENM":  ("KDEN", 39.8561, -104.6737, "America/Denver"),
    "KXRAINAUSM":  ("KAUS", 30.1975, -97.6664, "America/Chicago"),
    "KXRAINPHXM":  ("KPHX", 33.4373, -112.0078, "America/Phoenix"),
    "KXRAINLVM":   ("KLAS", 36.0840, -115.1537, "America/Los_Angeles"),
    "KXRAINNAPAM": ("KAPC", 38.2132, -122.2807, "America/Los_Angeles"),
}

OPEN_DELAY_S = 72 * 3600       # frozen causal decision clock: open_time + 72h
ENTRY_GRACE = 600              # accept entry within [open+72h, open+72h+10m]
LATE_ADDED_DAYS = 20.0         # flag strikes added mid-month (<20d left at entry)
LATENCY_S = 2                  # 2s posting delay before counting paper trade-through
FILL_POLL = 3600               # hourly trade-through poll while open
SETTLE_POLL = 3600             # hourly settlement poll after close_time
DISCOVERY_POLL = 1800          # refresh open KXRAIN*M listings every 30 min
MARKOUT_24H = 24 * 3600
MARKOUT_72H = 72 * 3600
DISPLAY_TZ = ZoneInfo("America/Chicago")

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
IEM_CLI_URL = "https://mesonet.agron.iastate.edu/json/cli.py"
NWP_MODELS = ("gfs_global", "ecmwf_ifs025", "gem_global")
MONTH_MAP = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def series_of(ticker):
    return ticker.split("-", 1)[0].upper()


def tier_of(series_ticker):
    return "core" if series_ticker.upper() in CORE_SET else "shadow"


def parse_strike(market):
    fs = market.get("floor_strike")
    if fs is not None:
        try:
            return float(fs)
        except (TypeError, ValueError):
            pass
    try:
        return float(market["ticker"].rsplit("-", 1)[-1])
    except (KeyError, ValueError):
        return None


def parse_target_ym(event_ticker):
    m = re.search(r"-(\d{2})([A-Z]{3})$", event_ticker or "")
    if not m:
        return None
    month = MONTH_MAP.get(m.group(2))
    return (2000 + int(m.group(1)), month) if month else None


def fill_delay_bucket(delay_h):
    if delay_h <= 24.0:
        return "<=24h"
    if delay_h <= 72.0:
        return "24h-72h"
    if delay_h <= 168.0:
        return "72h-7d"
    if delay_h <= 336.0:
        return "7d-14d"
    return ">14d"


def _parse_cli_precip(val):
    if val is None or val in ("T", "M", ""):
        return 0.0
    try:
        return max(0.0, float(val))
    except (TypeError, ValueError):
        return 0.0


def _parse_product_utc_ts(prod):
    if not prod or len(prod) < 12:
        return None
    try:
        return int(datetime.strptime(prod[:12], "%Y%m%d%H%M").replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        return None


def parse_nwp_7d_inches(payload, now_ts):
    """Sum next 7 days of 3-model Open-Meteo precipitation into inches per model."""
    daily = (payload or {}).get("daily") or {}
    times = daily.get("time") or []
    if not times:
        return None
    models_in = {}
    for m in NWP_MODELS:
        arr = daily.get(f"precipitation_sum_{m}") or daily.get("precipitation_sum") or []
        vals = [float(v) for v in arr[:7] if v is not None]
        if len(vals) >= 5:
            models_in[m] = round(sum(vals) / 25.4, 3)
    if not models_in:
        return None
    vals = list(models_in.values())
    return dict(
        fetched_at=now_ts,
        window_days=times[:7],
        models_in=models_in,
        nwp_7d_mean_in=round(sum(vals) / len(vals), 3),
        nwp_7d_med_in=round(float(statistics.median(vals)), 3),
    )


def parse_iem_mtd_inches(payload, target_ym, now_ts):
    """Sum official NWS CLI daily precipitation strictly issued before `now_ts`."""
    if not target_ym:
        return None
    yr, mo = target_ym
    total = 0.0
    days = 0
    for row in (payload or {}).get("results") or []:
        try:
            d = date.fromisoformat(row["valid"])
        except (KeyError, TypeError, ValueError):
            continue
        if d.year != yr or d.month != mo:
            continue
        pub_ts = _parse_product_utc_ts(row.get("product"))
        if pub_ts is not None and pub_ts < now_ts:
            total += _parse_cli_precip(row.get("precip"))
            days += 1
    return dict(mtd_obs_in=round(total, 3), mtd_obs_days=days)


def fetch_monthly_forecast(series_ticker, event_ticker, now_ts, client=None):
    """Fetch live 7-day 3-model Open-Meteo precip + causal IEM CLI MTD precip (telemetry only)."""
    info = STATIONS.get(series_ticker.upper())
    if not info:
        return None
    stn, lat, lon, tz_name = info
    target_ym = parse_target_ym(event_ticker)
    out = {}

    def _get(url, params):
        if client is not None:
            r = client.get(url, params=params)
            r.raise_for_status()
            return r.json()
        with httpx.Client(timeout=8.0) as c:
            r = c.get(url, params=params)
            r.raise_for_status()
            return r.json()

    try:
        om_payload = _get(
            OPEN_METEO_URL,
            dict(
                latitude=lat,
                longitude=lon,
                daily="precipitation_sum",
                models=",".join(NWP_MODELS),
                timezone=tz_name,
                forecast_days=7,
            ),
        )
        nwp = parse_nwp_7d_inches(om_payload, now_ts)
        if nwp:
            out.update(nwp)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass

    if target_ym:
        try:
            cli_payload = _get(IEM_CLI_URL, dict(station=stn, year=target_ym[0]))
            mtd = parse_iem_mtd_inches(cli_payload, target_ym, now_ts)
            if mtd:
                out.update(mtd)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            pass

    return out or None


def assign_event_rank_buckets(orders):
    """Update `n_elig_in_event` and `elig_rank_bucket` for all orders sharing an event."""
    by_ev = defaultdict(list)
    for o in orders:
        if o["rule"] == "rainm_no" and o.get("floor_strike") is not None:
            by_ev[o["event"]].append(o)
    for ev, grp in by_ev.items():
        strikes = sorted({o["floor_strike"] for o in grp})
        n = len(strikes)
        rank_map = {}
        if n == 1:
            rank_map[strikes[0]] = "singleton"
        else:
            rank_map[strikes[0]] = "lowest"
            rank_map[strikes[-1]] = "highest"
            for s in strikes[1:-1]:
                rank_map[s] = "middle"
        for o in orders:
            if o["event"] == ev and o.get("floor_strike") in rank_map:
                o["n_elig_in_event"] = n
                o["elig_rank_bucket"] = rank_map[o["floor_strike"]]


class MonthlyRainTrader:
    def __init__(self, api, out=OUT, clock=time.time, forecast_fn=fetch_monthly_forecast, series=ALL_SERIES):
        self.api = api
        self.out = Path(out)
        self.clock = clock
        self.forecast_fn = forecast_fn
        self.series = tuple(series)
        self.out.mkdir(parents=True, exist_ok=True)
        self.file = self.out / FILE
        if self.file.exists():
            self.state = json.loads(self.file.read_text())
        else:
            self.state = dict(started=clock(), handled=[], skipped={}, orders=[])
        self.state.setdefault("handled", [])
        self.state.setdefault("skipped", {})
        self.state.setdefault("orders", [])
        self.handled = set(self.state["handled"])
        self.markets_cache = []
        self.last_discovery = 0.0

    def save(self):
        self.state["handled"] = sorted(self.handled)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, sort_keys=True))
        tmp.replace(self.file)

    def fetch_open_markets(self, now, force=False):
        if not force and self.markets_cache and now - self.last_discovery < DISCOVERY_POLL:
            return self.markets_cache
        rows = []
        for ser in self.series:
            cursor = ""
            while True:
                params = dict(series_ticker=ser, status="open", limit=1000)
                if cursor:
                    params["cursor"] = cursor
                page = self.api.get("/markets", **params)
                for m in page.get("markets") or []:
                    m["_series"] = ser
                    rows.append(m)
                cursor = page.get("cursor") or ""
                if not cursor:
                    break
        self.markets_cache = rows
        self.last_discovery = now
        return rows

    def fetch_trades(self, ticker, since, until):
        rows, cursor = [], ""
        while True:
            params = dict(ticker=ticker, min_ts=int(since), max_ts=int(until) + 1, limit=1000)
            if cursor:
                params["cursor"] = cursor
            page = self.api.get("/markets/trades", **params)
            batch = page.get("trades") or []
            rows.extend(batch)
            cursor = page.get("cursor") or ""
            if not cursor or not batch:
                break
        return rows

    def fetch_market(self, ticker):
        try:
            return self.api.get(f"/markets/{ticker}")["market"]
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            return self.api.get(f"/historical/markets/{ticker}")["market"]

    def safe_forecast(self, ser, event_ticker, now):
        if not self.forecast_fn:
            return None
        try:
            return self.forecast_fn(ser, event_ticker, now)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError):
            return None

    def evaluate_due_markets(self, now):
        markets = self.fetch_open_markets(now)
        changed = False
        fc_cache = {}

        for m in sorted(markets, key=lambda row: row["ticker"]):
            ticker = m["ticker"]
            if ticker in self.handled:
                continue
            if not m.get("open_time") or not m.get("close_time"):
                continue
            open_ts = stamp(m["open_time"])
            close_ts = stamp(m["close_time"])
            entry_ts = open_ts + OPEN_DELAY_S
            if now < entry_ts:
                continue

            ser = m.get("_series") or series_of(ticker)
            tier = tier_of(ser)
            days_to_close = round((close_ts - entry_ts) / 86400.0, 2)
            is_late_added = days_to_close < LATE_ADDED_DAYS

            if now > entry_ts + ENTRY_GRACE or close_ts <= entry_ts:
                self.handled.add(ticker)
                self.state["skipped"][ticker] = dict(
                    series=ser, event=m["event_ticker"], tier=tier,
                    reason="missed_window", open_ts=open_ts, entry_ts=entry_ts,
                    seen_at=now, close_ts=close_ts, days_to_close=days_to_close,
                    is_late_added=is_late_added,
                )
                changed = True
                continue

            top = rules.top(self.api.get(f"/markets/{ticker}/orderbook"))
            q = rain.qualify_book(top)
            self.handled.add(ticker)
            if not q:
                self.state["skipped"][ticker] = dict(
                    series=ser, event=m["event_ticker"], tier=tier,
                    reason="unqualified_book", open_ts=open_ts, entry_ts=entry_ts,
                    seen_at=now, close_ts=close_ts, days_to_close=days_to_close,
                    is_late_added=is_late_added,
                    yes_bid=(top.get("yes") or {}).get("bid"),
                    yes_ask=(top.get("yes") or {}).get("ask"),
                )
                changed = True
                continue

            ev = m["event_ticker"]
            ym = parse_target_ym(ev)
            target_month = f"{ym[0]:04d}-{ym[1]:02d}" if ym else datetime.fromtimestamp(close_ts, timezone.utc).strftime("%Y-%m")
            floor_strike = parse_strike(m)

            if (ser, ev) not in fc_cache:
                fc_cache[(ser, ev)] = self.safe_forecast(ser, ev, now)
            fc = fc_cache[(ser, ev)]

            common = dict(
                series=ser,
                event=ev,
                target_month=target_month,
                ticker=ticker,
                tier=tier,
                floor_strike=floor_strike,
                open_ts=open_ts,
                entry_ts=entry_ts,
                placed=now,
                close_ts=close_ts,
                days_to_close=days_to_close,
                is_late_added=is_late_added,
                checked=now,
                settle_checked=0.0,
                status="open",
                fill_model="strict_whole_lot_gtc",
                yes_bid=q["yes_bid"],
                yes_ask=q["yes_ask"],
                yes_mid=q["yes_mid"],
                spread=q["spread"],
                no_bid=q["no_bid"],
                no_ask=q["no_ask"],
                yes_bid_size=q["yes_bid_size"],
                yes_ask_size=q["yes_ask_size"],
                no_bid_size=q["no_bid_size"],
                no_ask_size=q["no_ask_size"],
            )
            if fc is not None:
                common["forecast"] = fc

            no_order = dict(
                common,
                id=len(self.state["orders"]) + 1,
                rule="rainm_no",
                side="no",
                price=q["no_bid"],
                taker_ask=q["no_ask"],
                taker_fee=rain.taker_fee_cents(q["no_ask"]),
            )
            yes_ctrl = dict(
                common,
                id=len(self.state["orders"]) + 2,
                rule="rainm_yes_control",
                side="yes",
                price=q["yes_bid"],
                taker_ask=q["yes_ask"],
                taker_fee=rain.taker_fee_cents(q["yes_ask"]),
            )
            self.state["orders"].extend((no_order, yes_ctrl))
            assign_event_rank_buckets(self.state["orders"])

            late_tag = " [LATE-ADDED]" if is_late_added else ""
            fc_tag = (f" | nwp7d={fc['nwp_7d_mean_in']:.2f}in mtd={fc.get('mtd_obs_in', 0.0):.2f}in"
                      if fc and fc.get("nwp_7d_mean_in") is not None else "")
            print(
                f"{datetime.now(timezone.utc):%H:%M:%S} PAPER {ticker} ({tier}{late_tag}) "
                f"NO@{q['no_bid']}c / YES_ctrl@{q['yes_bid']}c (mid={q['yes_mid']:.1f}c sp={q['spread']}c){fc_tag}",
                flush=True,
            )
            changed = True

        return changed

    def _record_markouts(self, o, now, book_cache):
        """Record passive 24h and 72h post-fill mid markouts while market remains open."""
        filled_at = o.get("filled_at")
        if filled_at is None or now >= o["close_ts"]:
            return False
        changed = False
        for horizon_s, key in ((MARKOUT_24H, "post_fill_mid_24h"), (MARKOUT_72H, "post_fill_mid_72h")):
            if key in o or now < filled_at + horizon_s:
                continue
            ticker = o["ticker"]
            if ticker not in book_cache:
                try:
                    book_cache[ticker] = rules.top(self.api.get(f"/markets/{ticker}/orderbook"))
                except (httpx.HTTPError, KeyError, ValueError, RuntimeError):
                    book_cache[ticker] = None
            top = book_cache[ticker]
            if not top:
                continue
            yb = (top.get("yes") or {}).get("bid")
            ya = (top.get("yes") or {}).get("ask")
            if yb is not None and ya is not None:
                yes_mid = (yb + ya) / 2.0
                side_mid = (100.0 - yes_mid) if o["side"] == "no" else yes_mid
                o[key] = round(side_mid - o["price"], 2)
                changed = True
        return changed

    def poll_fills_and_settlements(self, now):
        changed = False
        trades_by_ticker = {}
        market_by_ticker = {}
        book_cache = {}

        for o in self.state["orders"]:
            if o["status"] == "settled":
                continue
            ticker = o["ticker"]

            # 1. Poll paper trade-through fills while open (and final pass after close)
            need_final_tape = now >= o["close_ts"] + 60 and not o.get("tape_finalized")
            if o["status"] == "open" and (need_final_tape or now - o.get("checked", 0) >= FILL_POLL):
                if ticker not in trades_by_ticker:
                    trades_by_ticker[ticker] = self.fetch_trades(ticker, o["placed"] + LATENCY_S, o["close_ts"])
                res = rain.strict_through(
                    trades_by_ticker[ticker], o["side"], o["price"], o["placed"] + LATENCY_S, o["close_ts"]
                )
                o["checked"] = now
                o["size_through"] = res["size_through"]
                o["size_at"] = res["size_at"]
                if res["filled_at"] is not None:
                    delay_h = round((res["filled_at"] - o["placed"]) / 3600.0, 2)
                    o["status"] = "filled"
                    o["filled_at"] = res["filled_at"]
                    o["fill_delay_h"] = delay_h
                    o["fill_delay_bucket"] = fill_delay_bucket(delay_h)
                    print(
                        f"{datetime.now(timezone.utc):%H:%M:%S} PAPER FILL {o['rule']} {ticker} @ {o['price']}c "
                        f"(delay={delay_h:.1f}h [{o['fill_delay_bucket']}], thru={res['size_through']})",
                        flush=True,
                    )
                if need_final_tape:
                    o["tape_finalized"] = True
                changed = True

            # 2. Record 24h / 72h post-fill markouts while still open
            if o["status"] == "filled":
                if self._record_markouts(o, now, book_cache):
                    changed = True

            # 3. Poll settlement after market closes (Wait for final tape first!)
            if now >= o["close_ts"] + 120 and now - o.get("settle_checked", 0) >= SETTLE_POLL:
                if ticker not in market_by_ticker:
                    market_by_ticker[ticker] = self.fetch_market(ticker)
                m = market_by_ticker[ticker]
                o["settle_checked"] = now
                val = m.get("settlement_value_dollars")
                if val is not None and m.get("settlement_ts"):
                    yes_pay = float(val)
                    pay = (1.0 - yes_pay) if o["side"] == "no" else yes_pay
                    o["payout"] = pay
                    o["settled_at"] = stamp(m["settlement_ts"])
                    if o["status"] == "filled":
                        o["net"] = round(100.0 * pay - o["price"], 4)  # 0% maker fee
                        o["net_s1"] = round(100.0 * pay - min(99.0, o["price"] + 1.0), 4)
                    else:
                        o["net"] = 0.0
                        o["net_s1"] = 0.0
                    o["taker_net"] = round(100.0 * pay - o["taker_ask"] - o["taker_fee"], 4)
                    o["status"] = "settled"
                    changed = True
        return changed

    def step(self, now=None):
        now = self.clock() if now is None else now
        c1 = self.evaluate_due_markets(now)
        c2 = self.poll_fills_and_settlements(now)
        if c1 or c2:
            self.save()
        return c1 or c2


def next_schedule(api=None, series=ALL_SERIES):
    api = api or Api()
    now = time.time()
    out = []
    for ser in series:
        cursor = ""
        rows = []
        while True:
            params = dict(series_ticker=ser, status="open", limit=1000)
            if cursor:
                params["cursor"] = cursor
            page = api.get("/markets", **params)
            rows.extend(page.get("markets") or [])
            cursor = page.get("cursor") or ""
            if not cursor:
                break
        by_ev = defaultdict(list)
        for m in rows:
            by_ev[m["event_ticker"]].append(m)
        for ev, grp in sorted(by_ev.items()):
            ot = min(stamp(m["open_time"]) for m in grp if m.get("open_time"))
            ct = max(stamp(m["close_time"]) for m in grp if m.get("close_time"))
            et = ot + OPEN_DELAY_S
            status = "upcoming" if et > now else ("in_window" if now <= et + ENTRY_GRACE else "past_entry")
            out.append(dict(
                series=ser,
                tier=tier_of(ser),
                event=ev,
                markets=len(grp),
                entry_ts=et,
                close_ts=ct,
                status=status,
            ))
    out.sort(key=lambda r: (r["entry_ts"], r["event"]))
    return out


def gate_status(orders):
    """Evaluate pre-registered 6-month / 100-fill promotion & kill gates on core tier."""
    core_no = [o for o in orders if o["tier"] == "core" and o["rule"] == "rainm_no" and o["status"] == "settled"]
    core_yes = [o for o in orders if o["tier"] == "core" and o["rule"] == "rainm_yes_control" and o["status"] == "settled"]
    months = sorted({o["target_month"] for o in core_no if o.get("target_month")})
    no_fills = [o for o in core_no if o.get("filled_at") is not None]
    yes_fills = [o for o in core_yes if o.get("filled_at") is not None]

    no_spent = sum(o["price"] for o in no_fills) / 100.0
    no_net = sum(o["net"] for o in no_fills) / 100.0
    no_roi = (100.0 * no_net / no_spent) if no_spent > 0 else 0.0
    no_s1_spent = sum(min(99.0, o["price"] + 1.0) for o in no_fills) / 100.0
    no_s1_net = sum(o.get("net_s1", o["net"] - 1.0) for o in no_fills) / 100.0
    no_s1_roi = (100.0 * no_s1_net / no_s1_spent) if no_s1_spent > 0 else 0.0

    yes_spent = sum(o["price"] for o in yes_fills) / 100.0
    yes_net = sum(o["net"] for o in yes_fills) / 100.0
    yes_roi = (100.0 * yes_net / yes_spent) if yes_spent > 0 else 0.0
    spread_pp = no_roi - yes_roi

    n_mo, n_fills = len(months), len(no_fills)
    if n_mo >= 6 and n_fills >= 100:
        if no_roi >= 5.0 and no_s1_roi > 0.0 and spread_pp >= 15.0:
            decision = "PROMOTE_ELIGIBLE"
        else:
            decision = "KILL"
    elif n_mo >= 4 and n_fills >= 70 and (no_roi <= -5.0 or spread_pp <= 0.0):
        decision = "EARLY_KILL"
    else:
        decision = "COLLECTING"

    return dict(
        decision=decision,
        settled_months=n_mo,
        core_fills=n_fills,
        no_roi=round(no_roi, 2),
        no_s1_roi=round(no_s1_roi, 2),
        yes_roi=round(yes_roi, 2),
        spread_pp=round(spread_pp, 2),
    )


def report(directory=OUT):
    path = Path(directory) / FILE
    if not path.exists():
        print(f"No monthly rain ledger yet at {path}")
        return
    state = json.loads(path.read_text())
    orders = state.get("orders", [])
    skipped = state.get("skipped", {})
    print(f"KXRAIN*M paper ledger: {len(orders)} orders ({len(skipped)} skipped markets)")

    for tier in ("core", "shadow"):
        print(f"\n=== Tier: {tier} ===")
        for rule in ("rainm_no", "rainm_yes_control"):
            grp = [o for o in orders if o["tier"] == tier and o["rule"] == rule]
            settled = [o for o in grp if o["status"] == "settled"]
            fills = [o for o in settled if o.get("filled_at") is not None]
            spent = sum(o["price"] for o in fills) / 100.0
            net = sum(o["net"] for o in fills) / 100.0
            roi = (100.0 * net / spent) if spent > 0 else 0.0
            plus1 = sum(o.get("net_s1", o["net"] - 1.0) for o in fills) / 100.0
            t_spent = sum(o["taker_ask"] + o["taker_fee"] for o in settled) / 100.0
            t_net = sum(o["taker_net"] for o in settled) / 100.0
            t_roi = (100.0 * t_net / t_spent) if t_spent > 0 else 0.0
            print(
                f"  {rule:18s} | total={len(grp):3d} settled={len(settled):3d} | "
                f"Rest: {len(fills):3d} fills ${spent:6.2f} net=${net:+6.2f} ({roi:+6.2f}%, +1c=${plus1:+6.2f}) | "
                f"Taker: ${t_spent:6.2f} net=${t_net:+6.2f} ({t_roi:+6.2f}%)"
            )

    # Late-added strike diagnostic
    no_settled = [o for o in orders if o["rule"] == "rainm_no" and o["status"] == "settled" and o.get("filled_at") is not None]
    if no_settled:
        print("\n=== Initial vs Late-Added Strikes (settled rainm_no fills) ===")
        for lbl, flag in (("Initial (>=20d left)", False), ("Late-added (<20d)", True)):
            sub = [o for o in no_settled if bool(o.get("is_late_added")) == flag]
            if not sub:
                continue
            sp = sum(o["price"] for o in sub) / 100.0
            nt = sum(o["net"] for o in sub) / 100.0
            print(f"  {lbl:22s} | {len(sub):3d} fills ${sp:6.2f} net=${nt:+6.2f} ({100.0 * nt / sp if sp else 0.0:+6.2f}%)")

    g = gate_status(orders)
    print(
        f"\n=== Pre-Registered Gate ({g['decision']}) ===\n"
        f"  Core progress: {g['settled_months']}/6 months, {g['core_fills']}/100 fills | "
        f"NO ROI={g['no_roi']:+.2f}% (+1c={g['no_s1_roi']:+.2f}%) vs YES={g['yes_roi']:+.2f}% (spread={g['spread_pp']:+.2f} pp)"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("run", "report", "next"))
    parser.add_argument("--hours", type=float, default=24)
    parser.add_argument("--every", type=int, default=300, help="seconds between passes (default 300s)")
    parser.add_argument("--dir", default=str(OUT), help="where rain_monthly.json is kept")
    args = parser.parse_args()

    if args.command == "report":
        report(args.dir)
        return
    if args.command == "next":
        for row in next_schedule():
            et = datetime.fromtimestamp(row["entry_ts"], timezone.utc)
            ct = datetime.fromtimestamp(row["close_ts"], timezone.utc)
            print(
                f"{row['event']} ({row['tier']}) [{row['status']}] mkts={row['markets']} | "
                f"entry={et.astimezone(DISPLAY_TZ):%Y-%m-%d %I:%M %p %Z} | "
                f"close={ct.astimezone(DISPLAY_TZ):%Y-%m-%d %I:%M %p %Z}"
            )
        return

    with ledger_writer(Path(args.dir) / FILE):
        print(
            f"PAPER (rainm_no + rainm_yes_control, {len(CORE_SERIES)} core + {len(SHADOW_SERIES)} shadow monthly rain series): "
            "full-month GTC, strict trade-through fills, zero live orders",
            flush=True,
        )
        trader = MonthlyRainTrader(Api(), args.dir)
        stop = time.time() + args.hours * 3600
        passes = 0
        while time.time() < stop:
            began = time.time()
            try:
                trader.step()
                passes += 1
                if passes == 1 or passes % 12 == 0:
                    n_open = sum(1 for o in trader.state["orders"] if o["status"] == "open")
                    print(
                        f"{datetime.now(timezone.utc):%H:%M:%S} pass {passes}: orders={len(trader.state['orders'])} "
                        f"({n_open} open), skipped={len(trader.state['skipped'])}",
                        flush=True,
                    )
            except (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError) as exc:
                print(f"{datetime.now(timezone.utc):%H:%M:%S} pass skipped ({type(exc).__name__}: {exc})", flush=True)
            time.sleep(max(1.0, began + args.every - time.time()))


if __name__ == "__main__":
    main()
