"""Compare the timeout leader to an independently executable ordinary-play leader rule."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from paper.rules import nba_close_leader
from research.three_signal_backtest import (
    ROOT, OUT, CACHE, Public, cash_stats, date_ranges, dt, dump, filled, grade_arm, read,
)

CENTRAL = ZoneInfo("America/Chicago")


def ordinary_signals(asof):
    found = {}
    for path in sorted((ROOT/"data/raw/live-games").glob("*.jsonl")):
        with path.open("rb") as f:
            for i, line in enumerate(f, 1):
                if b'KXNBAGAME-' not in line:
                    continue
                row = json.loads(line)
                event, at = row["event"], row["ts"]
                if not event.startswith("KXNBAGAME-") or at >= asof:
                    continue
                if event in found:
                    signal = found[event]
                    qt = row.get("quote_ts")
                    if "quote_ts" not in signal and qt and signal["signal_ts"] < qt <= at:
                        signal.update(quote_ts=qt, quote_row=f"{path.name}:{i}",
                                      books={m["ticker"]: m["quote"] for m in (row, row.get("other")) if m})
                    continue
                state = row["state"]
                h, a = state.get("home_points"), state.get("away_points")
                signal = nba_close_leader(state, at)
                if signal is None or signal[0] != "ordinary":
                    continue
                _, leader, c = signal
                found[event] = {"event": event, "date": datetime.fromtimestamp(at, CENTRAL).date().isoformat(),
                                "signal_ts": at, "signal_row": f"{path.name}:{i}", "clock": c,
                                "score_home_away": [h, a], "leader": leader,
                                "listed": [m["ticker"] for m in (row, row.get("other")) if m]}
    return found


def price(api, row, fees, asof):
    books = row.pop("books", {})
    if not (row.get("quote_ts") and row["quote_ts"]-row["signal_ts"] <= 30):
        return {**row, "arm": {"status": "no timely quote"}}
    event = row["event"]
    matches = [m for m in api.pages("/milestones", "milestones", related_event_ticker=event, limit=100)
               if m["details"].get("main_game_event_ticker") == event and event in m["primary_event_tickers"]]
    milestone, = matches
    team = milestone["details"][row["leader"]+"_team_id"]
    data = api.get("/events/"+event, with_nested_markets="true")["event"]
    market, = [m for m in data["markets"] if (m.get("custom_strike") or {}).get("basketball_team") == team]
    assert data["event_ticker"] == event and market["ticker"] in row["listed"]
    assert dt(market["created_time"]) <= row["signal_ts"]
    assert all(data.get(k) is None for k in ("fee_multiplier_override", "fee_type_override"))
    ticker = market["ticker"]
    leg = grade_arm(api, row, market, books[ticker], fees, asof) if ticker in books else {"status": "missing quote"}
    return {**row, "arm": leg}


def summary(timeout, ordinary, tape):
    all_games = sorted(timeout.keys() | ordinary.keys())
    common = sorted(timeout.keys() & ordinary.keys())
    result = {}
    for name, event_ids in (("union", all_games), ("both_signals", common)):
        series = defaultdict(list)
        dates = defaultdict(lambda: [0, 0, 0, 0])
        for e in event_ids:
            arms = [timeout.get(e, {}).get("opposite"), ordinary.get(e, {}).get("arm")]
            if any(a and a["status"] == "pending" for a in arms):
                raise ValueError(f"Unsettled NBA comparison in {e}")
            v = [0, 0]
            for i, a in enumerate(arms):
                if a and filled(a, tape):
                    series[i].append(a)
                    v[i] = a["net"]
            day = (timeout.get(e) or ordinary[e])["date"]
            d = dates[day]
            for j, y in enumerate((1, *v, v[0]-v[1])):
                d[j] += y
        total = [cash_stats(series[i], len(event_ids)) for i in (0, 1)]
        gain = total[0]["net_usd"]-total[1]["net_usd"]
        result[name] = {"games": len(event_ids), "timeout": total[0], "ordinary": total[1],
                        "difference_usd": round(gain, 4), "difference_cents_per_game": gain*100/len(event_ids),
                        "difference_interval_cents_per_game": date_ranges(dates)["selected_minus_opposite"]}
    return result


if __name__ == "__main__":
    source = read(OUT/"events.json")
    asof = dt(source["cutoff_utc"])
    inputs = ordinary_signals(asof)
    api = Public(CACHE)
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(lambda r: price(api, r, source["fees"], asof), inputs.values()))
        dump(OUT/"nba-control-requests.json", api.requests)
    finally:
        api.client.close()
    timeout = {r["event"]: r for r in source["rows"] if r["kind"] == "nba_timeout"}
    ordinary = {r["event"]: r for r in rows}
    bundle = {k: summary(timeout, ordinary, flag) for k, flag in (("quote", False), ("tape", True))}
    bundle.update(rows=rows, ordinary_games=len(rows), ordinary_status=dict(Counter(r["arm"]["status"] for r in rows)))
    dump(OUT/"nba-control.json", bundle)
    for k in ("quote","tape"):
        for group in ("union","both_signals"):
            b = bundle[k][group]
            print(k, group, b["games"], b["timeout"]["net_usd"], b["ordinary"]["net_usd"], b["difference_usd"])
