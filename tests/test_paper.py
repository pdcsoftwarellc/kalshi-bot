from datetime import datetime, timezone

import pytest

from paper import rules
from paper.trader import LIVE_RULES, Trader, summary

T0 = 1_800_000_000.0


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def trade(ts, yes, count=10):
    return dict(created_time=iso(ts), yes_price_dollars=f"{yes/100:.4f}", no_price_dollars=f"{1-yes/100:.4f}", count_fp=str(count))


def book(yes_bid, yes_ask, size=500):
    return dict(orderbook_fp=dict(yes_dollars=[["0.0100", "9"], [f"{yes_bid/100:.4f}", str(size)]],
                                  no_dollars=[[f"{1-yes_ask/100:.4f}", str(size)]]))


def test_top_of_book_for_both_sides():
    top = rules.top(book(96, 98, 250))
    assert top["yes"] == dict(bid=96, bid_size=250, ask=98, ask_size=250)
    assert top["no"] == dict(bid=2, bid_size=250, ask=4, ask_size=250)
    assert rules.top({})["yes"]["ask"] is None


def test_favourite_needs_a_stable_price_at_ninety():
    steady = [(T0+20*i, 8.0) for i in range(12)]
    assert rules.favourite(steady) == ("no", 92.0)
    assert rules.favourite(steady[:5]) is None                                  # too few quotes
    assert rules.favourite([(t, 85.0) for t, _ in steady]) is None              # favourite below 90c
    assert rules.favourite([(t, 91.0+(i % 2)*5) for i, (t, _) in enumerate(steady)]) is None    # price moving


def test_resting_bid_fills_only_on_a_print_below_it():
    found = rules.prints([trade(T0+5, 80, 7), trade(T0+9, 79, 3), trade(T0-5, 60)], "yes", 80, T0)
    assert (found["touched_at"], found["filled_at"], found["size_through"], found["size_at"]) == (T0+5, T0+9, 3, 7)
    assert rules.prints([trade(T0+5, 81)], "yes", 80, T0)["filled_at"] is None
    assert rules.prints([trade(T0+5, 25)], "no", 80, T0)["filled_at"] == T0+5   # yes 25c is no 75c


def test_nba_leader():
    state = dict(status="inprogress", period=4, home_points=100, away_points=90)
    assert rules.nba_leader("KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-CHA", state) == "no"
    assert rules.nba_leader("KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-LAL", state) == "yes"
    assert rules.nba_leader("KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-CHA", dict(state, period=3)) is None
    assert rules.nba_leader("KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-CHA", dict(state, away_points=100)) is None


def test_net_per_contract():
    assert rules.net(80, 1, taker=False) == 20
    assert rules.net(98, 1, taker=True) == pytest.approx(2-.1372)
    assert rules.net(98, 0, taker=True) == pytest.approx(-98.1372)


class FakeApi:
    """Canned responses keyed by path; tests mutate the attributes between passes."""

    def __init__(self):
        self.listing, self.states, self.books, self.tape, self.settled, self.start = {}, {}, {}, {}, {}, {}

    def get(self, path, **params):
        if path == "/milestones":
            return dict(milestones=[dict(id=f"id-{e}", primary_event_tickers=[e], start_date=self.start.get(e))
                                    for e in self.states])
        if path == "/markets":
            return dict(markets=[m for m in self.listing.values() if m["ticker"].startswith(params["series_ticker"]+"-")])
        if path == "/live_data/batch":
            return dict(live_datas=[dict(milestone_id=i, details=self.states[i[3:]]) for i in params["milestone_ids"]])
        if path == "/markets/trades":
            return dict(trades=self.tape.get(params["ticker"], []))
        if path.endswith("/orderbook"):
            return self.books[path.split("/")[2]]
        return dict(market=self.settled.get(path.split("/")[2], {}))


def market(ticker, bid, ask):
    return dict(ticker=ticker, event_ticker=ticker.rsplit("-", 1)[0], yes_bid_dollars=f"{bid/100:.4f}", yes_ask_dollars=f"{ask/100:.4f}")


