"""Reproducible point-forecast and historical quote replay for KX30YMORTW."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from research.edge_forward.nba_rules import taker_fee
from research.edge_forward.nba_review import date_indices, interval
from research.edge_forward.nba_store import atomic, utc

OUT = Path("research/results/mortgage-survey-history")
BASE = "https://external-api.kalshi.com/trade-api/v2"
SERIES = "KX30YMORTW"
ET = ZoneInfo("America/New_York")
D = Decimal
STUDIED = {"2026-11-05", "2026-11-12", "2026-11-19", "2026-12-03"}


def read(p):
    return json.loads(
        gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
    )


def write(p, obj):
    b = (
        json.dumps(obj, sort_keys=True, indent=None if p.suffix == ".gz" else 2) + "\n"
    ).encode()
    atomic(p, gzip.compress(b, mtime=0) if p.suffix == ".gz" else b)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def day_of(e):
    return datetime.strptime(e.split("-")[1], "%y%b%d").date()


def clocks(day):
    d = datetime.combine(day - timedelta(days=1), datetime.min.time(), ET).replace(
        hour=10
    )
    return int(d.timestamp()), int(d.timestamp() + 60)


def prior(d, press):
    eligible = [
        k
        for k, r in press.items()
        if datetime.fromisoformat(r["issue_et"]).timestamp() < clocks(d)[0]
    ]
    return press[max(eligible)]


def eligible_markets(ms, at):
    avail = [
        m
        for m in ms
        if datetime.fromisoformat(m["open_time"]).timestamp()
        <= at
        < datetime.fromisoformat(m["close_time"]).timestamp()
        and m.get("strike_type") == "greater"
        and m.get("floor_strike") is not None
    ]
    if any(
        "Freddie Mac"
        not in ((m.get("rules_primary") or "") + (m.get("rules_secondary") or ""))
        or "first published" not in (m.get("rules_secondary") or "").lower()
        for m in avail
    ):
        raise ValueError("unsupported settlement language")
    return avail


def pick(ms, last, at):
    return min(
        eligible_markets(ms, at),
        key=lambda m: (
            abs(D(str(m["floor_strike"])) - last),
            D(str(m["floor_strike"])),
            m["ticker"],
        ),
        default=None,
    )


def select_side(forecast, threshold):
    return "yes" if forecast > threshold else "no"


def bidask(bar):
    if not bar:
        return None

    def number(k):
        v = (bar.get(k) or {}).get("close_dollars")
        return D(v) * 100 if v is not None else None

    bid, ask = number("yes_bid"), number("yes_ask")
    return (
        (bid, ask)
        if bid is not None and ask is not None and 0 < bid < ask < 100
        else None
    )


class Market:
    def __init__(self, out, capture):
        self.out = out
        self.capture = capture
        self.idx = {}
        self.last = 0
        self.path = out / "market-inputs.json.gz"
        if self.path.exists():
            self.idx = read(self.path)

    def get(self, path, params):
        key = sha(json.dumps([path, params], sort_keys=True).encode())
        if key not in self.idx:
            if not self.capture:
                raise ValueError("missing pinned public request")
            u = BASE + path + ("?" + urlencode(params) if params else "")
            for i in range(4):
                time.sleep(max(0, self.last + 0.55 - time.monotonic()))
                self.last = time.monotonic()
                at = time.time()
                try:
                    with urlopen(
                        Request(
                            u,
                            method="GET",
                            headers={"User-Agent": "KalshiBot-ReadOnly-Research/1"},
                        ),
                        timeout=13,
                    ) as r:
                        body = r.read()
                        dt = r.headers.get("Date")
                    break
                except Exception:
                    if i == 3:
                        raise
                    time.sleep(2**i)
            self.idx[key] = {
                "url": u,
                "sent": utc(at),
                "received": utc(time.time()),
                "date": dt,
                "raw": body.decode(),
                "sha256": sha(body),
            }
            write(self.path, self.idx)
        rec = self.idx[key]
        assert sha(rec["raw"].encode()) == rec["sha256"]
        return json.loads(rec["raw"])

    def pages(self, path, q, key):
        vals = []
        seen = set()
        while True:
            data = self.get(path, q)
            vals.extend(data[key])
            c = data.get("cursor")
            if not c:
                return vals
            if c in seen:
                raise ValueError("repeated cursor")
            seen.add(c)
            q = {**q, "cursor": c}


def fees(api):
    s = api.get("/series/" + SERIES, {})["series"]
    c = api.get(
        "/series/fee_changes", {"series_ticker": SERIES, "show_historical": "true"}
    )["series_fee_change_arr"]
    ev = api.pages("/events/fee_changes", {"limit": 1000}, "event_fee_changes")
    return {
        SERIES: {
            "fee_type": s["fee_type"],
            "fee_multiplier": s["fee_multiplier"],
            "changes": c,
        },
        "overrides": [v for v in ev if v["event_ticker"].startswith(SERIES + "-")],
    }


def read_owned(out, capture):
    dest = out / "previously-inspected-market-inputs.json.gz"
    if not dest.exists():
        if not capture:
            raise ValueError("missing previously inspected study input")
        q = read(Path("research/results/edge-forward/dec8-new-rule-coverage.json"))
        old = Path("data/raw/edge-ideas-20261208")
        m = {}
        for key, r in q["refs"].items():
            if (
                SERIES not in str(r["params"])
                or r["path"] not in ("/markets", "/markets/candlesticks")
                or not (
                    r["params"].get("event_ticker") or r["params"].get("market_tickers")
                )
            ):
                continue
            p = old / (key + ".json.gz")
            assert sha(p.read_bytes()) == r["file_sha256"]
            z = read(p)
            group = (
                r["params"].get("event_ticker")
                or r["params"]["market_tickers"].split(",")[0].rsplit("-T", 1)[0]
            )
            m.setdefault(group, {})[r["path"]] = {"meta": r, "response": z}
        write(dest, m)
    return read(dest)


def collect_markets(out, capture):
    api = Market(out, capture)
    press = read(out / "freddie-first-releases.json")
    owned = read_owned(out, capture)
    fee = fees(api)
    cutoff = api.get("/historical/cutoff", {})
    bound = datetime.fromisoformat(cutoff["market_settled_ts"]).timestamp()
    es = read(out / "events-inventory.json.gz")["events"]
    result = []
    for e in sorted((z["event_ticker"] for z in es), key=day_of):
        date_ = day_of(e)
        d = str(date_)
        if date_.weekday() != 3 or d > "2026-12-03":
            continue
        at, arr = clocks(date_)
        old = owned.get(e, {})
        if "/markets" in old:
            ms = old["/markets"]["response"]["markets"]
        else:
            path = "/historical/markets" if at + 26 * 3600 < bound else "/markets"
            ms = api.pages(path, {"event_ticker": e, "limit": 1000}, "markets")
            if not ms:
                ms = api.pages(
                    "/markets"
                    if path.startswith("/historical")
                    else "/historical/markets",
                    {"event_ticker": e, "limit": 1000},
                    "markets",
                )
        if any(m["event_ticker"] != e for m in ms) or len(ms) != len(
            {m["ticker"] for m in ms}
        ):
            raise ValueError("invalid event listing")
        l = prior(date_, press)
        base = D(l["rate_percent"])
        selected = pick(ms, base, at)
        row = {
            "day": d,
            "event": e,
            "stratum": "previously inspected"
            if d in STUDIED
            else "historical extension",
            "decision_utc": utc(at),
            "arrival_utc": utc(arr),
            "listed": len(ms),
            "open_strict_strikes": len(eligible_markets(ms, at)),
            "prior_freddie": l,
            "first_release": press[d],
            "market": None,
        }
        if selected:
            t = selected["ticker"]
            params = {"start_ts": at - 60, "end_ts": arr, "period_interval": 1}
            if "/markets/candlesticks" in old:
                gr = old["/markets/candlesticks"]["response"]["markets"]
                cand = next(
                    (x["candlesticks"] for x in gr if x["market_ticker"] == t), []
                )
            elif (
                selected.get("settlement_ts")
                and datetime.fromisoformat(selected["settlement_ts"]).timestamp()
                < bound
            ):
                cand = api.get("/historical/markets/" + t + "/candlesticks", params)[
                    "candlesticks"
                ]
            else:
                batch = api.get(
                    "/markets/candlesticks", {**params, "market_tickers": t}
                )["markets"]
                cand = next(
                    (x["candlesticks"] for x in batch if x["market_ticker"] == t), []
                )
            bars = {b["end_period_ts"]: b for b in cand}
            row.update(
                market={
                    k: selected.get(k)
                    for k in (
                        "ticker",
                        "event_ticker",
                        "open_time",
                        "close_time",
                        "settlement_ts",
                        "expiration_value",
                        "settlement_value_dollars",
                        "floor_strike",
                        "fee_waiver_expiration_time",
                        "rules_primary",
                        "rules_secondary",
                    )
                },
                decision_bar=bars.get(at),
                arrival_bar=bars.get(arr),
            )
        if selected:
            params = {
                "ticker": selected["ticker"],
                "min_ts": arr - 1,
                "max_ts": arr + 16,
                "limit": 1000,
            }
            events = api.pages(
                "/historical/trades"
                if arr < datetime.fromisoformat(cutoff["trades_created_ts"]).timestamp()
                else "/markets/trades",
                params,
                "trades",
            )
            dedup = {}
            for tr in events:
                stamp = datetime.fromisoformat(tr["created_time"]).timestamp()
                if tr["ticker"] != selected["ticker"]:
                    raise ValueError("trade identity mismatch")
                if not arr < stamp <= arr + 15:
                    continue
                if tr["trade_id"] in dedup and tr != dedup[tr["trade_id"]]:
                    raise ValueError("conflicting trade")
                dedup[tr["trade_id"]] = tr
            row["public_prints_strict_after_arrival_15s"] = list(dedup.values())
        result.append(row)
    return result, fee, cutoff


def performance(rows):
    def average(vals):
        return sum(vals) / len(vals) if vals else None

    def confidence(vals):
        if len(vals) < 2:
            return None
        rng = date_indices(len(vals))
        return interval(
            [sum(vals[next(rng)] for _ in vals) / len(vals) for _ in range(5000)]
        )

    good = [r for r in rows if r["known_at_decision"]]
    delta = [r["absolute_error_improvement_bp"] for r in good]
    paired = [
        r
        for r in good
        if r["candidate_quote_net_cents"] is not None
        and r["control_quote_net_cents"] is not None
    ]
    cn = [r["candidate_quote_net_cents"] for r in paired]
    co = [r["control_quote_net_cents"] for r in paired]
    diffs = [x - y for x, y in zip(cn, co)]
    cost = sum(r["candidate_cost_cents"] for r in paired)
    fees_ = sum(r["candidate_fee_cents"] for r in paired)
    best = min(
        paired, key=lambda r: (-r["candidate_quote_net_cents"], r["day"]), default=None
    )
    no_best = [r for r in paired if best and r["day"] != best["day"]]
    return {
        "eligible_weeks": len(rows),
        "clock_supported_weeks": len(good),
        "source_clock_missing_weeks": len(rows) - len(good),
        "candidate_mae_bp": average([abs(r["candidate_error_bp"]) for r in good]),
        "control_mae_bp": average([abs(r["control_error_bp"]) for r in good]),
        "mean_absolute_error_improvement_bp": average(delta),
        "improvement_ci97_5_bp": confidence(delta),
        "candidate_bias_bp": average([r["candidate_error_bp"] for r in good]),
        "control_bias_bp": average([r["control_error_bp"] for r in good]),
        "lower_absolute_error": sum(x > 0 for x in delta),
        "equal_absolute_error": sum(x == 0 for x in delta),
        "higher_absolute_error": sum(x < 0 for x in delta),
        "candidate_correct_side": sum(
            r["candidate_correct"] for r in good if r["candidate_correct"] is not None
        ),
        "control_correct_side": sum(
            r["control_correct"] for r in good if r["control_correct"] is not None
        ),
        "candidate_control_disagree": sum(
            r["candidate_side"] != r["control_side"] for r in good
        ),
        "directly_sized_paired_executions": 0,
        "paired_quote_weeks": len(paired),
        "missing_quote_weeks": len(good) - len(paired),
        "near_arrival_prints": sum(r["nearby_prints"] for r in good),
        "quoted_dates": [r["day"] for r in paired],
        "estimated_candidate_cents_per_priced_week": average(cn),
        "estimated_control_cents_per_priced_week": average(co),
        "estimated_paired_improvement_cents": average(diffs),
        "candidate_quote_ci97_5": confidence(cn),
        "paired_quote_ci97_5": confidence(diffs),
        "estimated_fee_inclusive_return_pct": 100 * sum(cn) / cost if cost else None,
        "total_estimated_spend_cents": cost,
        "total_estimated_taker_fees_cents": fees_,
        "candidate_quote_cents_1c_worse": average(
            [r["candidate_worse_quote_net_cents"] for r in paired]
        ),
        "paired_quote_cents_1c_worse": average(
            [
                r["candidate_worse_quote_net_cents"]
                - r["control_worse_quote_net_cents"]
                for r in paired
            ]
        ),
        "candidate_only_1c_vs_base_control": average(
            [
                r["candidate_worse_quote_net_cents"] - r["control_quote_net_cents"]
                for r in paired
            ]
        ),
        "quoted_month_counts": {
            month: sum(r["day"][:7] == month for r in paired)
            for month in sorted({r["day"][:7] for r in good})
        },
        "supported_month_counts": {
            month: 0 for month in sorted({r["day"][:7] for r in good})
        },
        "best_quote_week": best["day"] if best else None,
        "candidate_quote_no_best": average(
            [r["candidate_quote_net_cents"] for r in no_best]
        ),
        "paired_quote_no_best": average(
            [
                r["candidate_quote_net_cents"] - r["control_quote_net_cents"]
                for r in no_best
            ]
        ),
    }


def evaluate(out, rows, fee):
    auctions = read(out / "mba-releases.json")
    ledger = []
    for row in rows:
        day = date.fromisoformat(row["day"])
        m = row["market"] or {}
        d, at = clocks(day)
        wed = str(day - timedelta(days=1))
        b = auctions[wed]
        pub = (
            datetime.fromisoformat(b["known_by_utc"]).timestamp()
            if b.get("known_by_utc")
            else None
        )
        known = pub is not None and pub <= d
        prior_ = D(row["prior_freddie"]["rate_percent"])
        actual = D(row["first_release"]["rate_percent"])
        forecast = prior_ + D(b["mba_current_percent"]) - D(b["mba_prior_percent"])
        e = float((forecast - actual) * 100)
        base_err = float((prior_ - actual) * 100)
        strike = D(str(m["floor_strike"])) if m else None
        decision = bidask(row.get("decision_bar"))
        arrival = bidask(row.get("arrival_bar"))
        r = {
            "day": str(day),
            "stratum": row["stratum"],
            "event": row["event"],
            "decision_utc": utc(d),
            "arrival_utc": utc(at),
            "known_by_utc": b.get("known_by_utc"),
            "known_at_decision": known,
            "mba_prior_percent": b["mba_prior_percent"],
            "mba_current_percent": b["mba_current_percent"],
            "prior_freddie_percent": str(prior_),
            "candidate_forecast_percent": str(forecast),
            "control_forecast_percent": str(prior_),
            "first_published_freddie_percent": str(actual),
            "candidate_error_bp": e,
            "control_error_bp": base_err,
            "absolute_error_improvement_bp": abs(base_err) - abs(e),
            "listed_strikes": row["listed"],
            "eligible_strikes": row["open_strict_strikes"],
            "ticker": m.get("ticker"),
            "strike_percent": str(strike) if strike is not None else None,
            "decision_yes_bid": float(decision[0]) if decision else None,
            "decision_yes_ask": float(decision[1]) if decision else None,
            "arrival_yes_bid": float(arrival[0]) if arrival else None,
            "arrival_yes_ask": float(arrival[1]) if arrival else None,
            "decision_bar_volume": (row.get("decision_bar") or {}).get("volume_fp"),
            "arrival_bar_volume": (row.get("arrival_bar") or {}).get("volume_fp"),
            "quote_coverage": "both exact minutes"
            if decision and arrival
            else "missing arrival"
            if decision
            else "missing decision"
            if arrival
            else "both missing",
            "displayed_size": None,
            "nearby_prints": len(row.get("public_prints_strict_after_arrival_15s", [])),
            "actual_yes_payout_cents": None,
            "mba_issuer_url": b["official_url"],
            "mba_clock_url": b["corroborating_url"],
            "freddie_issuer_url": row["first_release"]["url"],
        }
        for name, v in [("candidate", forecast), ("control", prior_)]:
            side = select_side(v, strike) if strike is not None else None
            hit = ((actual > strike) == (side == "yes")) if side else None
            px = cost = fees_ = net = stressed = None
            stress_state = "missing price"
            if m:
                yes = D(m["settlement_value_dollars"]) * 100
                exchange = D(m["expiration_value"].rstrip("%"))
                if not 0 <= yes <= 100 or exchange != actual:
                    raise ValueError("issuer/exchange disagreement")
                r["actual_yes_payout_cents"] = float(yes)
                if hit is not None and (
                    yes not in (0, 100) or (yes == 100) != (actual > strike)
                ):
                    hit = None
                if decision and arrival:
                    px = arrival[1] if side == "yes" else 100 - arrival[0]
                    fees_ = taker_fee(fee, m, at, float(px))
                    if fees_ is not None:
                        cost = px + D(str(fees_))
                        payout = yes if side == "yes" else 100 - yes
                        net = payout - cost
                        if px + 1 < 100:
                            worse_fee = taker_fee(fee, m, at, float(px + 1))
                            stressed = payout - px - 1 - D(str(worse_fee))
                            stress_state = "one cent higher ask with recalculated fee"
                        else:
                            stressed = D(0)
                            stress_state = "price would reach 100c, no legal purchase"
            r.update(
                {
                    name + "_side": side,
                    name + "_correct": hit,
                    name + "_arrival_ask_cents": float(px) if px is not None else None,
                    name + "_fee_cents": fees_,
                    name + "_worse_quote_net_cents": float(stressed)
                    if stressed is not None
                    else None,
                    name + "_worse_quote_state": stress_state,
                    name + "_cost_cents": float(cost) if cost is not None else None,
                    name + "_quote_net_cents": float(net) if net is not None else None,
                }
            )
        ledger.append(r)
    write(out / "event-ledger.json", ledger)
    st = io.StringIO()
    w = csv.DictWriter(st, fieldnames=list(ledger[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(ledger)
    atomic(out / "event-ledger.csv", st.getvalue().encode())
    z = {
        strat: performance(
            [r for r in ledger if strat == "all" or r["stratum"] == strat]
        )
        for strat in ("all", "historical extension", "previously inspected")
    }
    write(out / "summary.json", z)
    print(json.dumps(z["all"], indent=2))
    return z


def verify_sources(out):
    releases = read(out / "freddie-first-releases.json")
    for day, v in read(out / "alfred-vintages.json.gz").items():
        assert v["status"] == "observed" and sha(v["raw_csv"].encode()) == v["sha256"]
        csv_rows = list(csv.reader(io.StringIO(v["raw_csv"])))
        assert csv_rows[0][1] == "MORTGAGE30US_" + day.replace("-", "")
        assert v["row"] in csv_rows and v["row"] == [day, releases[day]["rate_percent"]]
    measures = read(out / "mba-releases.json")
    evidence = read(out / "source-evidence.json.gz")
    assert set(evidence) == set(measures)
    for d, r in measures.items():
        a = evidence[d]
        assert a["mba_dated_issuer_current_percent"] == r["mba_current_percent"]
        assert a["mba_dated_issuer_previous_percent"] == r["mba_prior_percent"]
        assert a["source_html_sha256"] == r["media_raw_sha256"]
        assert a["primary_media_url"] == r["corroborating_url"]
        observed = max(
            datetime.fromisoformat(x)
            for x in [
                r["article_published_utc"],
                r["article_modified_utc"],
                a.get("precision_known_by_utc") or r["article_published_utc"],
            ]
        )
        assert observed == datetime.fromisoformat(r["known_by_utc"])
    for kind in ("events", "cutoff"):
        receipt = read(out / (kind + "-receipt.json"))
        assert (
            sha(gzip.decompress((out / (kind + "-inventory.json.gz")).read_bytes()))
            == receipt["sha256"]
        )


def run():
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("step", choices=["capture", "replay"])
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args()
    verify_sources(a.out)
    rows, fee, cut = collect_markets(a.out, a.step == "capture")
    write(
        a.out / "market-coverage.json",
        {"rows": rows, "fees": fee, "runtime_cutoff": cut},
    )
    print(
        "market days",
        len(rows),
        "exact pairs",
        sum(
            bool(bidask(r.get("decision_bar")) and bidask(r.get("arrival_bar")))
            for r in rows
        ),
    )
    if (a.out / "mba-releases.json").exists():
        evaluate(a.out, rows, fee)


if __name__ == "__main__":
    run()
