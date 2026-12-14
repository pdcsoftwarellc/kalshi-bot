"""Daily multi-city rain (KXRAIN) resting NO strategy: simulated, or real with `--live`.

In Kalshi's daily KXRAIN markets, YES resolves only when the official NWS airport
point-gauge records >= 0.01 inches of measurable rain (Trace resolves NO).
Consumer weather apps report metro-area probability of precipitation (including
trace), which systematically overprices YES on uncertain rain days.

Backtest & out-of-sample replication (2026):
  - Discovery (MIA + DEN, Jul-Dec): Resting NO +22.38% ROI (121 fills, 95% CI [+4.8%, +40.6%]).
  - 100% OOS replication (13 untouched KXRAIN cities + Q1-Q2 KXRAINNYC):
    Resting NO +13.75% ROI (219 tape-verified fills, 95% CI [+3.4%, +24.6%], P>0 = 99.4%),
    Taker NO +8.79% vs Taker YES -21.13%. Zero maker fee (fee_type="quadratic").

Frozen rule (evaluated once per city-day at `close_time - 18h`, ~5:00 AM CST / 6:00 AM EST):
  - Read the live direct orderbook (`/markets/{ticker}/orderbook`).
  - Require a two-sided book with 0 < yes_bid < yes_ask < 100, spread <= 10c,
    and yes_mid in [15c, 85c].
  - `rain_no`: rest a post-only NO bid at `no_bid = 100 - yes_ask` until market close.
  - `rain_yes_control`: matched paper-only YES bid at `yes_bid` (never sent live).

Paper resting fills require >= 1.0 cumulative non-block opposite-aggressor contracts
printing strictly below our limit price after a 2-second posting delay and before close.
Both the 15 backtested Day-1 cities (`tier="validated"`) and newer KXRAIN cities
(`tier="shadow"`) are tracked on paper; `--live` only ever sends `rain_no` on
`validated` cities, respects `data/paper/STOP`, `--max-exposure`, and `--max-loss`.

  .venv/bin/python -m paper.rain run --hours inf
  .venv/bin/python -m paper.rain run --hours inf --live --contracts 1 --max-exposure 15 --max-loss 10
  .venv/bin/python -m paper.rain report
  .venv/bin/python -m paper.rain next
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path
import statistics
import sys
import time
import uuid
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paper import rules
from paper.broker import Broker, BrokerError, OrderRejected
from paper.ledger import ledger_writer
from paper.trader import Api, OUT, stamp

SERIES = "KXRAIN"
FILE = "rain.json"
VALIDATED_CITIES = frozenset({
    "ATL", "AUS", "BOS", "CHI", "DAL", "DC", "DEN", "HOU",
    "LAX", "LV", "MIA", "MIN", "NOLA", "NYC", "SEA",
})
LEAD_SECONDS = 18 * 3600       # frozen causal decision clock: close_time - 18h (~5 AM CST / 6 AM EST)
ENTRY_GRACE = 600              # accept entry within [close-18h, close-18h+10m] if restarting
MAX_SPREAD = 10                # maximum yes_ask - yes_bid in cents
YES_MID_BAND = (15.0, 85.0)    # inclusive YES midpoint band in cents
LATENCY_S = 2                  # 2s posting delay before counting paper trade-through
FILL_POLL = 1800               # check paper trade-through every 30 min while open
SETTLE_POLL = 900              # check settlement every 15 min after close_time
DISCOVERY_POLL = 900           # refresh open KXRAIN listings every 15 min
LOSS_TZ = ZoneInfo("America/Chicago")
TERMINAL_ORDER = {"executed", "canceled", "cancelled"}
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_MODELS = ("ncep_nbm_conus", "gfs_hrrr", "ecmwf_ifs025", "gem_seamless", "icon_seamless")
HRRR_DRY_MM = 0.254            # 0.01 inches measurable threshold for HRRR dry conviction sizing
STATIONS = {
    "ATL": (33.6407, -84.4277), "AUS": (30.1945, -97.6699), "BOS": (42.3656, -71.0096),
    "CHI": (41.7868, -87.7522), "DAL": (32.8998, -97.0403), "DC":  (38.8512, -77.0402),
    "DEN": (39.8561, -104.6737), "HOU": (29.6454, -95.2789), "LAX": (33.9416, -118.4085),
    "LV":  (36.0840, -115.1537), "MIA": (25.7959, -80.2870), "MIN": (44.8848, -93.2223),
    "NOLA": (29.9934, -90.2580), "NYC": (40.7789, -73.9692), "SEA": (47.4502, -122.3088),
    "ABQ": (35.0402, -106.6090), "CLE": (41.4117, -81.8498), "CLL": (30.5886, -96.3638),
    "CMH": (39.9980, -82.8919), "DET": (42.2124, -83.3534), "DTW": (42.2124, -83.3534),
    "EWR": (40.6895, -74.1745), "IND": (39.7173, -86.2944), "LEX": (38.0365, -84.6059),
    "MKE": (42.9472, -87.8966), "OKC": (35.3931, -97.6007), "ORL": (28.4312, -81.3081),
    "PHIL": (39.8744, -75.2424), "PHX": (33.4373, -112.0078), "PIT": (40.4915, -80.2329),
    "PVD": (41.7240, -71.4282), "SAN": (32.7338, -117.1933), "SATX": (29.5337, -98.4698),
    "SDF": (38.1741, -85.7365), "SFO": (37.6213, -122.3790), "SGF": (37.2457, -93.3886),
    "STL": (38.7487, -90.3700), "TAM": (27.9755, -82.5332), "TPA": (27.9755, -82.5332),
    "TTN": (40.2767, -74.8135), "WPB": (26.6832, -80.0956),
}


def parse_forecast_window(payload, close_ts, fetched_at=None):
    """Sum hourly 5-model precipitation (mm) over exact 24h NWS CLI day [close_ts-24h, close_ts)."""
    hourly = (payload or {}).get("hourly") or {}
    times = hourly.get("time") or []
    end_dt = datetime.fromtimestamp(close_ts, timezone.utc).replace(minute=0, second=0, microsecond=0)
    start_dt = end_dt - timedelta(hours=24)
    start_s = start_dt.strftime("%Y-%m-%dT%H:%M")
    end_s = end_dt.strftime("%Y-%m-%dT%H:%M")
    idxs = [i for i, t in enumerate(times) if start_s <= t < end_s]
    if len(idxs) < 20:
        return None
    models_mm = {}
    for m in FORECAST_MODELS:
        arr = hourly.get(f"precipitation_{m}") or []
        vals = [arr[i] for i in idxs if i < len(arr) and arr[i] is not None]
        if len(vals) >= 20:
            models_mm[m] = round(float(sum(vals)), 3)
    if not models_mm:
        return None
    vals = list(models_mm.values())
    med_mm = round(float(statistics.median(vals)), 3)
    return dict(
        fetched_at=fetched_at,
        window_utc=[start_s, end_s],
        models_mm=models_mm,
        hrrr_mm=models_mm.get("gfs_hrrr"),
        nbm_mm=models_mm.get("ncep_nbm_conus"),
        med_mm=med_mm,
        n_wet_025=sum(1 for v in vals if v >= 0.254),
        n_wet_100=sum(1 for v in vals if v >= 1.0),
    )


def fetch_open_meteo_forecast(city, close_ts, now=None, client=None):
    """Fetch live 5-model Open-Meteo airport precipitation forecast for observation logging."""
    coords = STATIONS.get(city)
    if not coords:
        return None
    lat, lon = coords
    params = dict(
        latitude=lat,
        longitude=lon,
        hourly="precipitation",
        models=",".join(FORECAST_MODELS),
        timezone="UTC",
        past_days=1,
        forecast_days=2,
    )
    if client is not None:
        resp = client.get(OPEN_METEO_URL, params=params)
        resp.raise_for_status()
        payload = resp.json()
    else:
        with httpx.Client(timeout=5.0) as c:
            resp = c.get(OPEN_METEO_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
    return parse_forecast_window(payload, close_ts, fetched_at=now)


def city_of(ticker):
    return ticker.rsplit("-", 1)[-1].upper()


def tier_of(ticker):
    return "validated" if city_of(ticker) in VALIDATED_CITIES else "shadow"


def taker_fee_cents(price_cents):
    """Kalshi standard quadratic taker fee (multiplier 1, direct-member $0.0001 ceiling) in cents."""
    p = Decimal(str(price_cents)) / 100
    fee_dollars = (p + Decimal("0.07") * p * (1 - p)).quantize(Decimal("0.0001"), rounding=ROUND_CEILING) - p
    return float(fee_dollars * 100)


def qualify_book(top):
    """Validate direct orderbook snapshot and return normalized quote metrics, or None."""
    yes = (top or {}).get("yes") or {}
    no = (top or {}).get("no") or {}
    yb, ya = yes.get("bid"), yes.get("ask")
    nb, na = no.get("bid"), no.get("ask")
    if yb is None or ya is None or nb is None or na is None:
        return None
    if not (0 < yb < ya < 100):
        return None
    spread = ya - yb
    if spread > MAX_SPREAD:
        return None
    yes_mid = (yb + ya) / 2.0
    if not (YES_MID_BAND[0] <= yes_mid <= YES_MID_BAND[1]):
        return None
    return dict(
        yes_bid=yb,
        yes_ask=ya,
        yes_mid=yes_mid,
        spread=spread,
        yes_bid_size=float(yes.get("bid_size") or 0.0),
        yes_ask_size=float(yes.get("ask_size") or 0.0),
        no_bid=nb,
        no_ask=na,
        no_bid_size=float(no.get("bid_size") or 0.0),
        no_ask_size=float(no.get("ask_size") or 0.0),
    )


def strict_through(trades, side, limit, after, until):
    """Audit strict whole-lot non-block opposite-aggressor prints strictly below `limit`.

    Returns dict(filled_at, size_through, size_at, latest).
    """
    opp = "yes" if side == "no" else "no"
    price_key = f"{side}_price_dollars"
    out = dict(filled_at=None, size_through=0.0, size_at=0.0, latest=after)
    for t in sorted(trades, key=lambda row: row["created_time"]):
        when = stamp(t["created_time"])
        if when <= after or when >= until:
            continue
        out["latest"] = max(out["latest"], when)
        if t.get("is_block_trade"):
            continue
        aggressor = t.get("taker_outcome_side") or t.get("taker_side")
        if aggressor != opp:
            continue
        px = round(100 * float(t[price_key]), 6)
        qty = float(t.get("count_fp") or t.get("count") or 0.0)
        if px < limit:
            out["size_through"] += qty
            if out["filled_at"] is None and out["size_through"] >= 1.0 - 1e-9:
                out["filled_at"] = when
        elif px == limit:
            out["size_at"] += qty
    out["size_through"] = round(out["size_through"], 4)
    out["size_at"] = round(out["size_at"], 4)
    return out


class RainTrader:
    def __init__(self, api, out=OUT, broker=None, clock=time.time, forecast_fn=fetch_open_meteo_forecast, dry_contracts=None):
        self.api = api
        self.out = Path(out)
        self.broker = broker
        self.clock = clock
        self.forecast_fn = forecast_fn
        self.dry_contracts = dry_contracts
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
        rows, cursor = [], ""
        while True:
            params = dict(series_ticker=SERIES, status="open", limit=1000)
            if cursor:
                params["cursor"] = cursor
            page = self.api.get("/markets", **params)
            rows.extend(page.get("markets") or [])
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

    def live_exposure(self):
        total = 0.0
        for o in self.state["orders"]:
            live = o.get("live")
            if not live or o["status"] == "settled":
                continue
            status = live.get("exchange_status")
            if status in ("canceled", "cancelled") and not (live.get("filled") or 0):
                continue
            if live.get("unconfirmed") or status not in TERMINAL_ORDER:
                total += live.get("count", 0) * o["price"] / 100.0
            else:
                total += float(live.get("cost") or 0.0) + float(live.get("fees") or 0.0)
        return total

    def live_loss_today(self, now):
        today = datetime.fromtimestamp(now, LOSS_TZ).date().isoformat()
        loss = 0.0
        for o in self.state["orders"]:
            live = o.get("live")
            if not live or o["status"] != "settled" or live.get("pnl") is None:
                continue
            settled_at = o.get("settled_at") or now
            if datetime.fromtimestamp(settled_at, LOSS_TZ).date().isoformat() == today:
                loss += max(0.0, -float(live["pnl"]))
        return loss

    def live_count(self, o):
        if not self.broker:
            return 0
        base = self.broker.contracts
        if self.dry_contracts is not None:
            hrrr = (o.get("forecast") or {}).get("hrrr_mm")
            if hrrr is not None and hrrr < HRRR_DRY_MM:
                return self.dry_contracts
        return base

    def can_send_live(self, o, now):
        if not self.broker:
            return False, "paper"
        if o["rule"] != "rain_no" or o["tier"] != "validated":
            return False, "not_live_eligible"
        if (self.out / "STOP").exists():
            return False, "stop_file"
        count = self.live_count(o)
        if count <= 0:
            return False, "zero_size"
        reserve = count * o["price"] / 100.0
        if self.live_exposure() + reserve > self.broker.max_exposure + 1e-9:
            return False, "max_exposure"
        if self.live_loss_today(now) >= self.broker.max_loss:
            return False, "max_loss"
        return True, None

    def safe_forecast(self, city, close_ts, now):
        if not self.forecast_fn:
            return None
        try:
            return self.forecast_fn(city, close_ts, now)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError):
            return None

    def send_live(self, o, now):
        ok, reason = self.can_send_live(o, now)
        if not ok:
            if self.broker and o["rule"] == "rain_no" and o["tier"] == "validated":
                o["live_skip"] = reason
            return
        count = self.live_count(o)
        cid = f"rain-{o['ticker'].lower()}-{uuid.uuid4().hex[:8]}"
        try:
            resp = self.broker.buy(o["ticker"], "no", o["price"], count, rest=True, post_only=True, client_order_id=cid)
            oid = (resp.get("order") or resp).get("order_id")
            live = dict(order_id=oid, client_order_id=cid, count=count, filled=0.0, cost=0.0, fees=0.0,
                        exchange_status="resting", placed_at=now)
            if oid:
                try:
                    live["queue_first"] = self.broker.queue(oid)
                except (BrokerError, httpx.HTTPError, KeyError, ValueError) as exc:
                    live["queue_error"] = str(exc)[:200]
            o["live"] = live
            q_info = f"q={live.get('queue_first')}" if "queue_error" not in live else f"q_err={live['queue_error']}"
            print(f"{datetime.now(timezone.utc):%H:%M:%S} LIVE rain_no {o['ticker']} {count}ct @ {o['price']}c "
                  f"(id={oid}, {q_info})", flush=True)
        except OrderRejected as exc:
            o["live_error"] = str(exc)[:200]
            print(f"{datetime.now(timezone.utc):%H:%M:%S} LIVE rejected {o['ticker']}: {o['live_error']}", flush=True)
        except BrokerError as exc:
            o["live"] = dict(client_order_id=cid, count=count, filled=0.0, cost=0.0, fees=0.0,
                             unconfirmed=True, error=str(exc)[:200], placed_at=now)
            print(f"{datetime.now(timezone.utc):%H:%M:%S} LIVE unconfirmed {o['ticker']}: {exc}", flush=True)

    def evaluate_due_markets(self, now):
        markets = self.fetch_open_markets(now)
        changed = False
        for m in sorted(markets, key=lambda row: row["ticker"]):
            ticker = m["ticker"]
            if ticker in self.handled:
                continue
            close_ts = stamp(m["close_time"])
            entry_ts = close_ts - LEAD_SECONDS
            if now < entry_ts:
                continue
            if now > entry_ts + ENTRY_GRACE:
                self.handled.add(ticker)
                self.state["skipped"][ticker] = dict(
                    event=m["event_ticker"], city=city_of(ticker), tier=tier_of(ticker),
                    reason="missed_window", entry_ts=entry_ts, seen_at=now, close_ts=close_ts,
                )
                changed = True
                continue
            # Inside [close_time - 18h, close_time - 18h + 10m]: read live direct orderbook!
            top = rules.top(self.api.get(f"/markets/{ticker}/orderbook"))
            q = qualify_book(top)
            self.handled.add(ticker)
            if not q:
                self.state["skipped"][ticker] = dict(
                    event=m["event_ticker"], city=city_of(ticker), tier=tier_of(ticker),
                    reason="unqualified_book", entry_ts=entry_ts, seen_at=now, close_ts=close_ts,
                    yes_bid=(top.get("yes") or {}).get("bid"), yes_ask=(top.get("yes") or {}).get("ask"),
                )
                changed = True
                continue
            city = city_of(ticker)
            tier = tier_of(ticker)
            common = dict(
                event=m["event_ticker"],
                ticker=ticker,
                city=city,
                tier=tier,
                exchange_index=m.get("exchange_index"),
                entry_ts=entry_ts,
                placed=now,
                close_ts=close_ts,
                checked=now,
                settle_checked=0.0,
                status="open",
                fill_model="strict_whole_lot",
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
            no_order = dict(
                common,
                id=len(self.state["orders"]) + 1,
                rule="rain_no",
                side="no",
                price=q["no_bid"],
                taker_ask=q["no_ask"],
                taker_fee=taker_fee_cents(q["no_ask"]),
            )
            yes_ctrl = dict(
                common,
                id=len(self.state["orders"]) + 2,
                rule="rain_yes_control",
                side="yes",
                price=q["yes_bid"],
                taker_ask=q["yes_ask"],
                taker_fee=taker_fee_cents(q["yes_ask"]),
            )
            fc = self.safe_forecast(city, close_ts, now)
            if fc is not None:
                no_order["forecast"] = fc
                yes_ctrl["forecast"] = fc
            self.state["orders"].extend((no_order, yes_ctrl))
            self.send_live(no_order, now)
            fc_tag = (f" | hrrr={fc['hrrr_mm']:.2f}mm wet={fc['n_wet_025']}/{len(fc['models_mm'])}"
                      if fc and fc.get("hrrr_mm") is not None else "")
            print(f"{datetime.now(timezone.utc):%H:%M:%S} ORDER {ticker} ({tier}) "
                  f"NO@{q['no_bid']}c / YES_ctrl@{q['yes_bid']}c (mid={q['yes_mid']:.1f}c sp={q['spread']}c){fc_tag}", flush=True)
            changed = True
        return changed

    def poll_fills_and_settlements(self, now):
        changed = False
        trades_by_ticker = {}
        market_by_ticker = {}

        for o in self.state["orders"]:
            if o["status"] == "settled":
                continue
            ticker = o["ticker"]
            # 1. Poll live exchange status if a real order exists
            live = o.get("live")
            if self.broker and live and (live.get("unconfirmed") or live.get("exchange_status") not in TERMINAL_ORDER):
                try:
                    if live.get("unconfirmed") and not live.get("order_id"):
                        found = self.broker.find_order(ticker, live["client_order_id"])
                        if found:
                            live["order_id"] = found["order_id"]
                            live.pop("unconfirmed", None)
                    if live.get("order_id"):
                        info = self.broker.order(live["order_id"])
                        live.update(
                            exchange_status=info["status"],
                            filled=info["filled"],
                            cost=info["cost"],
                            fees=info["fees"],
                        )
                        changed = True
                except (BrokerError, httpx.HTTPError):
                    pass

            # 2. Poll paper trade-through fills while open (and final pass after close!)
            need_final_tape = now >= o["close_ts"] + 60 and not o.get("tape_finalized")
            if o["status"] == "open" and (need_final_tape or now - o.get("checked", 0) >= FILL_POLL):
                if ticker not in trades_by_ticker:
                    trades_by_ticker[ticker] = self.fetch_trades(ticker, o["placed"] + LATENCY_S, o["close_ts"])
                res = strict_through(trades_by_ticker[ticker], o["side"], o["price"], o["placed"] + LATENCY_S, o["close_ts"])
                o["checked"] = now
                o["size_through"] = res["size_through"]
                o["size_at"] = res["size_at"]
                if res["filled_at"] is not None:
                    o["status"] = "filled"
                    o["filled_at"] = res["filled_at"]
                    print(f"{datetime.now(timezone.utc):%H:%M:%S} PAPER FILL {o['rule']} {ticker} @ {o['price']}c "
                          f"(thru={res['size_through']})", flush=True)
                if need_final_tape:
                    o["tape_finalized"] = True
                changed = True

            # 3. Poll settlement after market closes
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
                        o["net"] = round(100.0 * pay - o["price"], 4)  # 0% maker fee on KXRAIN
                    else:
                        o["net"] = 0.0
                    o["taker_net"] = round(100.0 * pay - o["taker_ask"] - o["taker_fee"], 4)
                    if live:
                        # Final live reconciliation before grading
                        if self.broker and live.get("order_id") and live.get("exchange_status") not in TERMINAL_ORDER:
                            try:
                                info = self.broker.order(live["order_id"])
                                live.update(exchange_status=info["status"], filled=info["filled"],
                                            cost=info["cost"], fees=info["fees"])
                            except (BrokerError, httpx.HTTPError):
                                pass
                        filled = float(live.get("filled") or 0.0)
                        live["pnl"] = round(filled * pay - float(live.get("cost") or 0.0) - float(live.get("fees") or 0.0), 4)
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


def next_schedule(api=None):
    api = api or Api()
    rows, cursor = [], ""
    while True:
        params = dict(series_ticker=SERIES, status="open", limit=1000)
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
    now = time.time()
    out = []
    for ev, grp in sorted(by_ev.items()):
        ct = stamp(grp[0]["close_time"])
        et = ct - LEAD_SECONDS
        val_n = sum(1 for m in grp if tier_of(m["ticker"]) == "validated")
        out.append(dict(
            event=ev,
            markets=len(grp),
            validated=val_n,
            shadow=len(grp) - val_n,
            shard=grp[0].get("exchange_index"),
            entry_ts=et,
            close_ts=ct,
            status="upcoming" if et > now else ("in_window" if now <= et + ENTRY_GRACE else "past_entry"),
        ))
    return out


def report(directory=OUT):
    path = Path(directory) / FILE
    if not path.exists():
        print(f"No rain ledger yet at {path}")
        return
    state = json.loads(path.read_text())
    orders = state.get("orders", [])
    skipped = state.get("skipped", {})
    print(f"KXRAIN ledger: {len(orders)} orders ({len(skipped)} skipped markets)")
    for tier in ("validated", "shadow"):
        print(f"\n=== Tier: {tier} ===")
        for rule in ("rain_no", "rain_yes_control"):
            grp = [o for o in orders if o["tier"] == tier and o["rule"] == rule]
            settled = [o for o in grp if o["status"] == "settled"]
            fills = [o for o in settled if o.get("filled_at") is not None]
            spent = sum(o["price"] for o in fills) / 100.0
            net = sum(o["net"] for o in fills) / 100.0
            roi = (100.0 * net / spent) if spent > 0 else 0.0
            plus1 = net - 0.01 * len(fills)
            t_spent = sum(o["taker_ask"] + o["taker_fee"] for o in settled) / 100.0
            t_net = sum(o["taker_net"] for o in settled) / 100.0
            t_roi = (100.0 * t_net / t_spent) if t_spent > 0 else 0.0
            print(f"  {rule:17s} | total={len(grp):3d} settled={len(settled):3d} | "
                  f"Rest: {len(fills):3d} fills ${spent:6.2f} net=${net:+6.2f} ({roi:+6.2f}%, +1c=${plus1:+6.2f}) | "
                  f"Taker: ${t_spent:6.2f} net=${t_net:+6.2f} ({t_roi:+6.2f}%)")
    live_orders = [o for o in orders if o.get("live")]
    if live_orders:
        settled_live = [o for o in live_orders if o["status"] == "settled"]
        filled_live = [o for o in settled_live if (o["live"].get("filled") or 0) > 0]
        l_cost = sum(float(o["live"].get("cost") or 0) + float(o["live"].get("fees") or 0) for o in filled_live)
        l_pnl = sum(float(o["live"].get("pnl") or 0) for o in filled_live)
        l_roi = (100.0 * l_pnl / l_cost) if l_cost > 0 else 0.0
        print(f"\n=== Live rain_no: {len(live_orders)} sent, {len(filled_live)} settled fills, "
              f"cost=${l_cost:.2f}, pnl=${l_pnl:+.2f} ({l_roi:+.2f}%) ===")
    fc_no = [o for o in orders if o["rule"] == "rain_no" and o["status"] == "settled"
             and o.get("filled_at") is not None and (o.get("forecast") or {}).get("hrrr_mm") is not None]
    if fc_no:
        print("\n=== Forecast Diagnostic (settled rain_no fills with live HRRR) ===")
        for lbl, pred in (
            ("HRRR <  0.254mm (dry)", lambda o: o["forecast"]["hrrr_mm"] < 0.254),
            ("HRRR >= 0.254mm (wet)", lambda o: o["forecast"]["hrrr_mm"] >= 0.254),
        ):
            sub = [o for o in fc_no if pred(o)]
            if not sub:
                continue
            sp = sum(o["price"] for o in sub) / 100.0
            nt = sum(o["net"] for o in sub) / 100.0
            roi = (100.0 * nt / sp) if sp > 0 else 0.0
            print(f"  {lbl:24s} | {len(sub):3d} fills ${sp:6.2f} net=${nt:+6.2f} ({roi:+6.2f}%)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("run", "report", "next"))
    parser.add_argument("--hours", type=float, default=24)
    parser.add_argument("--every", type=int, default=60, help="seconds between passes")
    parser.add_argument("--dir", default=str(OUT), help="where rain.json is kept")
    parser.add_argument("--live", action="store_true", help="place real post-only NO orders on validated KXRAIN cities")
    parser.add_argument("--contracts", type=int, default=1, help="contracts per live order")
    parser.add_argument("--dry-contracts", type=int, default=None, help="override live contracts when HRRR < 0.254mm (dry)")
    parser.add_argument("--max-exposure", type=float, default=15, help="max unsettled live dollars")
    parser.add_argument("--max-loss", type=float, default=10, help="daily settled live loss stop (US Central)")
    args = parser.parse_args()

    if args.command == "report":
        report(args.dir)
        return
    if args.command == "next":
        for row in next_schedule():
            et = datetime.fromtimestamp(row["entry_ts"], timezone.utc)
            ct = datetime.fromtimestamp(row["close_ts"], timezone.utc)
            print(f"{row['event']} [{row['status']}] shard={row['shard']} ({row['validated']} validated, {row['shadow']} shadow) | "
                  f"entry={et.astimezone(LOSS_TZ):%Y-%m-%d %I:%M %p %Z} ({et:%H:%M} UTC) | "
                  f"close={ct.astimezone(LOSS_TZ):%Y-%m-%d %I:%M %p %Z}")
        return

    with ledger_writer(Path(args.dir) / FILE):
        broker = None
        if args.live:
            broker = Broker(args.contracts, args.max_exposure, args.max_loss, ("rain_no",))
            dry_tag = f" (dry HRRR: {args.dry_contracts} ct)" if args.dry_contracts is not None else ""
            print(f"LIVE (rain_no, 15 validated cities): real post-only NO bids on production, "
                  f"balance ${broker.balance():.2f}; {args.contracts} ct/city{dry_tag}, max ${args.max_exposure:.0f} unsettled, "
                  f"stop after ${args.max_loss:.0f} daily loss", flush=True)
        else:
            print("PAPER (rain_no + rain_yes_control, 15 validated + shadow cities): simulated strict trade-through fills", flush=True)
        trader = RainTrader(Api(), args.dir, broker, dry_contracts=args.dry_contracts)
        stop = time.time() + args.hours * 3600
        passes = 0
        while time.time() < stop:
            began = time.time()
            try:
                trader.step()
                passes += 1
                if passes == 1 or passes % 60 == 0:
                    n_open = sum(1 for o in trader.state["orders"] if o["status"] == "open")
                    print(f"{datetime.now(timezone.utc):%H:%M:%S} pass {passes}: orders={len(trader.state['orders'])} "
                          f"({n_open} open), skipped={len(trader.state['skipped'])}", flush=True)
            except (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError) as exc:
                print(f"{datetime.now(timezone.utc):%H:%M:%S} pass skipped ({type(exc).__name__}: {exc})", flush=True)
            time.sleep(max(1.0, began + args.every - time.time()))


if __name__ == "__main__":
    main()