def test_tennis_dip_from_pre_match_to_settlement(tmp_path):
    event, ticker = "KXWTAMATCH-26NOV18AAABBB", "KXWTAMATCH-26NOV18AAABBB-AAA"
    api = FakeApi()
    api.listing[ticker] = market(ticker, 92, 94)
    api.states[event] = dict(status="not_started")
    trader = Trader(api, tmp_path)
    for i in range(12):
        trader.step(T0+20*i)
    assert not trader.state["orders"]

    api.states[event] = dict(status="live")
    api.books[ticker] = book(91, 93)
    start = T0+260
    trader.step(start)
    order, relative, deep, *ladder = trader.state["orders"]
    assert [(o["rule"], o["price"]) for o in ladder] == [("tennis_dip_75", 75), ("tennis_dip_70", 70), ("tennis_dip_60", 60)]
    assert (deep["rule"], deep["price"]) == ("tennis_dip_deep", 65)
    assert (relative["rule"], relative["price"]) == ("tennis_dip_rel", 83)
    assert (order["rule"], order["tier"], order["side"], order["price"], order["start"], order["status"]) == \
        ("tennis_dip", "main-draw", "yes", 80, 93.0, "open")

    api.listing[ticker] = market(ticker, 82, 84)                 # near the bid: the tape is read every pass
    api.tape[ticker] = [trade(start+30, 80, 40)]
    trader.step(start+40)
    assert order["status"] == "open" and order["touched_at"] == start+30
    jit = trader.state["orders"][-1]                             # the ask reached 88c: the same bid, placed just in time
    assert (jit["rule"], jit["price"], jit["placed"], jit["status"]) == ("tennis_dip_jit", 80, start+40, "open")

    api.tape[ticker].append(trade(start+50, 78, 25))
    trader.step(start+60)
    assert order["status"] == "filled" and order["size_through"] == 25 and order["size_window"] == 25
    assert jit["status"] == "filled" and ladder[0]["status"] == "open"
    api.tape[ticker].append(trade(start+50+1500, 79, 60))       # a late print: outside the 20-minute window

    del api.listing[ticker]
    api.settled[ticker] = dict(status="finalized", settlement_value_dollars="1.0000", settlement_ts=iso(start+900))
    trader.step(start+1000)
    assert (order["status"], order["payout"], order["net"], order["size"]) == ("settled", 1.0, 20, 85)
    assert order["size_window"] == 25 and ladder[0]["status"] == "expired"

    # A restart reads the same state and does not place a second order for the match.
    again = Trader(api, tmp_path)
    again.step(start+1100)
    assert len(again.state["orders"]) == 7
    row = summary(again.state["orders"])["tennis_dip (main-draw)"]
    assert (row["fills"], row["win_rate"], row["net_cents"], row["dollars_at_clip"]) == (1, 1.0, 20, 17.0)
    assert row["sized_return"] == row["sized_return_window"] == 0.25


def test_tennis_match_already_live_is_skipped(tmp_path):
    event, ticker = "KXWTAMATCH-26NOV18AAABBB", "KXWTAMATCH-26NOV18AAABBB-AAA"
    api = FakeApi()
    api.listing[ticker] = market(ticker, 92, 94)
    api.states[event] = dict(status="live")
    trader = Trader(api, tmp_path)
    trader.step(T0)
    assert not trader.state["orders"] and event in trader.handled


def test_nba_take_and_rest(tmp_path):
    event, ticker = "KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-CHA"
    api = FakeApi()
    api.listing[ticker] = market(ticker, 2, 3)                   # Charlotte (away) trails: the leader is the NO side
    api.states[event] = dict(status="inprogress", period=3, home_points=90, away_points=70, period_remaining_time="1:00")
    api.books[ticker] = book(2, 3, 800)
    trader = Trader(api, tmp_path)
    trader.step(T0)
    assert not trader.state["orders"]                            # third quarter

    api.states[event]["period"] = 4
    trader.step(T0+20)
    take, rest = trader.state["orders"]
    assert (take["rule"], take["side"], take["price"], take["status"], take["size"]) == ("nba_take", "no", 98, "filled", 800)
    assert (rest["rule"], rest["price"], rest["status"]) == ("nba_rest", 97, "open")

    trader.step(T0+40)
    assert len(trader.state["orders"]) == 2                      # one entry per game

    del api.listing[ticker]
    api.settled[ticker] = dict(status="finalized", settlement_value_dollars="0.0000", settlement_ts=iso(T0+600))
    trader.step(T0+700)
    assert (take["status"], take["payout"]) == ("settled", 1.0) and take["net"] == pytest.approx(2-.1372)
    assert rest["status"] == "expired" and "net" not in rest


@pytest.mark.parametrize("fills", [True, False])
def test_nba_rest_window_survives_restart_and_late_poll(tmp_path, fills):
    api = FakeApi()
    event = "KXNBAGAME-26NOV17CHALAL"
    ticker = event+"-CHA"
    api.listing[ticker] = market(ticker, 2, 3)
    api.books[ticker] = book(2, 3)
    api.states[event] = dict(status="inprogress", period=4, home_points=90, away_points=70)
    Trader(api, tmp_path).step(T0)

    trader = Trader(api, tmp_path)
    _, rest = trader.state["orders"]
    assert rest["expires_at"] == T0+180
    api.tape[ticker] = [
        dict(trade(T0-1, 6), taker_side="yes"),
        dict(trade(T0+30, 6), taker_side="no"),                    # buyer of our side
        dict(trade(T0+60, 6), taker_side="yes", is_block_trade=True),
        dict(trade(T0+90, 3), taker_side="yes"),                   # touch at 97c
        dict(trade(T0+180, 6), taker_side="yes"),                  # expires before this print
        dict(trade(T0+200, 6), taker_side="yes"),
    ]
    if fills:
        api.tape[ticker].append(dict(trade(T0+179.5, 6, 4), taker_side="yes"))
    trader.step(T0+250)
    assert rest["status"] == ("filled" if fills else "expired")
    assert rest["size_through"] == (4 if fills else 0)
    assert rest["touched_at"] == T0+90
    row = summary([rest])["nba_rest (validated)"]
    assert row["waiting"] == 0 and "unfilled_win_rate" not in row

    api.states[event]["status"] = "final"                          # still listed, both orders need the same game state
    api.settled[ticker] = dict(status="finalized", settlement_value_dollars="0.0000", settlement_ts=iso(T0+600))
    trader.step(T0+700)
    assert rest["payout"] == 1
    if fills:
        assert (rest["status"], rest["net"], rest["size"], rest["size_window"]) == ("settled", 3, 4, 4)
    else:
        assert rest["status"] == "expired" and "net" not in rest
        assert summary([rest])["nba_rest (validated)"]["hours_funded"] == pytest.approx(0.05)

    legacy = dict(rest)
    del legacy["expires_at"]
    assert len(summary([rest, legacy])) == 2                        # the old until-close rule has its own row


