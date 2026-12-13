"""Read local rule ledgers and archived replays. All internal money amounts are cents."""
import argparse
import json
import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paper import earnings, rules, vocabulary
from research import rules_refresh as replay
from research.game_edges import flows
from research.nba_thresholds import cash
from research.november_rule_trials import on_side, rounded_fee

DATA = ROOT / "data/processed"
ACTIVE = ("wcbb_low_rel15", "cbb_underdog", "cbb_dip_60")
FORMER = ("tennis_dip", "wcbb_dip", "cbb_dip", "cbb_dip_jit", "tennis_low_rel10", "tennis_low_rel20", "tennis_dip_jit")
DIPS = ("dip", "dip_75", "dip_70", "dip_deep", "dip_60", "dip_rel", "dip_jit")
CENTRAL = ZoneInfo("America/Chicago")


def read(path):
    return json.loads(path.read_text())


@dataclass
class Result:
    fills: int = 0
    cost: float = 0.
    net: float = 0.

    def add(self, cost, net, fills=1):
        self.cost += cost
        self.net += net
        self.fills += fills

    def __str__(self):
        lift = f"{100*self.net/self.cost:+.2f}%" if self.cost else "—"
        return f"{self.fills:5}  {dollars(self.net):>9}  {lift:>8}"


def pooled(results):
    result = Result()
    for r in results:
        result.add(r.cost, r.net, r.fills)
    return result


def dollars(cents):
    return f"{'-' if cents < -0.00001 else '+' if cents > 0.00001 else ''}${abs(cents)/100:.2f}"


def ledger_name(o):
    if o["rule"] == "basket_prematch":
        return "basket_prematch/" + o["tier"]
    if o["rule"] == "nba_rest" and "expires_at" not in o:
        return "nba_rest_legacy"
    return o["rule"]


