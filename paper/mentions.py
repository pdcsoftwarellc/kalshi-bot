"""Resting NO bids in "mention" markets ("will the speaker say X?"): simulated, or real with `--live`.

research/hype_no.py found that takers in these markets mostly buy YES and that
a NO bid resting one cent inside the spread earned about +4c per fill over two
months, while the same order on the YES side lost. research/resting_no.py then
confirmed it on January-September 2026 with this program's own rule (+6.5c per
fill, 995 fills in 233 events), outside sports broadcasts, mostly for words
priced 20-80c in books 10c or wider, and fading in the latest weeks. This
program collects forward evidence.

Kalshi gives no start time for a speech, but most event tickers carry its
date (KXEARNINGSMENTIONKR-26DEC03). So for every open mention market whose
event is dated today or tomorrow (UTC) and whose book is two-sided and at
least 2c wide, once:

  mention_no      a NO bid one cent above the best NO bid
  mention_mirror  the control: a YES bid one cent above the best YES bid

For earnings, the paper repeat-phrase trial chooses the side that settled on
the previous call for the same issuer and exact phrase. It skips new entries
after five S&P 500 closes below their 200-session averages, until five close
above. Missing or stale index data also skips the trial. The existing pair
of bids provides a same-market control and records what skipped signals did.

Both rest until the market closes and are held to settlement. Regular non-sports
paper bids require a full contract of opposite-aggressor, non-block trades below
the bid after two seconds of latency. If YES is overpriced the NO
side should win and the mirror lose; a wide book alone would pay both.

With `--live`, the NO bid is also sent to the production Kalshi account as a
real post-only order (real money) when the market is not a sports broadcast
and YES is priced 20-80c, for at most five words per event. The mirror is
never real. New real orders stop at --max-exposure, at --max-loss, or while a
file named STOP exists in the state folder (the same file stops the trader).
Use --live-rules mention_no to enable only the regular non-sports mention bid.

The same pair of bids is placed on Netflix chart and reality TV markets
(rules wide_no and wide_mirror), where research/resting_no_wide.py found the
same pattern at small size. These are bid at first sight whatever their date
and checked less often; with `--live` the NO bid is real under the same
limits, and the mirror never is.

It makes one public request every few seconds, so it can run beside the
trader without crowding it. State is saved after every change.

  .venv/bin/python -m paper.mentions run --hours 336
  .venv/bin/python -m paper.mentions run --hours 336 --live --contracts 3
  .venv/bin/python -m paper.mentions report
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from statistics import mean
import sys
import time
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from paper import earnings, mention_execution, rules, vocabulary
from paper.ledger import ledger_writer
from paper.broker import Broker, BrokerError, OrderRejected
from paper.trader import Api, interval, stamp

OUT = ROOT / "data/paper"
MONTHS = dict(JAN=1, FEB=2, MAR=3, APR=4, MAY=5, JUN=6, JUL=7, AUG=8, SEP=9, OCT=10, NOV=11, DEC=12)
MIN_SPREAD, FILL_POLL, SETTLE_POLL, SERIES_REFRESH, LOOKS, LOOK_AGAIN = 2, 1800, 900, 6*3600, 6, 1800
WIDE_FILL_POLL, WIDE_SETTLE_POLL = 6*3600, 3600   # the extra families settle days out: check them less often
EXTRA = (("Netflix charts", r"NETFLIX"),
         ("reality TV", r"BIGBROTHER|LIUK|LIUSA|LOVEISLAND|TRAITORS|SURVIVOR|DWTS|DANCINGWITH|BACHELOR|VOICE|AGT|AMERICANIDOL|MRBEASTGAMES"))
LIVE_YES, LIVE_PER_EVENT = (20, 80), 5         # real orders: mid-priced words only, a few per speech
LIVE_NO_RULES = ("mention_no", "wide_no")
PAPER_DATA_ERRORS = (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError, ArithmeticError)
# Some series have no exchange tags. These reviewed series cover public officials, company speakers and media.
# Newly listed, unclassified series can still be quoted on paper.
UNTAGGED_NONSPORTS = frozenset("""
KXCMAMENTION KXMTPMENTION KXCOOPERMENTION KXHOMANMENTION KXUNMENTION KXBERNIEMENTION
KXSNLMENTION KXSURVIVORMENTION KXAOCMENTION KXZELENSKYYMENTION KXMAHERMENTION KXBUSHMENTION
KXJPOWMENTION KXECBMENTION KXFTNMENTION KXFOXSATMENTION KXNYCMDEBMENTION KXMTGMENTION
KXSOUTHPARKMENTION KXBANNONMENTION KXCANDEBMENTION KXSHIRLEYMENTION KXFEDGOVMENTION
KXBOWMANMENTION KXDEBATEMENTION KXSCHUMERMENTION KXKIMMELMENTION KXMRBEASTMENTION
KXGLASERMENTION KXLEAVITTMENTION KXDROZMENTION KXCOSTAMENTION KXBONGINOMENTION
KXPOLITICSMENTION KXZAKARIAMENTION KXSNOOPMENTION KXJOHNSONMENTION KXCARNEYMENTION
KXNEWSOMMENTION KXNEWSNATIONMENTION KXBIDENMENTION KXHILTONMENTION KXKINGMENTION
KXBURNHAMMENTION KXCONGRESSMENTION KXBTCMENTIONULBRICHT KXTALARICOMENTION KXBARRMENTION
KXRFKMENTION KXSTARMERMENTIONB KXDESANTISMENTION KXKHANNAMENTION KXFNSMENTION KXSTEYERMENTION
KXKIRKMENTION KXREEVESMENTION KXGUTFELDMENTION KXINGRAHAMMENTION KXGOLDENMENTION
KXMIRANMENTION KXELONMENTION KXCUOMOMENTION KXTBLAMENTION KXWORLDNEWSMENTION KXGOVERNORMENTION
KXWARSHMENTION KXBDONMENTION KXWALLERMENTION KXZACHARIAMENTION KXLUTNICKFTNMENTION
KXLAMMYMENTION KXLEAVITTSMFMENTION KXHBIDENMENTION KXKPAXMENTION KXNYCMAYORDEBATEMENTION
KXBACHELORETTEMENTION KXPOWELLMENTION KXBONDIMENTION KXZIWEMENTION KXMINAJMENTION
KXTCRUMENTION KXGABBMENTION KXJEFFRIESMENTION KXWALZMENTION KXVIEWMENTION KXWATTERSMENTION
KXPORTERMENTION KXALUNMENTION KXBESSENTMTPMENTION KXSTUBBMENTION KXCARLSONMENTION
KXTRUMPTOPIC KXSPECIALREPORTMENTION KXFREYMENTION KX60MINMENTION KXACOOPERMENTION
KXCROCKETTMENTION KXSWIFTMENTION KXGREENDAYMENTION KXHARTMENTION KXPELOSIMENTION
KXKAMALAMENTION KXPEARLMANMENTION KXDWTSMENTION KXSPANBERGERMENTION KXDILLONMENTION
KXHEGSETHMENTION KXCOLBERTMENTION KXCANDACEMENTION KXBIANCOMENTION KXRUBIOMENTION
KXROGANMENTION KXBILATERALMENTION KXKARDASHIANMENTION KXSCOTUSMENTION KXTHEBEAT KXTHREADGUYMENTION
""".split())
FAMILIES = (("earnings calls", r"EARN"), ("Trump", r"TRUMP|DJT|PRESMENTION"),
            ("TV and media", r"SNL|KIMMEL|COLBERT|FALLON|MADDOW|ROGAN|TUCKER|NEWS|SHOW|WEEKNIGHT|FNS|AWARD|ENTMENTION"),
            ("sports broadcasts", r"NBA|NFL|MLB|NCAA|SNF|TNF|MNF|NHL|CFB|WNBA|UFC"))


def extra(ticker):
    """The non-mention family a ticker belongs to ("Netflix charts", "reality TV"), or None."""
    return None if "MENTION" in ticker else next((name for name, pattern in EXTRA if re.search(pattern, ticker)), None)


def family(ticker):
    return extra(ticker) or next((name for name, pattern in FAMILIES if re.search(pattern, ticker)), "politicians and officials")


def regular_non_sports(series):
    ticker = series["ticker"]
    tags = set(series.get("tags") or ())
    if "Sports" in tags or family(ticker) == "sports broadcasts":
        return False
    return (ticker in UNTAGGED_NONSPORTS or ticker.startswith("KXEARNINGSMENTION")
            or "Companies" in (series.get("categories") or ())
            or bool(tags & {"Business", "Politicians", "Earnings", "Entertainment", "SOTU", "Leadership"}))


def event_day(event):
    """The date carried by an event ticker such as KXFEDMENTION-26DEC10, or None."""
    found = re.search(r"-(\d{2})([A-Z]{3})(\d{2})(?:\D|$)", event)
    try:
        return datetime(2000+int(found.group(1)), MONTHS[found.group(2)], int(found.group(3)), tzinfo=timezone.utc).date()
    except (AttributeError, KeyError, ValueError):
        return None


class Mentions:
    def __init__(self, api, out=OUT, broker=None, include_wide=True):
        self.api, self.file, self.broker, self.include_wide = api, Path(out)/"mentions.json", broker, include_wide
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.state = (json.loads(self.file.read_text()) if self.file.exists()
                      else dict(series=[], listed=0, next=0, queue={}, done=[], orders=[]))
        self.done = set(self.state["done"])
        self.earnings = earnings.EarningsTrial(api)
        self.trade_cutoff = None
        self.cutoff_checked = 0
        self.event_fees = {}

    def save(self):
        self.state["done"] = sorted(self.done)
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(self.state, indent=1))
        temp.replace(self.file)

    def log(self, text):
        print(f"{datetime.now(timezone.utc):%H:%M:%S} {text}", flush=True)

    # ---- real orders -------------------------------------------------------------------------

    def send(self, o):
        """Place the real NO bid behind a simulated one, when live trading is on and the limits allow."""
        if (not self.broker or o.get("live") or o["rule"] not in self.broker.rules
                or o["side"] != "no" or o["family"] == "sports broadcasts"
                or not LIVE_YES[0] <= o["yes_mid"] <= LIVE_YES[1]):
            return
        if o["rule"] == "mention_no" and o["ticker"].split("-", 1)[0] not in self.state["non_sports_series"]:
            return
        sent = [x for x in self.state["orders"] if "order_id" in x.get("live", {}) or "pending_id" in x.get("live", {})]
        if sum(x["event"] == o["event"] for x in sent) >= LIVE_PER_EVENT:
            return
        count = self.broker.contracts
        open_cost = sum(x["live"]["count"]*x["price"]/100 for x in sent if "pnl" not in x["live"])
        why = ("STOP file present" if (self.file.parent/"STOP").exists()
               else "loss limit reached" if sum(x["live"].get("pnl", 0) for x in sent) <= -self.broker.max_loss
               else "exposure limit" if open_cost+count*o["price"]/100 > self.broker.max_exposure else None)
        if why:
            self.log(f'live skip {o["ticker"]}: {why}')
            return
        key = f"mention-{uuid.uuid4()}"
        o["live"] = dict(pending_id=key, count=count, filled=0)
        self.save()
        try:
            placed = self.broker.buy(o["ticker"], "no", o["price"], count, rest=True, post_only=True, client_order_id=key)
            o["live"] = dict(order_id=placed["order_id"], count=count, filled=float(placed.get("fill_count") or 0))
        except (BrokerError, httpx.HTTPError, KeyError, ValueError) as exc:
            if isinstance(exc, OrderRejected):
                o["live"] = {}
            o["live"]["error"] = str(exc)[:200]
            self.save()
            self.log(f'live error {o["ticker"]}: {o["live"]["error"]}')
            return
        self.save()
        self.log(f'LIVE order {o["ticker"]} NO bid {o["price"]}c x{count}')

    def refresh(self, o, final=False):
        """Read a real order's fills from the exchange. Returns False when the read failed."""
        live = o.get("live") or {}
        if "order_id" not in live and "pending_id" not in live:
            return True
        if not self.broker:
            return False
        try:
            if "pending_id" in live:
                found = self.broker.find_order(o["ticker"], live["pending_id"])
                if not found:
                    if final:
                        del live["pending_id"]
                        live["error"] = "no exchange order found at settlement"
                    return final
                live.update(order_id=found["order_id"])
                del live["pending_id"]
                self.save()
            seen = self.broker.order(live["order_id"])
        except (BrokerError, httpx.HTTPError, KeyError, ValueError) as exc:
            self.log(f'live error {o["ticker"]}: {str(exc)[:200]}')
            return False
        if seen["filled"] > live["filled"]:
            self.log(f'LIVE fill {o["ticker"]} {seen["filled"]:g} contracts, paid ${seen["cost"]:.2f}')
        live.update(filled=seen["filled"], cost=seen["cost"], fees=seen["fees"], exchange_status=seen["status"])
        return True

    # ---- one request per call ----------------------------------------------------------------

    def sweep(self, now):
        """List the open markets of the next mention series and queue the ones whose event is today or tomorrow."""
        if "non_sports_series" not in self.state or not self.state["series"] or now-self.state["listed"] > SERIES_REFRESH:
            rows = self.api.get("/series", category="Mentions").get("series", [])
            more = ([s for s in self.api.get("/series", category="Entertainment").get("series", []) if extra(s["ticker"])]
                    if self.include_wide else [])
            self.state.update(series=sorted({s["ticker"] for s in rows+more}), listed=now, next=0,
                              non_sports_series=sorted(s["ticker"] for s in rows if regular_non_sports(s)))
            return
        series = self.state["series"][self.state["next"] % len(self.state["series"])]
        self.state["next"] += 1
        if not self.include_wide and extra(series):
            return
        today = datetime.fromtimestamp(now, timezone.utc).date()
        markets = self.api.get("/markets", status="open", series_ticker=series, limit=1000).get("markets", [])
        is_earnings = series.startswith("KXEARNINGSMENTION")
        terms = Counter((m["event_ticker"], earnings.phrase(m.get("yes_sub_title"))) for m in markets) if is_earnings else {}
        for m in markets:
            day = event_day(m["event_ticker"])
            if m["ticker"] in self.done or m["ticker"] in self.state["queue"]:
                continue
            if extra(m["ticker"]):
                if self.include_wide:
                    self.state["queue"][m["ticker"]] = dict(event=m["event_ticker"], day=str(day or ""), looks=0, look_at=0)
            elif day is not None and today <= day <= today+timedelta(days=1):
                item = dict(event=m["event_ticker"], day=str(day), looks=0, look_at=0)
                if m.get("close_time"):
                    item["market_close"] = stamp(m["close_time"])
                if is_earnings:
                    term = earnings.phrase(m.get("yes_sub_title"))
                    item["earnings_repeat"] = ({"status": "ambiguous phrase"} if term and terms[(m["event_ticker"], term)] > 1
                                               else self.earnings.match(m["event_ticker"], term, now))
                self.state["queue"][m["ticker"]] = item

    def quote(self, ticker, now):
        """Place the simulated NO bid and its YES mirror if the book is two-sided and wide enough."""
        item = self.state["queue"][ticker]
        started = time.monotonic()
        signal = dict(item.get("earnings_repeat") or {})
        if signal.get("side"):
            today = datetime.fromtimestamp(now, timezone.utc).date()
            if not today <= event_day(item["event"]) <= today + timedelta(days=1):
                signal["status"] = "outside call window"
            else:
                signal.update(self.earnings.regime(now))
                signal["status"] = {"clear": "paper entry", "bear": "bear skip", "unknown": "index unavailable"}[signal["regime"]]
        top = rules.top(self.api.get(f"/markets/{ticker}/orderbook"))
        now += time.monotonic()-started               # a new bid cannot use prints from before receipt of its quote
        yes, no = top["yes"]["bid"], top["no"]["bid"]
        if yes is None or no is None or 100-yes-no < MIN_SPREAD:
            item.update(looks=item["looks"]+1, look_at=now+LOOK_AGAIN)   # one-sided or tight: look again later, then give up
            if item["looks"] >= LOOKS:
                self.done.add(ticker)
                del self.state["queue"][ticker]
            return
        kind = "wide" if extra(ticker) else "mention"
        for rule, side, bid in ((f"{kind}_no", "no", no+1), (f"{kind}_mirror", "yes", yes+1)):
            self.state["orders"].append(dict(id=len(self.state["orders"])+1, rule=rule, family=family(ticker), ticker=ticker,
                                             event=item["event"], day=item["day"], side=side, price=bid, spread=100-yes-no,
                                             yes_mid=(yes+100-no)/2,
                                             placed=now, seen=now, polled=now, checked=0, status="open", size_through=0.0))
            o = self.state["orders"][-1]
            if self.strict_mention(o):
                o["fill_model"] = mention_execution.MODEL
                if "market_close" in item:
                    o["market_close"] = item["market_close"]
            if side == "no":
                if signal:
                    self.state["orders"][-1]["earnings_repeat"] = signal
                no_order = self.state["orders"][-1]
        self.done.add(ticker)
        del self.state["queue"][ticker]
        self.send(no_order)
        self.log(f'quote {ticker} NO bid {no+1}c, mirror YES bid {yes+1}c, spread {100-yes-no}c')

    def strict_mention(self, order):
        return order.get("fill_model") == mention_execution.MODEL or (
            order["rule"] in ("mention_no", "mention_mirror")
            and order["family"] != "sports broadcasts"
            and order["ticker"].partition("-")[0] in self.state.get("non_sports_series", ())
        )

    def mention_fills(self, ticker, orders, now):
        """Recompute from placement to recover late prints, old counters and interrupted polls."""
        start = min(o["placed"] for o in orders) + mention_execution.LATENCY_SECONDS
        ends = [min(now, o.get("market_close") or now) for o in orders]
        try:
            if self.trade_cutoff is None or now - self.cutoff_checked >= 3600:
                cutoff = self.api.get("/historical/cutoff")
                self.trade_cutoff = stamp(cutoff["trades_created_ts"])
                self.cutoff_checked = now
            tape = mention_execution.trade_window(self.api, ticker, start, max(ends), self.trade_cutoff)
            results = [mention_execution.supported_lot(tape, o["side"], o["price"], o["placed"], end)
                       for o, end in zip(orders, ends)]
        except PAPER_DATA_ERRORS as exc:
            for o in orders:
                o.update(polled=now, paper_evidence_error=str(exc))
            self.log(f"paper fill evidence incomplete for {ticker}: {exc}")
            return False
        last_trade = mention_execution.timestamp(tape[-1]["created_time"]) if tape else None
        for o, end, (quantity, when, trade_id) in zip(orders, ends, results):
            was_filled = o.get("filled_at")
            o.update(fill_model=mention_execution.MODEL, size_through=float(quantity),
                     polled=now, seen=max(o["placed"], last_trade or o["placed"]), paper_tape_end=end,
                     status="filled" if when is not None else "open")
            o.pop("paper_evidence_error", None)
            if when is None:
                o.pop("filled_at", None)
                o.pop("fill_trade_id", None)
            else:
                o.update(filled_at=when, fill_trade_id=trade_id)
                if when != was_filled:
                    self.log(f'full paper fill {o["rule"]} {ticker} at {o["price"]}c')
        return True

    def fills(self, ticker, orders, now, final=False):
        if self.strict_mention(orders[0]):
            refreshed = all([self.refresh(o, final=final) for o in orders])
            return self.mention_fills(ticker, orders, now) and refreshed
        trades, cursor = [], ""
        while True:
            page = self.api.get("/markets/trades", ticker=ticker, min_ts=int(min(o["seen"] for o in orders))-1, limit=1000, cursor=cursor)
            trades += page.get("trades", [])
            cursor = page.get("cursor")
            if not cursor or not page.get("trades"):
                break
        for o in orders:
            found = rules.prints(trades, o["side"], o["price"], o["seen"])
            o.update(polled=now, seen=found["latest"], size_through=o["size_through"]+found["size_through"])
            if o["status"] == "open" and found["filled_at"]:
                o.update(status="filled", filled_at=found["filled_at"])
                self.log(f'fill {o["rule"]} {ticker} at {o["price"]}c')
        return all([self.refresh(o, final=final) for o in orders])

    def settle(self, ticker, orders, now):
        try:
            m = self.api.get(f"/markets/{ticker}").get("market", {})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404 or not self.strict_mention(orders[0]):
                raise
            m = self.api.get(f"/historical/markets/{ticker}").get("market", {})
        strict = self.strict_mention(orders[0])
        close = None
        if strict and m.get("close_time"):
            try:
                close = mention_execution.timestamp(m["close_time"])
            except (TypeError, ValueError, OverflowError):
                pass  # The close bounds the simulated tape. A confirmed account settlement can still be graded.
        for o in orders:
            o["checked"] = now
            if close is not None:
                o["market_close"] = close
        try:
            value = float(m["settlement_value_dollars"])
        except (KeyError, TypeError, ValueError):
            return
        if m.get("status") not in ("finalized", "settled") or not m.get("settlement_ts"):
            return
        if strict:
            if not 0 <= value <= 1 or stamp(m["settlement_ts"]) > now:
                return
            refreshed = True
            cash_changed = False
            for o in orders:
                if not self.refresh(o, final=True):
                    refreshed = False
                    continue
                live = o.get("live") or {}
                if "order_id" in live:
                    payout = value if o["side"] == "yes" else 1-value
                    pnl = live["filled"]*payout-live["cost"]-live["fees"]
                    cash_changed |= pnl != live.get("pnl")
                    live["pnl"] = pnl
            if cash_changed:
                self.save()  # Exchange cash and existing risk limits are independent of paper-tape availability.
            if close is None:
                for o in orders:
                    o["paper_evidence_error"] = "settled listing has no valid actual close time"
                return
            if not self.mention_fills(ticker, orders, now) or not refreshed:
                return
        elif not self.fills(ticker, orders, now, final=True):
            return
        for o in orders:
            live = o.get("live") or {}
            if not strict and "order_id" in live:
                live["pnl"] = live["filled"]*(1-value)-live["cost"]-live["fees"]
            o["payout"] = value if o["side"] == "yes" else 1-value
            if o["status"] == "filled":
                fee = 0
                if strict:
                    try:
                        event = o["event"]
                        if event not in self.event_fees or now - self.event_fees[event][0] >= 3600:
                            self.event_fees[event] = (now, mention_execution.fee_terms(self.api, event))
                        fee = mention_execution.maker_fee_cents(self.event_fees[event][1], o["filled_at"], o["price"])
                    except PAPER_DATA_ERRORS as exc:
                        o["paper_evidence_error"] = str(exc)
                        continue
                    o["maker_fee_cents"] = fee
                o["net"] = rules.net(o["price"], o["payout"], taker=False) - fee
            o["status"] = "settled" if o["status"] == "filled" else "expired"
        self.log(f'settle {ticker} value {value}')

    def step(self, now=None):
        """Do the most urgent single job: quote, then check fills, then settlements, then keep sweeping."""
        now = now or time.time()
        waiting = defaultdict(list)
        for o in self.state["orders"]:
            if o["status"] in ("open", "filled"):
                waiting[o["ticker"]].append(o)
        fresh = [t for t, item in self.state["queue"].items() if now >= item["look_at"]]
        due_fill = [t for t, group in waiting.items()
                    if now-min(o["polled"] for o in group) > (WIDE_FILL_POLL if extra(t) else FILL_POLL)]
        due_settle = [t for t, group in waiting.items()
                      if now-min(o["checked"] for o in group) > (WIDE_SETTLE_POLL if extra(t) else SETTLE_POLL)]
        if "non_sports_series" not in self.state:
            self.sweep(now)
        elif fresh:
            self.quote(fresh[0], now)
        elif due_settle:
            ticker = min(due_settle, key=lambda t: min(o["checked"] for o in waiting[t]))
            self.settle(ticker, waiting[ticker], now)
        elif due_fill:
            ticker = min(due_fill, key=lambda t: min(o["polled"] for o in waiting[t]))
            self.fills(ticker, waiting[ticker], now)
        else:
            self.sweep(now)
        self.save()


