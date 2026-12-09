# NBA third-quarter points versus made threes

**The scoring relationship held in all 6,063 eligible historical comparisons. The strategy did not demonstrate positive standalone trading returns.** Across the 46 games where the entry signal survived a minute, buying points at every recorded arrival ask would have lost 396.91¢ on 1,196.91¢ of cost (−33.16%). Only four points purchases had corroborating public prints. Their estimated gain was 51.62¢, and removing the best game leaves a 4.67¢ loss. The proposed points-versus-threes rule should be dropped as a standalone candidate for a one-contract paper test.

## What the archive established

The November 21–December 6 sample contains 101 games on 15 fixture dates. Public market listings provided 5,795 points strikes and 6,342 made-threes strikes. The two boards shared 1,267 player/team/game identities. The names, team IDs, strike, settlement terms and open/close times were checked for each comparison. A player needed to have entered by Q3. The NBA and ESPN game clocks agreed on the decision minute in all 101 games, and the arrival minute preceded the recorded start of Q4 in all of them. Their historical game clocks do not establish when a subscriber could first see the quarter totals. [Source reconstruction](source/report.md) · [Market inventory](markets/README.md)

For a player with p points and t made threes after three quarters, finishing with k threes requires at least p + 3(k − t) points if previously credited scoring is retained. Each comparison used an unmet threes target and an unmet points target at or below that bound. The extracted universe contained 6,075 linked pairs. Two services disagreed about which Milwaukee player had made a particular three, so the primary replay excluded nine links involving the two disputed players. Three more links contained a strike that opened exactly at the decision, which missed the strict prior-listing cutoff. The remaining 6,063 pairs all had final exchange payouts. Both contracts paid 100¢ in 313 comparisons covering 287 distinct winning threes contracts in 92 games. Only points paid 100¢ in 1,775 comparisons. Both paid zero in 3,975. These overlapping pairs share games and strikes. [Q3 disagreement evidence](source/vendor-q3-disagreements.json) · [Pair-level settlement and quote ledger](pairs.csv)

## Prices and execution

We applied the 3¢ minimum to the fee-inclusive YES asks at the decision minute and selected the largest observed saving in each game. A qualifying minute required an uncrossed two-sided bar with quote movement or traded volume. The primary replay priced 3,290 of 6,063 pairs at decision. Every game had at least one priceable comparison, and every game had at least one pair lacking complete qualifying decision quotes. Historical rankings therefore apply to the observed pairs. No later pair could replace the original selection. [Frozen rule](protocol.md) · [Independent audit of the quotes](quote-audit/summary.json)

| Historical step | Games |
|---|---:|
| At least one priceable pair | 101 |
| Selected pair saved at least 3¢ | 90 |
| Both selected contracts had qualifying arrival quotes | 63 |
| Lost the 3¢ advantage at arrival | 17 |
| Retained the 3¢ advantage at arrival | 46 |
| Points purchase with supporting public prints | 4 |
| Threes purchase with supporting public prints | 0 |

Of the 27 arrivals without qualifying prices, 11 lacked at least one candle, 12 had stationary two-sided quotes and four had an ask without a valid bid. Both points and threes had to meet the same activity rule. No historical top-of-book quantity was available at the registered times. The corroboration proxy required a full contract of non-block YES-initiated trades at or below the observed ask in the next 15 seconds. An unmatched proxy observation cannot establish what a particular account would have filled. [Game ledger](games.csv) · [Public trade inputs](trades.json.gz)

| Estimate | Points | Threes control | Points minus control |
|---|---:|---:|---:|
| At all 46 retained arrival asks, fee-inclusive net | −396.91¢ | −2,550.64¢ | +2,153.73¢ |
| Only purchases with supporting prints, total net | +51.62¢ | 0¢ | +51.62¢ |
| Same proxy, net per game with a known decision under the archive rule | +0.70¢ | 0¢ | +0.70¢ |
| Same proxy, 1¢ worse execution per filled arm, per known game | +0.64¢ | 0¢ | +0.64¢ |
| Same proxy, remove the best game, per remaining known game | −0.06¢ | 0¢ | −0.06¢ |

The per-game denominator is 74, comprising 11 observed screens without a qualifying selection, 17 observed rejections on arrival and 46 retained pairs. The 27 unavailable arrival decisions remain outside this denominator. The 97.5% whole-date bootstrap interval for both proxy net and proxy improvement was −1.33¢ to +2.75¢ per known game (5,000 draws, 15 game dates). All four supported points purchases occurred in November; two won and two lost. They cost 148.38¢ for a 34.79% conditional return. Brooklyn–Minnesota contributed 56.29¢. The control contributed zero supported fills, so this sample offers no observed matched two-arm execution. [Execution ledger](execution.csv) · [Uncertainty and stress results](execution-summary.json)

## Why the saving appeared

At arrival the median threes spread was 55.5¢, the median points spread was 4¢, and the median apparent saving at the two YES asks was 35.40¢. In a separate diagnostic, buying points YES and buying threes NO at the complementary ask would give at least 100¢ of settlement under the scoring implication. Across all 46 retained signals, none offered a positive margin over the combined entry cost at both decision and arrival. The median arrival cost exceeded that payout floor by 15.66¢. [Complementary-price diagnostic](spread-diagnostic.md)

Kris Murray had nine points and one three at the end of Q3 against the Lakers on November 29. A finish with three made threes implied at least 15 points. The points book was bid 2¢, offered 8¢. The threes book was bid 2¢, offered 89¢. The fee-inclusive ask difference was 81.17¢. Buying threes NO required paying its 98¢ ask, and buying both complementary positions would have cost 106.66¢ including fees. The points contract ultimately won, but neither YES purchase had a qualifying print at arrival. [Individual quotes and settlements](pairs.csv)

## Offline replay

From the main checkout, these commands rebuild both ledgers and summaries from saved inputs and verify the public price receipts. The project Python environment is required.

```sh
cd /Users/hyperionpett/code/kalshi-bot
.venv/bin/python -m research.next_edges.nba_threes_summary
.venv/bin/python -m research.next_edges.nba_threes_spread
.venv/bin/python -m research.next_edges.nba_threes_verify verify
```

The price capture read the Kalshi historical cutoff at run time. The traded and settled windows were in the recent partition at acquisition. It checked 152 batch candle pages and both exact candle minutes via individual endpoints on 12 tickers. All individual results agreed. Dated fees came from the two series, historical fee changes and event overrides. The contract-level fee waiver field was absent in these listings. Both series reported the ordinary quadratic rate and no applicable changes. The dated source uses Kalshi's actual final payout for each grade. [Public request records](candles-requests.json.gz) · [Dated fees](fees.json) · [Kalshi historical endpoints](https://docs.kalshi.com/getting_started/historical_data)