def forward(directory):
    paper, live, real, cohorts = (defaultdict(Result) for _ in range(4))
    controls, pending, live_ids = defaultdict(Result), [], set()
    raw = {f: read(directory / (f + ".json")) for f in
           ("state", "mentions", "road-underdog", "gasoline", "vocabulary", "injury-paper", "forecast-paper")}
    for group in ("state", "mentions"):
        orders = raw[group]["orders"]
        assert len({o["id"] for o in orders}) == len(orders)
        for o in orders:
            name = ledger_name(o)
            result = paper[name]
            tier = o.get("tier", o.get("family"))
            cohort = cohorts[name + "/" + tier]
            if o["status"] == "settled":
                cost = 100*o["payout"] - o["net"]
                result.add(cost, o["net"])
                cohort.add(cost, o["net"])
                if group == "mentions":
                    mid = o.get("yes_mid")
                    if mid is None:
                        same_side = o["price"] - 1 + o["spread"]/2
                        mid = same_side if o["side"] == "yes" else 100-same_side
                    if 20 <= mid <= 80:
                        cohorts[name + "/mid 20–80"].add(cost, o["net"])
            l = o.get("live", {})
            if "order_id" not in l:
                continue
            assert l["order_id"] not in live_ids
            live_ids.add(l["order_id"])
            if "pnl" not in l:
                pending.append((name, o["event"], l["count"], l.get("filled", 0)))
            elif l["filled"]:
                n = l["filled"]
                cost = 100*(l["cost"]+l["fees"])
                net = n*100*o["payout"]-cost
                assert abs(net-100*l["pnl"]) < .0001
                live[name].add(cost/n, net/n)
                real[name].add(cost, net)
    for prefix in ("nba", "vball"):
        for suffix in DIPS:
            paper[prefix+"_"+suffix]
    timeout_ledger = directory / "nba-timeout-leader.json"
    if timeout_ledger.exists():
        from paper.nba_timeout import settled

        games = read(timeout_ledger)["games"]
        for arm, dest in (("timeout", paper), ("ordinary", controls)):
            result = dest["nba_"+arm+"_leader"]
            for game in games.values():
                leg = game.get("legs", {}).get(arm)
                if leg and settled(leg):
                    trade = leg["result"]
                    result.add(trade["cost"]/100, trade["net"]/100)
    set_ledger = directory / "tennis-set-two-favorite.json"
    if set_ledger.exists():
        from paper.tennis_set_two import totals

        signals = [m["signal"] for m in read(set_ledger)["games"].values() if "signal" in m]
        for name, fact, dest in (("tennis_set_two_favorite", "break_chances", paper),
                                 ("tennis_set_two_control", "equal_or_fewer", controls)):
            r = totals([s for s in signals if s["fact"] == fact])
            dest[name].add(r["cost_usd"]*100, r["net_usd"]*100, r["entries"])
    for r in raw["road-underdog"]["games"].values():
        if r["status"] == "done":
            controls["road/quote"].add(r["payout"]-r["quote_net"], r["quote_net"])
            if r["trade"]:
                paper["road/confirmed"].add(r["payout"]-r["net"], r["net"])
    for r in raw["gasoline"]["days"].values():
        if r["status"] == "done":
            for name, l in r.get("legs", {}).items():
                if l["status"] == "settled":
                    dest = paper if name == "momentum" else controls
                    dest["gas/"+name].add(l["ask"]+l["fee"], l["net"])
    pairs = defaultdict(dict)
    for o in raw["mentions"]["orders"]:
        if o["rule"] in ("mention_no", "mention_mirror"):
            pairs[o["ticker"]][o["side"]] = o
    for pair in pairs.values():
        signal = pair.get("no", {}).get("earnings_repeat", {})
        if signal.get("status") != "paper entry" or len(pair) != 2 or any(
            o["status"] not in ("settled", "expired") for o in pair.values()
        ):
            continue
        for name, side in (("repeat", signal["side"]), ("always YES", "yes"), ("always NO", "no")):
            o = pair[side]
            if o["status"] == "settled":
                net = o["net"] - earnings.FEE_CENTS
                controls["earnings/"+name].add(100*o["payout"]-net, net)
    official = earnings.trial_summary(raw["mentions"]["orders"]).get("paper entry", {})
    assert controls["earnings/repeat"].net == official.get("repeat_cents", 0)
    for name, dest in (("rule", paper), ("control", controls)):
        v = vocabulary.summary(raw["vocabulary"])[name]
        r = dest["vocab/"+name]
        for call in raw["vocabulary"]["calls"].values():
            legs = call.get("legs", {})
            if legs and all(l["status"] in vocabulary.FINAL for l in legs.values()) and legs[name]["status"] == "settled":
                leg = legs[name]
                r.add(leg["payout"]-leg["net"], leg["net"])
        assert r.fills == v["fills"] and abs(r.net-v["net_cents"]) < .001
    for trial in ("injury", "forecast"):
        for arm, dest in (("candidate", paper), ("control", controls)):
            r = dest[trial+"/"+arm]
            for e in raw[trial+"-paper"]["events"].values():
                if trial == "injury" and e["day"] >= "2027-01-01":
                    continue  # Future injury holdout is sealed separately by its worker.
                if e["status"] == "done" and e.get("eligible") and e.get(arm) and "payout" in e:
                    cost = e["cap"]+e["fee"]
                    r.add(cost, e["payout"]-cost)
    return paper, live, real, controls, cohorts, pending


def archive_name(family, name):
    if name == "basket":
        return "tennis_prematch" if family == "tennis" else "basket_prematch/"+family
    if name == "dip 80":
        return family+"_dip"
    if name.startswith("rel "):
        return family+"_low_rel"+name.split()[1]
    return family+"_"+name.replace(" ", "_")


