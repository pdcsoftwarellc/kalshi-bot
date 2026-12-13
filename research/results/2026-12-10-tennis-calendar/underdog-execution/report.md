# Which recent-winner underdog bids can we buy?

**No entry filter cleared the year-round paper screen.** Recent trading and a tight spread identified profitable fills in the previously studied matches. In 851 separate matches the combination produced five eligible orders and zero fills. The pre-start recordings gave a clearer picture of execution. Resting bids filled 65 times, lost $1.40 after fees, and usually had a lower quoted midpoint five minutes after the fill.

## At the calendar study’s original entry

Buy the recent winner when their midpoint is 15¢ to below 50¢. Both players’ histories must qualify when the market is 30 minutes old and at the decision. Use the first tight, active minute from 30 minutes to three hours after opening. Post one contract at the bid for 30 minutes. A modeled buy requires a later non-block sell of at least one contract in aggregate strictly below that bid after a two-second posting delay. Hold through settlement, including fractional payouts. All 2026 fills below had known settlements and applicable fees. [Original protocol](../protocol.md) · [Execution study protocol](protocol.md)

| Condition at entry | Earlier 2026 orders / fills | Earlier net / ROI | Separate 2026 orders / fills | Separate net / ROI |
|---|---:|---:|---:|---:|
| Every eligible underdog | 788 / 76 | −$1.35 / −6.0% | 178 / 10 | −$0.40 / −16.6% |
| Spread at most 2¢ | 411 / 43 | −$1.07 / −8.0% | 88 / 5 | +$0.62 / +44.5% |
| At least one contract traded in an earlier minute in the preceding ten minutes | 61 / 24 | +$1.66 / +22.7% | 9 / 1 | −$0.30 / −100% |
| Both conditions, the primary test | 28 / 12 | +$0.72 / +16.7% | 5 / 0 | $0.00 / no capital deployed |

The primary filter initially earned 2.56¢ per order, including misses. Comparable other underdogs from the same tour and 10¢ price band lost 0.55¢ per order. The difference was +3.11¢, with a date-resampled 95% interval of −6.46¢ to +13.07¢. Only four of the five validation orders had comparable controls. All four went unfilled and the controls lost 0.43¢ per order. The spread-only gain on five validation fills fell to −$0.04 when its best date was removed.

The 851 validation matches included 520 men's Challenger, 288 ITF, 29 WTA and 14 ATP matches. The original study had already sampled the remaining eligible main-tour summer and autumn openings, so this test chiefly measures portability to the lower tours. Of 851 matches, 320 had a qualifying quote and 178 satisfied the underdog conditions. Only one primary-filter order appeared in July–September and one in October–December 9. The screen required positive net on 20 fills in each period and a positive result after adding 1¢ per fill. Across the 2025 ATP/WTA sample, four of 108 eligible underdogs passed both conditions, with zero fills. The active-minute-only condition earned $0.19 before fees on two fills from one date. [Validation coverage](validation-coverage.json) · [Detailed results](metrics.json)

## What the displayed sizes told us

For November 21–December 9, we used the first fresh paired market snapshot in the last 30 minutes before the recorded scheduled start while the match was still listed as pending. Of 3,175 distinct matches with this observation, 489 met the player-history condition and 219 also met the price, spread and size requirements. The median displayed bid and ask quantities for those 219 entries were 202 and 140 contracts, respectively. Each of the 219 had at least one contract offered. The sample included 171 ITF and 48 Challenger matches. It shared 32 matches with the calendar samples, with no decision times within 30 seconds. The recorded-book results are a separate test at a different point in a match.

| Displayed book at the decision | Orders | Resting fills | Fill rate | Cost | Net after fees | ROI |
|---|---:|---:|---:|---:|---:|---:|
| All eligible books | 219 | 65 | 29.7% | $18.78 | −$1.40 | −7.5% |
| Bid size at most ask size | 92 | 27 | 29.3% | $8.47 | −$2.09 | −24.7% |
| Bid size greater than ask size | 127 | 38 | 29.9% | $10.31 | +$0.69 | +6.7% |

