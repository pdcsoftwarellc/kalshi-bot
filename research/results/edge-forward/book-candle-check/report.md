# What the one-minute candle could tell us at the observed book

All 59 Boston–Atlanta player-points strikes had a displayed one-contract YES offer at 18:59:46 UTC on December 8. On the first archive read, only 17 had a candle ending at 18:59:00, the last completed minute. Both closing prices agreed with the direct book on 16. For Onyeka Okongwu 10+, the candle showed a 72¢ ask and the later direct book showed 71¢. The startup observation took place several hours before the frozen signal. It measures data quality only. [Observation ledger](ledger.json) · [Frozen measurement specification](protocol.md)

| Direct sample | Direct book observations | Displayed YES one-lots | Last completed candle present | Containing candle present |
|---|---:|---:|---:|---:|
| Boston–Atlanta NBA startup | 59 | 59 | 17 | 48 |
| First excluded mentions batch | 12 | 12 | 0 | 0 |
| Second excluded mentions batch | 60 | 39 | 0 | 0 |
| December 7 ERCOT 54,000 MW strike | 3 | 0 | 0 | 0 |
| December 8 ERCOT startup 58,000 MW strike | 2 | 0 | 1 | 0 |

The two mentions batches cover 60 unique tickers. Their 72 observations include repeat tickers at different times. All five ERCOT snapshots had an empty offer side. The one preceding ERCOT candle reported a 100¢ ask; the corresponding book showed no offer. Each observation and UTC clock is retained. [Raw request and source manifest](manifest.json) · [Summary by group](summary.json)

The NBA candle that ended **after** the direct observation was present for 48 strikes. It matched both direct prices on 44. Its ask range included the direct ask on all 48. Using these bars at the earlier decision would incorporate up to 14 seconds of later trading. Neither candle provides displayed size. A missing bar leaves both the quote and the ability to execute one contract unknown. The fixed historical strategy requires additional evidence of activity during the completed minute. [Exchange candle specification](https://docs.kalshi.com/api-reference/market/batch-get-market-candlesticks)

The public NBA market listing arrived 0.479 seconds before the 59 direct books. The price matched on 57 bids and 55 asks. Displayed size matched on 51 bids and 49 asks; all 59 listing rows and direct books showed a one-contract offer. For the December 8 ERCOT diagnostic, the preceding listing had a 100¢ YES ask with zero size. The direct book had no ask at all. These are consecutive receipts. Price or size differences could reflect market changes during the interval. [Listing comparison](listings-ledger.json) · [Listing measurement specification](listings-protocol.md)

A second archive read after 20:22 UTC returned exactly the same presence, absences and candle contents across all seven windows. The single-market endpoint agreed with the batch endpoint in all five audited cases. The newest actual candle available before each of the two example mention books was more than 19 minutes old. One was the excluded Adobe term with a directly observed 7¢ spread. Carrying that earlier candle forward would obscure the age of the quote and provide no displayed size. [Comparison of both archive reads](second-read/result.json) · [Frozen recheck](availability-addendum.md)

Use Python 3.11 or newer. From this directory the following commands replay the fixed inputs without network access.

```sh
python3 book_candle_check.py replay --out . --write
python3 book_listing_check.py replay --out .
python3 book_candle_recheck.py replay --out .
```