def test_nba_rest_starts_when_the_book_is_observed(tmp_path, monkeypatch):
    api = FakeApi()
    event = "KXNBAGAME-26NOV17CHALAL"
    ticker = event+"-CHA"
    api.listing[ticker] = market(ticker, 2, 3)
    api.books[ticker] = book(2, 3)
    api.states[event] = dict(status="inprogress", period=4, home_points=90, away_points=70)
    api.tape[ticker] = [dict(trade(T0+5, 6), taker_side="yes")]
    clock = [T0]
    get = api.get

    def delayed_read(path, **params):
        if path.endswith("/orderbook"):
            clock[0] += 10
        return get(path, **params)

    monkeypatch.setattr(api, "get", delayed_read)
    monkeypatch.setattr("paper.trader.time.time", lambda: clock[0])
    trader = Trader(api, tmp_path)
    trader.step()
    _, rest = trader.state["orders"]
    assert (rest["placed"], rest["expires_at"], rest["status"]) == (T0+10, T0+190, "open")


class FakeBroker:
    contracts, max_exposure, max_loss, rules = 5, 10, 30, ("tennis_dip", "cbb_dip", "nba_take")
    max_trial = 6
    max_underdog = 6

    def __init__(self):
        self.sent, self.fills = [], {}

    def buy(self, ticker, side, price, count, rest, post_only=False, client_order_id=None):
        self.sent.append((ticker, side, price, count, rest))
        order_id = f"o{len(self.sent)}"
        self.fills[order_id] = 0 if rest else count
        return dict(order_id=order_id, fill_count=str(self.fills[order_id]))

    def queue(self, order_id):
        return 40.0

    def cancel(self, order_id, ticker):
        self.cancelled = getattr(self, "cancelled", [])+[order_id]

    def order(self, order_id):
        filled = self.fills[order_id]
        _, _, _, count, rest = self.sent[int(order_id[1:])-1]
        status = ("canceled" if order_id in getattr(self, "cancelled", [])
                  else "resting" if rest and filled < count else "executed")
        return dict(status=status, filled=filled, remaining=count-filled if status == "resting" else 0,
                    cost=filled*.98, fees=.01 if filled else 0)


def test_live_orders_follow_the_validated_rules_and_limits(tmp_path):
    event, ticker = "KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-CHA"
    api, broker = FakeApi(), FakeBroker()
    api.listing[ticker] = market(ticker, 2, 3)
    api.states[event] = dict(status="inprogress", period=4, home_points=90, away_points=70)
    api.books[ticker] = book(2, 3, 3)                            # only three contracts displayed at the ask
    trader = Trader(api, tmp_path, broker)
    trader.step(T0)
    take, rest = trader.state["orders"]
    assert broker.sent == [(ticker, "no", 98, 3, False)]         # the resting version stays simulated
    assert take["live"]["filled"] == 3 and "live" not in rest
    assert trader.exposure() == pytest.approx(2.94)

    del api.listing[ticker]
    api.settled[ticker] = dict(status="finalized", settlement_value_dollars="0.0000", settlement_ts=iso(T0+600))
    trader.step(T0+700)
    assert take["live"]["pnl"] == pytest.approx(3-2.94-.01)
    assert summary(trader.state["orders"])["nba_take (validated)"]["live"]["simulated_fill_agrees"] == 1

    # A second game would pass the $10 exposure cap only if the first were still open; a STOP file blocks it anyway.
    (tmp_path/"STOP").touch()
    event2, ticker2 = "KXNBAGAME-26NOV17BOSNYK", "KXNBAGAME-26NOV17BOSNYK-BOS"
    api.listing[ticker2] = market(ticker2, 2, 3)
    api.states[event2] = dict(status="inprogress", period=4, home_points=90, away_points=70)
    api.books[ticker2] = book(2, 3, 800)
    trader.known, trader.refreshed = {}, 0
    trader.step(T0+800)
    assert len(trader.state["orders"]) == 4 and len(broker.sent) == 1


def test_small_nba_leads_are_simulated_only_until_the_lead_grows(tmp_path):
    event, ticker = "KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-CHA"
    api, broker = FakeApi(), FakeBroker()
    api.listing[ticker] = market(ticker, 2, 3)
    api.states[event] = dict(status="inprogress", period=4, home_points=90, away_points=87)
    api.books[ticker] = book(2, 3, 800)
    trader = Trader(api, tmp_path, broker)
    trader.step(T0)
    trader.step(T0+20)
    assert [o["tier"] for o in trader.state["orders"]] == ["shadow", "shadow"] and not broker.sent

    api.states[event]["home_points"] = 95
    trader.step(T0+40)
    assert [o["tier"] for o in trader.state["orders"]] == ["shadow", "shadow", "validated", "validated"]
    assert broker.sent == [(ticker, "no", 98, 5, False)]