def summary(orders):
    groups = defaultdict(list)
    for o in orders:
        groups[(o["family"], o["rule"])].append(o)
        if o["family"] == "sports broadcasts":         # lost in the holdout: YES was underpriced there
            continue
        groups[("all non-sports", o["rule"])].append(o)
        # Where the edge sat in both research periods: mid-priced words and wide books.
        mid = o.get("yes_mid")
        if mid is None:
            # Both legacy bids were one cent inside the book on their own side.
            side_mid = o["price"] - 1 + o["spread"] / 2
            mid = side_mid if o["side"] == "yes" else 100 - side_mid
        if LIVE_YES[0] <= mid <= LIVE_YES[1]:
            groups[("non-sports, YES 20-80c", o["rule"])].append(o)
        if o["spread"] >= 10:
            groups[("non-sports, spread 10c+", o["rule"])].append(o)
    out = {}
    for (name, rule), rows in sorted(groups.items()):
        done = [o for o in rows if o["status"] in ("settled", "expired")]
        won = [o for o in done if o["status"] == "settled"]
        row = dict(orders=len(rows), finished=len(done), fills=len(won), events=len({o["event"] for o in rows}))
        if done:
            row["fill_rate"] = len(won)/len(done)
        if won:
            nets = [o["net"] for o in won]
            row.update(net_cents=mean(nets), ci95=interval(nets), win_rate=mean(o["payout"] for o in won),
                       return_on_price=sum(nets)/sum(o["price"] + o.get("maker_fee_cents", 0) for o in won))
        unfilled = [100*o["payout"]-o["price"] for o in done if o["status"] == "expired"]
        if unfilled:
            row["unfilled_would_have_made_cents"] = mean(unfilled)
        out[f"{name} | {rule}"] = row
    return out


