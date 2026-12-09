# Independent Q3 quote audit

**The frozen rule found a 3¢ fee-inclusive saving at the decision in 90 of 101 games. Its original choice still passed at the next minute in 46 of those 90.** Requiring only two observed YES asks raised the count to 99 games with decision signals. The weaker quote test shows that absent bids hid additional price differences. It does not supply displayed size or fills.

| Quote evidence, 6,063 protocol-eligible pairs | Both priced at decision | Decision pairs saving ≥3¢ | Games with signal | Both priced at arrival | Arrival pairs saving ≥3¢ | Same pair qualified at both times | Original top choice repeated |
|---|---:|---:|---:|---:|---:|---:|---:|
| Positive two-sided quotes, both active | 3,290 | 455 | 90 | 2,419 | 328 | 227 | **46/90** |
| Positive two-sided quotes, including stationary | 3,439 | 469 | 92 | 3,114 | 369 | 273 | 58/92 |
| Two YES asks strictly between 0¢ and 100¢ | 5,668 | 1,232 | 99 | 4,844 | 908 | 744 | 58/99 |

At decision, **763** additional ask-only signals had a missing or zero bid and no locked or crossed bid. On **746** of those, both contracts also had trading volume or an intraminute bid/ask change. Bid absence was their only failure under the strict quote screen. At arrival those counts were 539 and 468. A missing bid on the expensive comparison contract can create a very wide price difference between asks.

The largest strict decision saving was **81.17¢** for Kris Murray in Lakers–Memphis on November 29. His 15-point YES was offered at 8¢ and his three-made-threes YES at 89¢. The respective fees were 0.52¢ and 0.69¢. Both bids were 2¢, making the threes spread 87¢. At arrival, both remained active at 7¢ and 88¢ asks, a saving of 81.28¢. The largest ask-only difference was **94.00¢** on Jarrett Allen’s 25 points versus four threes in Miami–Cleveland the same day. His threes quote had a 97¢ ask and zero bid, then a 98¢ ask and zero bid. Neither example establishes one-lot availability.

The collected list has 6,075 pairs. Two disputed Milwaukee–Detroit Q3 player records account for nine pairs. Of the remaining 6,066, three used a target that opened exactly at the decision clock. Strict opening before the decision gives **6,063**. All 6,063 have observed binary settlements. Points paid more on **1,775**, and the arms tied on **4,288** (3,975 both zero, 313 both one dollar). There were no reversals. The 6,066-pair sensitivity adds three zero/zero ties. None had both decision asks. Their inclusion raises arrival quote coverage by one strict pair and three ask-only pairs, with every signal and repeat count unchanged. The ledger retains all 6,075 and marks both exclusions. [All-pair ledger](pairs.json.gz) · [Counts and ranked examples](summary.json)

The scorer independently reconstructed the 11,714 compact bars on 6,292 tickers from 152 batch-candle replies, verified all 153 response hashes including the cutoff, and checked every requested ticker at the two exact minute ends. Both contracts had a candle for 5,672 protocol pairs at decision and 4,851 at arrival. A strict quote requires 0 < bid < ask < 100, plus bar volume or a change in the high/low bid or ask. The saving equals the threes ask plus its fee less the points ask and its fee, rounded under the dated taker schedule. No trade or settlement was used to rank. A replay of the archived asks supplies no displayed book depth and does not establish when the underlying Q3 statistic first reached a subscriber. [Raw batch verification](raw-batch-check.json)

The standalone archive contains the original plan, listing metadata, fees, bars, request manifest and response bytes. Run from the checkout root.

    .venv/bin/python research/results/nba-threes-history/quote-audit/audit.py --verify-raw