@pytest.mark.parametrize(("enabled", "trial_budget", "expected"), [
    (("cbb_dip",), 20, [(80, 10)]),
    (("cbb_dip_deep",), .65, [(65, 1)]),
    (("cbb_dip_deep",), .64, []),
    (("cbb_dip_60", "cbb_dip_deep"), 20, [(65, 1)]),
    (("cbb_dip_60", "cbb_dip_deep"), .60, [(60, 1)]),
    (("cbb_dip", "cbb_dip_deep", "cbb_dip_60"), 20, [(80, 10)]),
    (("cbb_dip_60",), .60, [(60, 1)]),
    (("cbb_dip_60",), .59, []),
    (("cbb_dip", "cbb_dip_60"), 20, [(80, 10)]),
])
def test_college_basketball_routes_live_bids(tmp_path, enabled, trial_budget, expected):
    event, ticker = "KXNCAAMBGAME-26NOV18DUKEUNC", "KXNCAAMBGAME-26NOV18DUKEUNC-DUKE"
    api, broker = FakeApi(), FakeBroker()
    broker.rules, broker.max_trial = enabled, trial_budget
    broker.contracts, broker.sizes = 3, {"cbb": 10}
    api.listing[ticker] = market(ticker, 93, 94)
    api.states[event] = dict(status="scheduled")
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    api.states[event] = dict(status="inprogress", period=1, home_points=2, away_points=0)
    api.books[ticker] = book(92, 94)
    trader.step(T0+260)
    assert [(o["rule"], o["tier"], o["price"]) for o in trader.state["orders"]] == \
        [("cbb_dip", "validated", 80), ("cbb_dip_rel", "validated", 83), ("cbb_dip_deep", "validated", 65),
         ("cbb_dip_75", "validated", 75), ("cbb_dip_70", "validated", 70), ("cbb_dip_60", "validated", 60)]
    assert broker.sent == [(ticker, "yes", price, count, True) for price, count in expected]
    trial_cost = sum(price * count / 100 for price, count in expected if price in (60, 65))
    assert trader.exposure("trial") == pytest.approx(trial_cost)
    resumed = Trader(api, tmp_path, broker)
    resumed.step(T0+280)
    assert len(broker.sent) == len(expected)


def test_cbb_dip_deep_allows_explicit_size_override_while_defaulting_to_one():
    from paper.trader import live_size
    broker = FakeBroker()
    broker.contracts = 10
    broker.sizes = {}
    assert live_size(broker, "cbb_dip_deep") == 1
    assert live_size(broker, "cbb_dip_60") == 1
    broker.sizes = {"cbb_dip_deep": 4}
    assert live_size(broker, "cbb_dip_deep") == 4
    assert live_size(broker, "cbb_dip_60") == 1


def test_dip_bid_rests_on_the_underdogs_market(tmp_path):
    event, fav, dog = "KXWTAMATCH-26NOV18AAABBB", "KXWTAMATCH-26NOV18AAABBB-AAA", "KXWTAMATCH-26NOV18AAABBB-BBB"
    api = FakeApi()
    api.listing[fav], api.listing[dog] = market(fav, 92, 94), market(dog, 6, 8)
    api.states[event] = dict(status="not_started")
    trader = Trader(api, tmp_path)
    for i in range(12):
        trader.step(T0+20*i)
    api.states[event] = dict(status="live")
    api.books[dog] = book(6, 8)                                  # buying NO there costs 100-6 = 94c
    start = T0+260
    trader.step(start)
    order = trader.state["orders"][0]
    assert (order["ticker"], order["side"], order["price"], order["ask_when_placed"]) == (dog, "no", 80, 94)

    api.listing[dog] = market(dog, 19, 22)
    api.tape[dog] = [trade(start+30, 21, 12)]                    # the underdog's YES at 21c is the favourite at 79c
    trader.step(start+40)
    assert order["status"] == "filled" and order["size_through"] == 12

    del api.listing[fav], api.listing[dog]
    api.settled[dog] = dict(status="finalized", settlement_value_dollars="0.0000", settlement_ts=iso(start+900))
    trader.step(start+1000)
    assert (order["status"], order["payout"], order["net"]) == ("settled", 1.0, 20)


def test_only_qualifying_tennis_matches_send_real_orders(tmp_path):
    event, fav, dog = "KXWTAMATCH-26NOV18AAABBB", "KXWTAMATCH-26NOV18AAABBB-AAA", "KXWTAMATCH-26NOV18AAABBB-BBB"
    api, broker = FakeApi(), FakeBroker()
    text = "If A wins the A vs B professional tennis match in the 2026 WTA Tokyo Qualification Round 1 ..."
    api.listing[fav], api.listing[dog] = dict(market(fav, 92, 94), rules_primary=text), dict(market(dog, 6, 8), rules_primary=text)
    api.books[fav], api.books[dog] = book(92, 94), book(7, 9)   # NO on the underdog's book costs 93c, a cent cheaper
    api.states[event] = dict(status="not_started")
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    (early,) = trader.state["orders"]                            # the simulated pre-match buy, once
    assert (early["rule"], early["ticker"], early["side"], early["price"], early["status"]) == \
        ("tennis_prematch", dog, "no", 93, "filled")
    assert not broker.sent

    api.states[event] = dict(status="live")
    trader.step(T0+260)
    dip = trader.state["orders"][1]
    assert (dip["rule"], dip["tier"], dip["round"]) == ("tennis_dip", "validated", "qualifying, first round")
    assert broker.sent == [(dog, "no", 80, 5, True)]             # only the 80c bid is real
    assert [o["rule"] for o in trader.state["orders"]][1:] == ["tennis_dip", "tennis_dip_rel", "tennis_dip_deep", "tennis_dip_75", "tennis_dip_70", "tennis_dip_60", "tennis_dip_85"]
    api.listing[dog] = dict(market(dog, 17, 19), rules_primary=text)      # near the bid: the exchange is read each pass
    broker.order = lambda order_id: dict(status="resting", filled=0, remaining=5, cost=0, fees=0)
    trader.step(T0+280)
    assert dip["live"]["queue_first"] == 40
    del broker.order

    api.listing.clear()
    api.settled[dog] = dict(status="finalized", settlement_value_dollars="0.0000", settlement_ts=iso(T0+900))
    trader.step(T0+1000)
    from paper.trader import gaps
    assert gaps(trader.state["orders"])[("tennis, first-round qualifying", "all weeks")]["gap_cents"] == 7.0