def extra_dips(rows, hist):
    """Same archived event roster and side as the saved replay, with minute-end trigger proxies."""
    seeds = {(r["series"], r["event"]): r for r in rows if r["period"] == "archive" and
             (r["rule"] == "dip 80" or (r["family"] == "tennis" and r["rule"] == "rel 10" and r["fav"] >= 85))}
    seen = set()
    for family, series_list in replay.FAMILIES.items():
        for series in series_list:
            markets = read(replay.listing_file(series, True))
            for event, e in replay.events(markets, family, True).items():
                key = (series, event)
                if key not in seeds:
                    continue
                seed = seeds[key]
                bars = sorted(read(replay.cache_path(e)[1])["candlesticks"], key=lambda b: b["end_period_ts"])
                if family == "tennis":
                    start, i = replay.tennis_start(bars)
                    prob = replay.yes_mid(bars[i-1])
                else:
                    start = min(e["close"], e["settle"])-130*60
                    prob = replay.basketball_price(bars, start, 25*60)
                fav = max(prob, 100-prob)
                assert abs(fav-seed["fav"]) < .001
                yes = prob > 50
                payout = 100*(e["outcome"] if yes else 1-e["outcome"])
                path = [q for q in replay.path_of(bars, yes) if q[0] > start+60]
                if seed["rule"] == "dip 80":
                    checks = [("dip_deep", 65, path)]
                    near = math.floor(fav)-rules.DIP_RELATIVE
                    if near != 80:
                        checks.append(("dip_rel", near, path))
                    trigger = next((i for i,q in enumerate(path) if q[2] is not None and 0 < q[2] <= 88), None)
                    if trigger is not None:
                        checks.append(("dip_jit", 80, path[trigger+1:]))
                    if family == "tennis":
                        checks.append(("dip_85", 85, path))
                    assert any(q[3] is not None and q[3] < 80 for q in path) == seed["filled"]
                else:
                    checks = [("dip_low", 80, path)]
                for name, bid, remaining in checks:
                    r = hist[family+"_"+name]
                    if any(q[3] is not None and q[3] < bid for q in remaining):
                        r.add(bid, payout-bid)
                seen.add(key)
    assert len(seen) == len(seeds)


def historical():
    hist, periods = defaultdict(Result), defaultdict(Result)
    rows = read(DATA/"rules-refresh/orders.json")
    for row in rows:
        name = archive_name(row["family"], row["rule"])
        if row["filled"]:
            cost = row["price"] + (replay.taker_fee(row["price"]) if row["kind"] == "take" else 0)
            if row["period"] == "archive":
                hist[name].add(cost, row["net"])
            periods[name+"/"+row["period"]].add(cost, row["net"])
    extra_dips(rows, hist)
    for r in read(DATA/"nba-thresholds/games.json"):
        order = r.get("orders", {}).get("6")
        if order and "fill" in order and r["day"] < "2026-07-01":
            cost = cash(order["ask"], True)
            hist["nba_take"].add(cost, order["payout"]-cost)
    for r in read(DATA/"cbb-home-underdogs/games.json"):
        if r["venue"] == "road" and r["period"] == "prior season":
            if r.get("trade"):
                hist["road/confirmed"].add(100*r["won"]-r["net"], r["net"])
            if r.get("ask") is not None:
                hist["road/quote"].add(100*r["won"]-r["quote_net"], r["quote_net"])
    for r in read(DATA/"fuel-offer-discovery/decisions.json"):
        if r["series"] == "KXAAAGASD":
            order = r.get("orders", {}).get("30-minute move")
            if order and order.get("id"):
                hist["gas/momentum"].add(order["ask"]+order["fee"], order["pnl"])
            if order and order.get("matched_favorite_fill"):
                book = order["yes_bid"], order["yes_ask"]
                _, ask = on_side(book, sum(book)/2 >= 50)
                hist["gas/favorite"].add(ask+rounded_fee(ask), order["matched_favorite_pnl"])
    for filename in ("earnings-rows.json", "earnings-repeat-panel-rows.json"):
        for r in read(DATA/"november-rule-trials"/filename):
            if r["signal"] and r["gap"] >= 1.5 and r["print_fill"]:
                hist["vocab/rule"].add(r["payout"]-r["print_net"], r["print_net"])
    for r in read(ROOT/"research/results/2026-12-02-forecast-band.json")["rows"]:
        if r["day"].startswith("2026-10"):
            for key, label in (("candidate","candidate"), ("unfiltered","control")):
                cost, pay = flows(r, key)
                if cost:
                    hist["forecast/"+label].add(cost,pay-cost)
    timeout_replay = ROOT / "research/results/2026-12-09-three-signal-backtest/nba-control.json"
    if timeout_replay.exists():
        replay_arms = read(timeout_replay)["tape"]["union"]
        for arm in ("timeout", "ordinary"):
            r = replay_arms[arm]
            hist["nba_"+arm+"_leader"].add(100*r["cost_usd"], 100*r["net_usd"], r["entries"])
    set_replay = ROOT / "research/results/2026-12-09-tennis-fact-backtest/set-start-comparison.json"
    if set_replay.exists():
        summary = read(set_replay)["summary"]
        for name, fact in (("tennis_set_two_favorite", "break_chances"), ("tennis_set_two_control", "equal_or_fewer")):
            r = summary[fact]["tape"]["all"]
            hist[name].add(100*r["cost_usd"], 100*r["net_usd"], r["entries"])
    return hist, periods


