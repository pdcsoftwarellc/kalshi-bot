# Tennis rules after a 3–0 ace lead, four second-serve losses, or missed break chances

**One rule merits a prospective paper trial.** At the start of set two, when the first-set loser had more break-point opportunities than the winner, buy the **current market favorite** to win the match. Across 127 qualifying matches, 44 entries had supporting trades. They won 35 times, cost $32.6581 including fees, and earned $2.3419, a **+7.17%** return. Forty-two of the 44 buys were ATP Challenger, and two were WTA Challenger.

Use the first live 0–0 games, 0–0 points snapshot in set two following a first-set snapshot within 60 seconds. Read the break-point opportunity counters at that moment. At the first subsequent winner-market quote within 30 seconds, require both player books to qualify and choose the one with the higher bid/ask midpoint. Skip tied midpoints. Simulate one YES at that player’s own ask and hold through settlement. The first-set winner was also the favorite in 67 of 71 priced matches. Always backing the first-set winner earned only +0.66% on trade-supported entries. [Decision and execution rules](protocol.md) · [Favorite comparison](favorite-comparison.json)

## What the break-chance condition added

| First-set loser’s break opportunities | Eligible matches | Displayed-ask buys / ROI | Trade-supported wins / buys | Net after fees | ROI | November ROI | December ROI |
|---|---:|---:|---:|---:|---:|---:|---:|
| More than the set winner | 127 | 71 / +7.63% | 35 / 44 | +$2.3419 | +7.17% | +0.21% | +18.10% |
| Equal or fewer | 733 | 312 / −2.92% | 122 / 160 | −$5.1099 | −4.02% | +0.13% | −8.22% |

A one-cent higher cost per supported buy left **+$1.9019 (+5.75%)** in the qualifying group. Removing its best entry left +$1.8694. Removing its best date left +$1.2562. The gains were concentrated in December, with +$2.2991 on 17 buys versus +$0.0428 on 27 November buys.

The qualifying group earned +1.84¢ per eligible match. The comparison group lost 0.70¢. The estimated difference was **+2.54¢**, with a whole-date 95% resampling interval of **−1.11¢ to +6.16¢**. This comparison was added after inspecting the original results and uses different matches in the two groups. A fresh paper trial can retain both groups with the same execution assumptions. [All 860 set-start decisions](set-start-comparison.json) · [Public request hashes](set-start-requests.json)

## Six fixed directions

| Side bought | Eligible signals | Displayed-ask buys / ROI | Trade-supported wins / buys | Net | ROI | November ROI | December ROI | ROI with 1¢ extra cost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 3–0 in aces, player with three | 169 | 99 / −1.50% | 26 / 40 | +$1.8512 | +7.67% | +15.71% | −4.83% | +5.91% |
| 3–0 in aces, opponent | 169 | 101 / −9.14% | 17 / 43 | −$1.1216 | −6.19% | −17.66% | +17.13% | −8.36% |
| More break chances, first-set loser | 127 | 71 / −30.42% | 10 / 52 | −$2.9971 | −23.06% | −5.02% | −56.27% | −26.02% |
| More break chances, first-set winner | 127 | 71 / +5.39% | 32 / 43 | +$0.2088 | +0.66% | −6.15% | +11.02% | −0.69% |
| First four landed second serves lost, returner | 60 | 32 / −2.35% | 9 / 14 | −$0.0775 | −0.85% | −4.93% | +8.45% | −2.36% |
| First four landed second serves lost, server | 60 | 32 / −5.27% | 3 / 8 | +$1.4436 | +92.75% | +125.68% | +49.21% | +83.33% |

The three-ace player earned $1.8512 in 40 trade-supported entries, including a $0.4563 loss on 15 December entries. On the same paired books, simply buying the market favorite earned $3.2819 in 40 supported entries. That favorite strategy lost $0.2162 in November and earned $3.4981 in December.

Buying the server who lost the first four landed second serves cost $1.5564 total and paid $3.00 on eight supported buys over six dates. Two winning entries cost just $0.0214 and $0.0640 including fees. The full displayed-ask estimate lost $0.5558 across 32 entries, and December contributed only two supported buys. All six fixed directions had date-clustered 95% intervals for net per eligible match that included zero. [Fixed-rule metrics and date intervals](metrics.json) · [Favorite benchmarks](favorite-comparison.json)

## Price selection fitted in November

The model fits one adjustment to each fact using November outcomes known before December began. It selects a side only when its adjusted match-win probability exceeds the fee-inclusive ask on paired books. With a zero adjustment, the comparison bought zero contracts across the three December cohorts.

| December rule | November training matches | Chosen | Trade-supported wins / settled buys | Net | ROI | Displayed-ask ROI |
|---|---:|---:|---:|---:|---:|---:|
| Three-ace player | 54 | 43 | 9 / 15 | −$0.4563 | −4.83% | −10.48% |
| First-set winner with fewer break chances | 42 | 20 | 10 / 13 | +$1.0709 | +11.99% | +15.25% |
| Server who lost the four points | 19 | 14 | 1 / 2 | +$0.3298 | +49.21% | −28.00% |

The price-filtered first-set winner won 10 of 13 supported December entries on four dates. One extra cent per entry left $0.9409 and removing the best entry left $0.6283. The 95% interval for mean net per eligible December match was −1.25¢ to +5.70¢. The rule chose the market favorite in 19 of 20 selections. On those same 20 opportunities, always buying the favorite earned $1.9809 on 13 supported entries, versus $1.0709 for the price model. [Model and individual December decisions](december-price-test.json)

## Execution and reproducibility

The frozen November 21–December 9 ledger has 356 signals in 306 distinct matches. The three rules were tested separately. One match was still pending at the December 9, 1:28 p.m. Central cutoff and contributed one ace signal and one second-serve signal. The realized results exclude both. ATP Challenger matches supplied 195 of the 204 original selected-side usable quotes. [Frozen coverage ledger](../2026-12-09-tennis-fact-coverage.jsonl)

Each one-contract buy uses the selected player’s first subsequent displayed YES ask within 30 seconds of signal receipt and holds to official settlement. The book must be open and two-sided with a positive bid, ask below $1, and size for one contract. The trade-supported estimate additionally requires at least one non-block YES-aggressor contract in total at the original ask or cheaper in the next 15 seconds, before close. Those later trades are evidence of activity at the price. They cannot be used to decide which orders to submit. All costs use the original ask and applicable dated taker fees. ROI is settled net divided by fee-inclusive cost. Slippage is modeled as one extra cent of cost per entry. [Entry and settlement ledger](events.json) · [Kalshi trade fields](https://docs.kalshi.com/api-reference/market/get-trades) · [Kalshi fee rounding](https://docs.kalshi.com/getting_started/fee_rounding)

Run `.venv/bin/python -m research.tennis_fact_backtest` for the fixed directions, price model and favorite benchmark. Add `--collect` to rebuild the joins. Run `.venv/bin/python -m research.tennis_set_start_control` for the set-start comparison. [Frozen methods](protocol.md) · [Fixed-direction and price replay](../../tennis_fact_backtest.py) · [Set-start replay](../../tennis_set_start_control.py)