def test_nba_stays_simulated_unless_named_as_a_live_rule(tmp_path):
    event, ticker = "KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-CHA"
    api, broker = FakeApi(), FakeBroker()
    broker.rules = ("tennis_dip",)
    api.listing[ticker] = market(ticker, 2, 3)
    api.states[event] = dict(status="inprogress", period=4, home_points=90, away_points=70)
    api.books[ticker] = book(2, 3, 800)
    trader = Trader(api, tmp_path, broker)
    trader.step(T0)
    assert len(trader.state["orders"]) == 2 and not broker.sent


def test_only_first_round_qualifying_counts():
    stage = lambda text: rules.qualifying(dict(rules_primary=f"... in the 2026 ATP Challenger Kobe {text} after a ball ..."))
    assert stage("Qualification Round 1") == "first" and stage("Qualification") == "first"
    assert stage("Qualifying") == "later" and stage("Qualifying Round 1") == "first"   # a plain "Qualifying" is a final
    assert stage("Qualifiers Round Robin") is None               # Billie Jean King Cup team ties
    assert stage("Qualification Round 2") == "later" and stage("Qualification Final") == "later"
    assert stage("Round Of 16") is None and rules.qualifying({}) is None


def test_first_round_qualifying_is_real_on_a_shadow_tour(tmp_path):
    event, ticker = "KXATPMATCH-26NOV18AAABBB", "KXATPMATCH-26NOV18AAABBB-AAA"
    api, broker = FakeApi(), FakeBroker()
    text = "... in the 2026 ATP Paris Qualification Round 1 after a ball ..."
    api.listing[ticker] = dict(market(ticker, 92, 94), rules_primary=text)
    api.books[ticker] = book(92, 94)
    api.states[event] = dict(status="not_started")
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    api.states[event] = dict(status="live")
    trader.step(T0+260)
    assert broker.sent == [(ticker, "yes", 80, 5, True)]


def test_basket_buys_a_basketball_favourite_just_before_the_start(tmp_path):
    event, ticker = "KXNCAAWBGAME-26NOV18UCONNLSU", "KXNCAAWBGAME-26NOV18UCONNLSU-LSU"
    api, broker = FakeApi(), FakeBroker()
    api.listing[ticker] = market(ticker, 6, 8)                   # the listed team is the underdog: favourite is NO at 93c
    api.books[ticker] = book(6, 8, 400)
    api.states[event] = dict(status="scheduled")
    api.start[event] = iso(T0+1000)
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    assert not trader.state["orders"]                            # more than ten minutes before the start
    trader.step(T0+500)
    (buy,) = trader.state["orders"]
    assert (buy["rule"], buy["tier"], buy["side"], buy["price"], buy["band"], buy["status"], buy["size"]) == \
        ("basket_prematch", "wcbb", "no", 94, "93-96", "filled", 400)

    api.states[event] = dict(status="inprogress", period=1, home_points=0, away_points=0)
    trader.step(T0+1010)
    assert [(o["rule"], o["tier"]) for o in trader.state["orders"]][1:4] == \
        [("wcbb_dip", "validated"), ("wcbb_dip_rel", "validated"), ("wcbb_dip_deep", "validated")]
    assert not broker.sent                                       # this broker was not given the women's rule


def test_womens_college_basketball_sends_the_80c_bid_and_volleyball_stays_simulated(tmp_path):
    api, broker = FakeApi(), FakeBroker()
    broker.rules = ("tennis_dip", "cbb_dip", "wcbb_dip")
    tickers = ["KXNCAAWBGAME-26NOV18UCONNLSU-UCONN", "KXNCAAWVMATCH-26NOV18NEBWIS-NEB"]
    for ticker in tickers:
        api.listing[ticker] = market(ticker, 93, 94)
        api.states[ticker.rsplit("-", 1)[0]] = dict(status="scheduled")
        api.books[ticker] = book(92, 94)
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    for ticker in tickers:
        api.states[ticker.rsplit("-", 1)[0]] = dict(status="inprogress", period=1, home_points=2, away_points=0)
    trader.step(T0+260)
    assert {(o["rule"], o["tier"]) for o in trader.state["orders"]} >= {("wcbb_dip", "validated"), ("vball_dip", "simulated")}
    assert broker.sent == [(tickers[0], "yes", 80, 5, True)]


def test_mild_college_basketball_underdog_is_bought_on_paper_before_the_start(tmp_path):
    event, ticker = "KXNCAAMBGAME-26NOV18DUKEUNC", "KXNCAAMBGAME-26NOV18DUKEUNC-DUKE"
    api, broker = FakeApi(), FakeBroker()
    broker.rules = LIVE_RULES
    api.listing[ticker] = market(ticker, 56, 58)                 # the other team is the underdog: NO at about 43c
    api.books[ticker] = book(56, 58, 200)
    api.states[event] = dict(status="scheduled")
    api.start[event] = iso(T0+1000)
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    assert not trader.state["orders"]                            # more than ten minutes before the start
    trader.step(T0+500)
    trader.step(T0+520)
    (dog,) = trader.state["orders"]                              # once, and never a real order
    assert (dog["rule"], dog["tier"], dog["side"], dog["price"], dog["status"]) == ("cbb_underdog", "simulated", "no", 44, "filled")
    assert not broker.sent