def report(directory):
    paper, live, real, controls, cohorts, pending = forward(directory)
    hist, periods = historical()
    print("KALSHI RULE EARNINGS | local ledger snapshot through",
          max(datetime.fromtimestamp(p.stat().st_mtime,CENTRAL) for p in directory.glob("*.json")).isoformat(timespec="seconds"))
    print("Settled results after recorded fees. Dollar amounts rounded only after summing.")
    print("Cash uses actual filled quantities. Each other column uses one contract per filled order.")
    print("Lift = 100 × net / summed fee-inclusive entry cost. A row with zero fills has undefined lift.")
    print("\nREAL ORDERS                        Real fills   Cash net   Cash ROI    One-contract net & lift       Historical benchmark")
    for label, names in (("Current live", ACTIVE),("Earlier live selections", FORMER),("All real rules", ACTIVE+FORMER)):
        for name in (*names, label) if label != "All real rules" else (label,):
            keys = names if name == label else [name]
            back = pooled(hist[k] for k in keys if k in hist)
            print(f"{name:36} {str(pooled(real[k] for k in keys))}    {str(pooled(live[k] for k in keys))}    {str(back)}")
    ledger = pooled(real.values())
    print(f"Settled real orders cost ${ledger.cost/100:,.4f} including fees and paid ${(ledger.net+ledger.cost)/100:,.2f}.")
    print("\nUnresolved live orders at snapshot (ordered and filled contract counts):")
    for record in pending:
        print(*record)
    print("\nFORWARD RULES                            Paper fills / net / lift     Backtest fills / net / lift")
    for name in sorted(paper):
        print(f"{name:40} {str(paper[name])}    {str(hist[name]) if name in hist else '      — (see notes)'}")
    print("\nCOMPARISONS AND EARNINGS OVERLAY     Forward fills / net / lift     Backtest fills / net / lift")
    for name in sorted(controls):
        print(f"{name:40} {str(controls[name])}    {str(hist[name]) if name in hist else '      — (see notes)'}")
    print("\nPOOLED RESULTS                           Fills     Net       Lift")
    sports = [r for k,r in paper.items() if k.split('_')[0] in ('tennis','cbb','wcbb','nba','basket','vball')]
    print(f"{'All recorded sports paper orders':40} {pooled(sports)}")
    print(f"{'All four recorded mentions paper books':40} {pooled(paper[k] for k in ('mention_mirror','mention_no','wide_no','wide_mirror'))}")
    print(f"{'All forward books once, incl. mirrors':40} {pooled(paper.values())}")
    print(f"{'Three current rules, paper':40} {pooled(paper[k] for k in ACTIVE)}")
    print(f"{'Three current rules, historical':40} {pooled(hist[k] for k in ACTIVE)}")
    print(f"{'Three current rules, historical + live 1x':40} {pooled([*(hist[k] for k in ACTIVE), *(live[k] for k in ACTIVE)])}")
    comparators = [k for k in hist if k in paper]
    print(f"{'All exact-dollar rule benchmarks listed':40} {pooled(hist[k] for k in comparators)}")
    print("The last subtotal covers the historical benchmarks with full cash flows for the forward rule books above.")
    print("Paper and backtest subtotals count each strategy entry, including different bids on the same game.")
    print("The paper subtotal includes both mention sides and shadow sports. It excludes the duplicate phrase overlay and separate control arms.")
    print("\nFORWARD COHORTS inside the rows above (overlapping cuts, do not add)")
    for name in sorted(cohorts):
        print(f"{name:48} {cohorts[name]}")
    print("\nSAVED SPORTS REPLAY BY PERIOD (archive < Sep 18; before = Sep 18–Nov 18; new = Nov 19–22, overlapping forward)")
    for name in sorted(periods):
        print(f"{name:48} {periods[name]}")
    print("""
RULE NAMES
cbb = men's college basketball; wcbb = women's college basketball; vball = women's college volleyball.
dip = 80¢ bid on a heavy favorite; dip_deep = 65¢; dip_rel = 10¢ below the heavy favorite's pregame price;
dip_jit = 80¢ just-in-time; low_rel = relative dip on an 80–90¢ favorite; tennis_dip_low = 80¢ on an 85–90¢ favorite.
mention_mirror and wide_mirror buy YES; wide is the Netflix / reality TV cohort. nba_rest_legacy rested until close.

BENCHMARK NOTES
College and tennis use the prior-season / pre-Sep 18 archive from rules-refresh. Tennis is first-round qualifying.
Forward sports totals include all recorded tiers. Use the tier section for first-round tennis or the NBA 6+ lead.
Archive underdogs use one team book and quote-based execution. The separate two-book November tape replay earned
+$0.73 on 39 supported early entries including the previously monitored games; its Nov 12–18 check was -$0.36 on 15 fills.
Archive fixed bids use a later minute print strictly below the limit and assume zero maker fees. College start times
are estimated retrospectively. The archive basket buys a single market. Simulated paper books use each worker's own fees.
65¢, relative heavy-favorite, tennis 85¢ and 85–90¢/80¢ bids use supplementary candle replays on the same archived roster.
JIT uses the first minute close with a positive ask at or below 88¢ and requires a strictly later bar to print under 80¢.
These extensions cannot recover the live startup quote, sub-minute timing, other team book, queue or depth.
NBA taker historical uses Jan–Jun 6+ lead, with a subsequent trade and the study's centicent taker fee.
NBA three-minute resting historical averaged +1.58¢ then +2.70¢ per filled contract; exact aggregate unavailable here.
Older NBA heavy-favorite 80¢ study reported 14 fills at +12.9¢ each (about +$1.81); different archive.
Non-sports mention NO historical was about +$64.68 (995 fills × rounded +6.5¢, 233 events); the YES mirror lost.
Exact comparable historical dollars were unavailable here for the mirror, wide bids, phrase-repeat and their controls.
Road = prior-season tape-supported buys (the November replay had no fills). Gas = all three study periods.
Gas favorite history and forward use the favorite on the same strike at the momentum decision.
Vocabulary = two historical panels combined, selected after inspection. Matched random-repeat control earned +$0.04 in expectation.
Forecast = October chronological check; Sep development added +$0.88 separately. NBA injury had one historical case
with no supported fill and has no measured backtest return. December injury observations are for validation.
Women's college volleyball had no recorded entries. Legacy model database holds an unresolved paper trade.
The intra-account cash transfer contributes zero trading P&L. Realized dollars exclude working orders and unsettled fills.

OTHER RECENT RESEARCH (outside the running rules)
NBA rested team at halftime: -$10.17 over both periods, including -$1.22 on 29 October–November holdout fills.
NHL previous overtime loser: -$7.44 on 77 fills in 157 games, including +$0.68 on 32 newly examined fills.
Men's 25–34¢ home underdog: -$3.97 on 53 fills. Neutral-site comparison: +$2.09 on 53 fills.
Women's 35–50¢ early underdog: +$0.10 on two trade-supported fills. Gasoline neighbor discount: -$6.19 on 58 fills.
TSA trend adjustment: -$1.48 on four fills. Earnings-letter opening highlights: -$0.90 on four fills.
CPI crossing: 46 signals and zero supported five-minute entries. Netflix incumbent / Spotify cumulative leader: unpriced.
Additional historical research families and exit variations are catalogued in research/README.md and the four parallel study reports.
""".strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledgers", type=Path, help="Directory of pinned worker JSON ledgers")
    report(parser.parse_args().ledgers)