def report(out=OUT):
    vocabulary.report(out)
    file = Path(out)/"mentions.json"
    if not file.exists():
        print("No mention markets recorded yet.")
        return {}
    state = json.loads(file.read_text())
    table = summary(state["orders"])
    print(f'{len(state["orders"])//2} mention markets quoted; {len(state["queue"])} waiting for a usable book; '
          f'{len(state["series"])} mention series watched')
    legacy = sum(o["rule"] in ("mention_no", "mention_mirror") and o["family"] != "sports broadcasts"
                 and o["ticker"].partition("-")[0] in state.get("non_sports_series", ())
                 and o["status"] in ("settled", "expired") and o.get("fill_model") != mention_execution.MODEL
                 for o in state["orders"])
    if legacy:
        print(f"{legacy} completed regular non-sports orders in these totals used the legacy first-print rule.")
    print("Target from research: the NO side nets above +1.5c a fill and beats the mirror, judged after about 300 fills over 30+ events.")
    sent = [o for o in state["orders"] if "order_id" in (o.get("live") or {})]
    if sent:
        closed = [o["live"] for o in sent if "pnl" in o["live"]]
        paid = sum(l["cost"]+l["fees"] for l in closed)
        comparable = [o for o in sent if "pnl" in o["live"] and o["status"] in ("settled", "expired")
                      and o.get("fill_model") == mention_execution.MODEL and not o.get("paper_evidence_error")]
        agree = sum((o["live"]["filled"] >= 1) == (o["status"] == "settled") for o in comparable)
        print(f'LIVE: {len(sent)} real NO bids, {sum(o["live"]["filled"] > 0 for o in sent)} with fills, {len(closed)} settled: '
              f'paid ${paid:.2f}, profit ${sum(l["pnl"] for l in closed):+.2f}'
              +(f' ({sum(l["pnl"] for l in closed)/paid:+.1%})' if paid else "")
              +f'; whole-contract fills agree on {agree} of {len(comparable)} strictly replayed finalized orders')
    for name, r in table.items():
        line = f'  {name:48} orders {r["orders"]:4} finished {r["finished"]:4} fills {r["fills"]:4} events {r["events"]:3}'
        if "net_cents" in r:
            line += (f'  fill rate {r["fill_rate"]:.0%}  won {r["win_rate"]:.1%}  return {r["return_on_price"]:+.1%}  '
                     f'net {r["net_cents"]:+.2f}c {r["ci95"] or ""}')
        if "unfilled_would_have_made_cents" in r:
            line += f'  unfilled would have made {r["unfilled_would_have_made_cents"]:+.1f}c'
        print(line)
    repeat = earnings.trial_summary(state["orders"])
    if not repeat:
        print("  Earnings repeat | awaiting first forward observation")
    for status, r in sorted(repeat.items()):
        line = f'  Earnings repeat | {status} | {r["quoted"]} words across {r["calls"]} calls'
        if r["finished"]:
            label = "paper" if status == "paper entry" else "skipped signal replay"
            line += (f', {r["finished"]} finished, {r["fills"]} fills, {label} ${r["repeat_cents"]/100:+.2f}, '
                     f'always YES ${r["yes_cents"]/100:+.2f}, always NO ${r["no_cents"]/100:+.2f} '
                     '(one contract per word, 1c per fill)')
        print(line)
    return table


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("run", "report"))
    parser.add_argument("--hours", type=float, default=24)
    parser.add_argument("--every", type=float, default=4, help="seconds between requests")
    parser.add_argument("--dir", default=str(OUT))
    parser.add_argument("--live", action="store_true", help="also place real NO bids on the production account")
    parser.add_argument("--live-rules", nargs="+", choices=LIVE_NO_RULES, default=LIVE_NO_RULES,
                        help="NO rules allowed to submit real orders")
    parser.add_argument("--contracts", type=int, default=3, help="contracts per real order")
    parser.add_argument("--max-exposure", type=float, default=25, help="dollars in unsettled real orders")
    parser.add_argument("--max-loss", type=float, default=15, help="settled real loss in dollars that stops new orders")
    parser.add_argument("--no-wide", action="store_true", help="skip polling/quoting Netflix & reality TV (wide_no/wide_mirror) series")
    args = parser.parse_args()
    if args.command == "report":
        report(args.dir)
        return
    with ledger_writer(Path(args.dir)/"mentions.json"):
        run(args)


def run(args):
    broker = None
    if args.live:
        broker = Broker(args.contracts, args.max_exposure, args.max_loss, args.live_rules)
        print(f"LIVE ({', '.join(broker.rules)}): real NO bids on the production account, balance ${broker.balance():.2f}; {args.contracts} contracts an order, "
              f"at most ${args.max_exposure:.0f} unsettled, stop after ${args.max_loss:.0f} lost", flush=True)
    book, stop = Mentions(Api(per_second=1/args.every), args.dir, broker, include_wide=not args.no_wide), time.time()+args.hours*3600
    while time.time() < stop:
        try:
            book.step()
        except (httpx.HTTPError, RuntimeError, KeyError, ValueError, TypeError) as exc:
            book.log(f"step skipped ({type(exc).__name__}: {str(exc)[:120]})")
            time.sleep(10)


if __name__ == "__main__":
    main()