def test_nba_dip_and_late_rule_do_not_block_each_other(tmp_path):
    event, ticker = "KXNBAGAME-26NOV17CHALAL", "KXNBAGAME-26NOV17CHALAL-CHA"
    api, broker = FakeApi(), FakeBroker()
    api.listing[ticker] = market(ticker, 6, 8)
    api.books[ticker] = book(6, 8, 500)
    api.states[event] = dict(status="scheduled")
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    api.states[event] = dict(status="inprogress", period=1, home_points=2, away_points=0)
    trader.step(T0+260)
    assert [o["rule"] for o in trader.state["orders"]] == ["nba_dip", "nba_dip_rel", "nba_dip_deep", "nba_dip_75", "nba_dip_70", "nba_dip_60"]
    api.states[event] = dict(status="inprogress", period=4, home_points=100, away_points=80)
    api.listing[ticker] = market(ticker, 2, 3)
    api.books[ticker] = book(2, 3, 500)
    trader.step(T0+280)
    assert [o["rule"] for o in trader.state["orders"]][6:] == ["nba_take", "nba_rest"]


def test_just_in_time_bid_stays_on_paper_beside_a_real_resting_bid(tmp_path):
    api, broker = FakeApi(), FakeBroker()
    broker.rules, broker.max_exposure = ("cbb_dip", "wcbb_dip", "cbb_dip_jit", "tennis_dip_jit"), 100
    tickers = ["KXNCAAMBGAME-26NOV18DUKEUNC-DUKE", "KXNCAAWBGAME-26NOV18UCONNLSU-UCONN"]
    for ticker in tickers:
        api.listing[ticker] = market(ticker, 93, 94)
        api.states[ticker.rsplit("-", 1)[0]] = dict(status="scheduled")
        api.books[ticker] = book(92, 94)
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    for ticker in tickers:
        api.states[ticker.rsplit("-", 1)[0]] = dict(status="inprogress", period=1, home_points=2, away_points=0)
    trader.step(T0+260)
    assert broker.sent == [(tickers[0], "yes", 80, 5, True), (tickers[1], "yes", 80, 5, True)]
    for ticker in tickers:
        api.listing[ticker] = market(ticker, 86, 87)             # the ask reaches 88c in both games
    trader.step(T0+280)
    jit = [o for o in trader.state["orders"] if o["rule"].endswith("_jit")]
    assert [o["rule"] for o in jit] == ["cbb_dip_jit", "wcbb_dip_jit"]
    assert broker.sent[2:] == []                       # one real order per game: the resting bid already holds it
    assert "live" not in jit[0] and "live" not in jit[1]


class FakeStream:
    def __init__(self):
        self.quotes, self.watched = {}, set()

    def watch(self, tickers):
        self.watched = set(tickers)

    def quote(self, ticker):
        return self.quotes.get(ticker)


def test_live_stream_triggers_the_just_in_time_bid_between_passes(tmp_path):
    event, ticker = "KXNCAAMBGAME-26NOV18DUKEUNC", "KXNCAAMBGAME-26NOV18DUKEUNC-DUKE"
    api, broker, stream = FakeApi(), FakeBroker(), FakeStream()
    broker.rules, broker.max_exposure = ("cbb_dip", "cbb_dip_jit"), 100
    api.listing[ticker] = market(ticker, 93, 94)
    api.states[event] = dict(status="scheduled")
    api.books[ticker] = book(92, 94)
    trader = Trader(api, tmp_path, broker, stream)
    for i in range(12):
        trader.step(T0+20*i)
    api.states[event] = dict(status="inprogress", period=1, home_points=2, away_points=0)
    trader.step(T0+260)
    assert stream.watched == {ticker} and len(broker.sent) == 1   # the resting bid; the stream follows its market

    trader.watch(0)                                              # no quote from the stream yet: nothing happens
    stream.quotes[ticker] = (90, 92, T0+261)
    trader.watch(0)                                              # ask 92c: not near
    assert not [o for o in trader.state["orders"] if o["rule"].endswith("_jit")]
    stream.quotes[ticker] = (85, 87, T0+262)
    trader.watch(0)
    trader.watch(0)                                              # fires once
    (jit,) = [o for o in trader.state["orders"] if o["rule"].endswith("_jit")]
    assert (jit["trigger"], jit["price"], jit["ask_when_placed"]) == ("stream", 80, 87) and len(broker.sent) == 1

    api.listing[ticker] = market(ticker, 86, 87)                 # the next pass sees it too: no second bid
    trader.step(T0+280)
    base = trader.state["orders"][0]
    assert base["near_by"] == "stream" and base["poll_near_at"] == T0+280 and len(broker.sent) == 1
    assert stream.watched == set()                               # nothing left to wait for