The smaller-queue group lost $1.03 in November and $1.06 in December. The larger-queue group lost $1.90 after removing its best date. The smaller-queue group trailed tour- and price-matched controls by 2.79¢ per order, with a date-resampled 95% interval of −12.23¢ to +10.77¢.

Five to six minutes after the modeled fill, **34 of 47** observed midpoints were below the paid bid. The median was **3¢ below entry**. The other 18 fills lacked a qualifying follow-up quote. As an exploratory check, we paired filled and unfilled orders by tour, 10¢ midpoint band, proximity to scheduled start and calendar week (within seven days). Each control was used once and checked after the same elapsed time as its filled match. Only nine of 54 pairs had both later quotes. From their initial midpoints, the filled group moved a median −5¢ and the unfilled group 0¢. The median paired difference was −5.5¢. That pattern is consistent with buying into a falling market. The small, selectively observed sample limits how broadly it applies.

Taking the displayed ask with a later supporting trade within 60 seconds cost $2.03 and lost $1.03 on six modeled buys. Only six of 219 orders had a fresh recorded book 2–30 seconds after the decision. All six still offered a full contract at the original ask or better. The other 213 had unknown near-immediate availability. A displayed quote, later trade and queue execution are distinct observations here. [Recorded entries and sizes](recorded-entries.json) · [Kalshi order-book conventions](https://docs.kalshi.com/api-reference/market/get-market-orderbook)

## Could we see the decline before posting?

After observing the post-fill drop, we checked the selected underdog's last recorded bid from one to ten minutes before entry. The previous snapshot had to be fresh, two-sided and at most 5¢ wide. A decline meant the decision bid was at least 1¢ lower.

| Earlier recorded bid | Eligible orders | Fills | Cost | Net | November net | December 1–9 net |
|---|---:|---:|---:|---:|---:|---:|
| Flat, rising or decline under 1¢ | 39 | 10 | $3.12 | +$2.88 | +$0.60 | +$2.28 |
| Fell at least 1¢ | 7 | 2 | $0.55 | −$0.55 | −$0.18 | −$0.37 |
| Earlier snapshot unavailable | 173 | 53 | $15.11 | −$3.73 | −$1.80 | −$1.93 |

The apparent +92.3% return came from ten fills on five dates. Removing the best date reduced the gain to $0.83. Both months were already part of the research when we chose this diagnostic.

We then checked those 173 other matches using the latest tight, positive-volume exchange minute ending one to ten minutes before entry. The cutoff and direction stayed fixed. An earlier bid was recoverable in 50 matches. Of those, **40 bids qualified as flat or rising, 14 filled, and they lost $2.62 on $4.00 spent (−65.5%)**. They lost $0.88 on eight November fills and $1.74 on six December fills. The falling group earned $0.63 on one fill out of ten signals. The other 123 matches still had unknown prior bids.

Where both sources supplied a prior quote, they agreed on direction for 19 of 20 matches. This check uses different events from the original ten fills and a different observation method in the same weeks. The sign reversal removes the case for using a stable bid as a paper rule from this evidence. [Archived earlier bids](pre-start-prior-bids.json) · [Match-level decisions and execution outcomes](decisions.jsonl.gz)

## Reproduction

Run `.venv/bin/python -m research.tennis_underdog_execution score` using the saved match ledgers, raw request caches and recorded books. The `validation`, `books` and `prior-bids` commands rebuild their respective public inputs. Resting fills were independently checked against trade direction, aggregated contract quantity, strict price and posting time. Returns use one contract per match, costs include applicable fees, and no orders were submitted to the exchange. [Research code](../../../tennis_underdog_execution.py) · [Separate validation matches](validation-matches.jsonl.gz)
