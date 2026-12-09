# December 8 execution review

Continue collecting observations on both original hypotheses. Across two settled mention events, adding the modeled YES orders turned a 165¢ actual NO gain into a 26¢ combined loss. No historical NBA game cleared the fee-inclusive entry threshold, and the Texas power follow-up found no trade within the permitted cost.

## Two completed mention events

Across the ten original first-five AutoZone and Toll Brothers terms, the actual NO orders cost 435¢, returned 600¢ and earned **165¢**. Full public tapes through close support eight strictly-through YES mirror fills. They cost 391¢ and returned 200¢. The combined result was **−26¢**, or **−13¢ per completed event** on 826¢ deployed (−3.15%). Adding the YES mirrors reduced net by 95.5¢ per event relative to the actual NO legs alone. The eight both-filled pairs earned 29¢, and the other two actual NO positions lost 55¢. All ten actual and eight modeled fees were zero.

AutoZone lost 16¢ and Toll Brothers lost 10¢. Execution 1¢ worse on each of 18 filled legs gives −22¢ per event. Removing the better event leaves −16¢ on AutoZone. The YES orders were never submitted, so their account-level fills remain unknown. Depending on which of those unsubmitted orders would have filled at the recorded bids, actual-NO-plus-YES cash spans −112¢ to +317¢ total. Both events were already excluded and settled on the same date. None of the ten terms passed the original prior-volume flow screen or had the original two-sided depth needed to grade the newer rule. [Terminal tape, fixed account projection and term-level replay](mention-accepted-pair-terminal/report.md) · [Earlier archived prefixes](mention-accepted-pair/report.md)

The remaining 22 earlier acknowledged terms belong to five events. At 14:16 Central, 11 NO orders had filled and 11 were still resting. An hourly check follows only these original orders through settlement or December 23 at 00:00 UTC. It compares actual NO cash to the completed public YES mirror and identifies two pairs whose improved bids meet at the same price. These old events have their own ledger. [Settlement follow-through](published/mention-accepted-followthrough/status.json)

## NBA player points

Of 33 historically priceable games, only eight had an apparent 3¢ discount using neighboring midpoints. That fell to two using neighboring YES bids, one after paying the middle ask, and zero after fees. These counts track all eligible strikes within each game. The closest was Kevin Durant 20+ on December 1. The estimate was 61.4731¢ and the ask was 58¢. The 1.71¢ fee left 1.7631¢, and no strike qualified as its matched control. Keep the existing direct-book pilot and original 3¢ threshold. [33-game and 56-triple replay](nba-margin-audit/report.md)

## Texas daily peak

All 47 public trades on the 32 fixed historical strikes were YES-initiated at 99¢. Volume matched the published market totals on every date. At the dated one-contract fee of 0.07¢, even a winning entry at this price would make 0.93¢. The study ceiling is 97¢ all-in. Only seven trades, totaling 6.01 contracts, occurred after the modeled 60-second arrival. None occurred in the first five minutes after arrival. Historical direct books at those times remain missing. [Tape, fees and volume reconciliation](ercot-tape/report.md)

On the six dates with verifiable original forecasts, ERCOT had already projected a remaining-day peak at least 500 MW above the selected threshold 50 minutes before the modeled signal. The projected margin above the strike ranged from 1,417 to 4,794 MW. The other 26 forecasts fell outside the publicly retained catalog. The six releases occurred after the crossing hour had begun, so they establish prior public expectations about the rest of the day. [Original forecast editions and date-level comparison](ercot-forecast/report.md) · [ERCOT forecast product and seven-day display window](https://www.ercot.com/mp/data-products/data-product-details?id=NP3-560-CD)

On December 8 the collector received 21 successful responses during the five-minute window for the 2:20 p.m. Central bulletin. Every response still showed the 1:20 p.m. edition. The first observed 2:20 edition arrived 5 minutes 30 seconds after schedule. That leaves the decision-time source missing. In a separate late check, the rule selected 58,000 MW. Direct books at 2:26:26 and 2:27:27 Central each showed 5,000 contracts bid at 99¢ and zero contracts offered. December 8 was excluded from the 30-day cohort because collection started mid-day. [Publication receipts, direct books and offline replay](ercot/dec8-source-diagnostics/report.md)

At a hypothetical constant 97¢ all-in entry, a binary winner makes 3¢ and a loser costs 97¢. Even perfect predictions would need a displayed fill on at least one-third of eligible days to average 1¢ per day at that entry cost. This arithmetic illustrates the importance of offer availability. The 30-day collector allows lower entry costs and uses each actual settlement value.

## Minute candles and direct depth

The unscored Boston–Atlanta snapshot had 59 displayed one-contract offers. The first archive read contained only 17 preceding-minute candles. In two excluded mentions batches, the direct books showed 51 one-contract offers across 72 observations and the archive returned no preceding candle. All 59 NBA listings received 0.479 seconds before the direct books also indicated a one-contract offer, but the exact ask size agreed on only 49 strikes. For Texas, the listing returned a nominal 100¢ ask with zero size and the direct book returned an empty offer side. A repeat of the same candle requests 30 minutes later reproduced the presence and content of every bar. Individual-market requests agreed with the batch on all five tickers checked. [Source comparison and offline replay](book-candle-check/report.md)

[Current collector status and checkpoints](README.md)