def test_qualifying_favourite_just_under_ninety_gets_a_paper_bid_only(tmp_path):
    event, ticker = "KXATPCHALLENGERMATCH-26NOV18AAABBB", "KXATPCHALLENGERMATCH-26NOV18AAABBB-AAA"
    api, broker = FakeApi(), FakeBroker()
    api.listing[ticker] = dict(market(ticker, 86, 88), rules_primary="... Kobe Qualification Round 1 ...")
    api.states[event] = dict(status="not_started")
    api.books[ticker] = book(86, 88)
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    api.states[event] = dict(status="live")
    trader.step(T0+260)
    orders = {o["rule"]: o for o in trader.state["orders"]}
    assert {r: (o["tier"], o["price"], o["start"]) for r, o in orders.items()} == {
        "tennis_low_rel10": ("simulated", 77, 87.0), "tennis_low_rel20": ("simulated", 67, 87.0),
        "tennis_dip_low": ("simulated", 80, 87.0)}
    assert not broker.sent


def test_womens_favourite_at_eighty_to_ninety_gets_one_paper_bid_only(tmp_path):
    event, ticker = "KXNCAAWBGAME-26NOV18AAABBB", "KXNCAAWBGAME-26NOV18AAABBB-AAA"
    api, broker = FakeApi(), FakeBroker()
    api.listing[ticker] = market(ticker, 83, 85)
    api.states[event] = dict(status="not_started")
    api.books[ticker] = book(83, 85)
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    api.states[event] = dict(status="live")
    trader.step(T0+260)
    (order,) = trader.state["orders"]
    assert (order["rule"], order["tier"], order["price"], order["start"]) == ("wcbb_low_rel15", "simulated", 69, 84.0)
    assert not broker.sent


def test_trial_rules_send_real_orders_within_their_own_budget(tmp_path):
    event, ticker = "KXATPCHALLENGERMATCH-26NOV18AAABBB", "KXATPCHALLENGERMATCH-26NOV18AAABBB-AAA"
    api, broker = FakeApi(), FakeBroker()
    broker.rules = ("tennis_dip", "tennis_low_rel10", "tennis_low_rel20")
    api.listing[ticker] = dict(market(ticker, 86, 88), rules_primary="... Kobe Qualification Round 1 ...")
    api.states[event] = dict(status="not_started")
    api.books[ticker] = book(86, 88)
    trader = Trader(api, tmp_path, broker)
    for i in range(12):
        trader.step(T0+20*i)
    api.states[event] = dict(status="live")
    trader.step(T0+260)
    live = {o["rule"]: "order_id" in (o.get("live") or {}) for o in trader.state["orders"]}
    # 5 contracts at 77c is $3.85 of the $6 trial budget; the 67c bid would take it past $6; the 80c row stays on paper
    assert live == {"tennis_low_rel10": True, "tennis_low_rel20": False, "tennis_dip_low": False}
    assert broker.sent == [(ticker, "yes", 77, 5, True)]
    assert trader.exposure() == 0 and trader.exposure("trial") == 3.85


def test_rule_size_override_only_changes_the_named_trial(tmp_path):
    broker = FakeBroker()
    broker.contracts, broker.rules = 3, ("wcbb_low_rel15", "cbb_underdog", "cbb_dip_60")
    broker.sizes = {"cbb": 10, "wcbb": 10, "wcbb_low_rel15": 4, "cbb_dip_60": 9}
    broker.max_trial, broker.max_underdog = 20, 20
    trader = Trader(FakeApi(), tmp_path, broker)
    for rule, price in zip(broker.rules, (69, 42, 60)):
        order = trader.order(T0, rule=rule, tier="simulated", kind="rest", event=rule,
                             ticker=rule+"-A", side="yes", price=price)
        trader.send(order)
    assert [order[3] for order in broker.sent] == [4, 3, 1]


def test_underdog_draws_on_its_own_budget():
    from paper.trader import budget_of
    assert [budget_of(r) for r in ("cbb_dip", "wcbb_low_rel15", "cbb_underdog")] == ["proven", "trial", "underdog"]


def test_proven_families_can_have_their_own_size(tmp_path):
    trader, broker = Trader(FakeApi(), tmp_path, FakeBroker()), FakeBroker()
    broker.rules, broker.max_exposure, broker.sizes = ("cbb_dip", "cbb_underdog"), 100, {"cbb": 30}
    trader.broker = broker
    dip = trader.order(T0, rule="cbb_dip", tier="validated", kind="rest", event="E1", ticker="E1-A", side="no", price=80)
    dog = trader.order(T0, rule="cbb_underdog", tier="simulated", kind="take", event="E2", ticker="E2-A", side="yes", price=40)
    trader.send(dip)
    trader.send(dog, available=100)
    assert [s[3] for s in broker.sent] == [30, 5]     # the underdog is a trial rule and keeps the small size


def test_one_real_order_per_game_goes_to_the_higher_ranked_rule(tmp_path):
    trader, broker = Trader(FakeApi(), tmp_path, FakeBroker()), FakeBroker()
    broker.rules = ("cbb_dip", "cbb_dip_jit", "cbb_underdog", "wcbb_dip", "wcbb_low_rel15")
    broker.max_exposure, broker.max_trial, broker.max_underdog = 100, 100, 100
    trader.broker = broker
    common = dict(tier="validated", kind="rest", side="no", price=80)
    dip = trader.order(T0, rule="cbb_dip", event="E1", ticker="E1-A", **common)
    jit = trader.order(T0, rule="cbb_dip_jit", event="E1", ticker="E1-A", **common)
    late_dog = trader.order(T0, rule="cbb_underdog", tier="simulated", kind="take", event="E1", ticker="E1-B", side="yes", price=40)
    for o in (dip, jit, late_dog):
        trader.send(o, available=100 if o["kind"] == "take" else None)
    assert "order_id" in dip["live"] and "live" not in jit and "live" not in late_dog   # the same game: one bet

    dog = trader.order(T0, rule="cbb_underdog", tier="simulated", kind="take", event="E2", ticker="E2-B", side="yes", price=40)
    trader.send(dog, available=100)                  # filled at once, so the dip that follows cannot cancel it
    later = trader.order(T0, rule="cbb_dip", event="E2", ticker="E2-A", **common)
    trader.send(later)
    assert "live" not in later and not dog["live"].get("cancelled")

    low = trader.order(T0, rule="wcbb_low_rel15", event="E3", ticker="E3-A", **dict(common, price=72))
    trader.send(low)                                 # resting, unfilled: the proven dip bid replaces it
    exposure = trader.exposure("trial")
    wdip = trader.order(T0, rule="wcbb_dip", event="E3", ticker="E3-A", **common)
    trader.send(wdip)
    assert low["live"]["cancelled"] and broker.cancelled == [low["live"]["order_id"]] and "order_id" in wdip["live"]
    assert exposure > 0 and trader.exposure("trial") == 0


@pytest.mark.parametrize("after_cancel", ["partial", "still resting", "unconfirmed"])
def test_replacement_requires_confirmed_zero_fill(tmp_path, after_cancel):
    from paper.broker import BrokerError

    broker = FakeBroker()
    broker.rules = ("cbb_dip", "cbb_dip_jit")
    trader = Trader(FakeApi(), tmp_path, broker)
    fields = dict(event="E", ticker="E-A", kind="rest", tier="validated", side="no", price=80)
    first = trader.order(T0, rule="cbb_dip_jit", **fields)
    trader.send(first)
    broker.max_exposure = 4
    read = broker.order

    def reconcile(order_id):
        if after_cancel == "unconfirmed":
            raise BrokerError("temporarily unavailable")
        result = read(order_id)
        if after_cancel == "partial":
            result.update(filled=1, status="canceled")
        else:
            result.update(status="resting")
        return result

    broker.order = reconcile
    for i in (1, 2):
        trader.send(trader.order(T0+i, rule="cbb_dip", **fields))
    assert len(broker.sent) == 1
    assert trader.exposure() == (0.8 if after_cancel == "partial" else 4.0)


def test_game_principal_cap_and_interrupted_submission(tmp_path):
    from paper.broker import BrokerError

    broker = FakeBroker()
    broker.rules = ("cbb_dip", "cbb_dip_jit")
    broker.game_cents = 161
    trader = Trader(FakeApi(), tmp_path, broker)
    fields = dict(event="E", ticker="E-A", kind="rest", tier="validated", side="no", price=80)

    def interrupted(ticker, side, price, count, rest, client_order_id):
        assert count == 2
        saved = Trader(FakeApi(), tmp_path).state["orders"][0]
        assert saved["live"]["pending_id"] == client_order_id
        raise BrokerError("acknowledgement unavailable")

    broker.buy = interrupted
    trader.send(trader.order(T0, rule="cbb_dip_jit", **fields))
    trader = Trader(FakeApi(), tmp_path, broker)
    assert trader.exposure() == 1.60
    trader.send(trader.order(T0+1, rule="cbb_dip", **fields))
    assert "live" not in trader.state["orders"][-1]
    broker.find_order = lambda ticker, client_id: dict(order_id="original", fill_count="1.0")
    first = trader.state["orders"][0]
    trader.recover_submission(first)
    assert first["live"]["order_id"] == "original" and "pending_id" not in first["live"]
    trader.send(trader.order(T0+2, rule="cbb_dip", **fields))
    assert "live" not in trader.state["orders"][-1]


@pytest.mark.parametrize(("alternate_size", "picked"), [(3, "B"), (0.5, "A")])
def test_underdog_routes_equivalent_side_with_tradable_size(tmp_path, alternate_size, picked):
    api, broker = FakeApi(), FakeBroker()
    trader = Trader(api, tmp_path, broker)
    event = "KXNCAAMBGAME-26NOV18AB"
    a, b = market(event+"-A", 56, 58), market(event+"-B", 42, 43)
    trader.pairs[event] = [a, b]
    trader.state["watch"][event] = [[T0+n, 57] for n in range(12)]
    api.books = {a["ticker"]: book(56, 58), b["ticker"]: book(42, 43, alternate_size)}
    broker.rules = ("cbb_underdog",)
    trader.underdog(event, a, T0+20)
    ticker, side, price, count, _ = broker.sent[0]
    assert (ticker, side, price, count) == ((b["ticker"], "yes", 43, 3) if picked == "B" else (a["ticker"], "no", 44, 5))


def test_loss_stop_counts_only_todays_settled_losses(tmp_path):
    from datetime import datetime
    from paper.trader import LOSS_DAY
    noon = datetime(2026, 11, 22, 12, tzinfo=LOSS_DAY).timestamp()
    trader = Trader(FakeApi(), tmp_path, FakeBroker())
    trader.state["orders"] = [
        dict(live=dict(pnl=-48.0), settled_at=noon-13*3600),     # 11pm the evening before: yesterday
        dict(live=dict(pnl=-20.0), settled_at=noon-11*3600),     # 1am today
        dict(live=dict(pnl=5.0), settled_at=noon),
        dict(live=dict(order_id="x")),                            # unsettled: no pnl yet
    ]
    assert trader.realized(noon) == pytest.approx(-15.0)
    assert trader.realized(noon+12*3600+1) == 0                  # just past midnight: a fresh day
