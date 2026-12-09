# Non-sports market inventory

The December 7, 2026 23:46:17 UTC extract includes market terms, quote windows and distinct trade IDs for the two registered crypto comparisons. Each branch contains its full dated event inventory. The broader listing probe preserves sample rules and up to three example event tickers for each of 20 series. It omits settlement values and prices. The exchange's category filter returned 312 crypto, 1,861 financial and 962 economics series. Some responses included cross-category listings. [Kalshi series](https://docs.kalshi.com/api-reference/market/get-series-list)

| Series considered | Observation from the dated inventory |
|---|---|
| BTC fixed hourly strike and BTC quarter-hour up/down | The rules specify the same final 60 BRTI observations. The previous quarter's exchange publication supplies a checkable opening reference. C1 covers 868 hours with the required markets and a published reference. [Kalshi crypto contracts](https://help.kalshi.com/en/articles/13823838-crypto-markets) |
| BTC and ETH quarter-hour up/down | C2 covers 878 synchronized pairs with both official market definitions. The 888 possible close times per test include scheduled hours with missing listings. |
| BTC five-minute and new BTC threshold | The five-minute series returned no listed events. The new threshold series' first listed event falls on December 8, after the study cutoff. |
| S&P 500 and USD/JPY structures | The S&P quarter-hour rules specify a source hierarchy. The hourly board references a source change. The USD/JPY daily contract uses a Pyth opening value, four decimals and a last-value fallback. Its quarter-hour counterpart specifies a closing value, five decimals and a different fallback. |
| U.S. Treasury and overnight rates | The 10-year Treasury hourly contract uses the previous Pyth one-minute closing yield. The daily contract uses Treasury par yield. The December 7 SOFR market closed at 07:59 ET, one minute before the Federal Reserve Bank of New York's approximate business-day publication time. [New York Fed SOFR](https://www.newyorkfed.org/markets/reference-rates/sofr) |
| California regular gasoline change | KXAAAGASCDCA produced 27 daily events from November 11 through December 7. Every event's recorded trading window included 03:00 ET, AAA's approximate daily update hour. Fifteen dates have positive exchange volume between 03:00 and 04:00 across at least one category. The missing observation is a timestamped release of both precise state prices paired with the live trading status and displayed ask size. The hourly coverage file records volumes and missing candles separately. [AAA publication](https://gasprices.aaa.com/about-aaa/) · [Exchange contract](https://assets.kalshi.com/contract_terms/AAAGASNEW.pdf) |
| Texas daily peak electricity demand | All 32 operating days from November 5 through December 6 had a complete 24-hour first CSV. ERCOT published each one exactly 355 minutes after trading closed. On December 7 the official intraday display showed 19 integrated hourly totals at its 19:20 CT update. Our later receipt preceded the listed closes on all 19 strikes that day. An intraday strategy would need timestamped preliminary totals paired with book depth, first complete CSVs and a revision buffer measured in development. Thirty daily event observations require at least 30 days. [Official forecast-zone CSV specification](https://www.ercot.com/mp/data-products/data-product-details?id=NP6-346-CD) · [Intraday display](https://www.ercot.com/content/cdr/html/actual_loads_of_forecast_zones.html) · [Market rules](https://kalshi.com/markets/kxtxercotpeakd/texas-ercot-peak-electricity-demand/kxtxercotpeakd-26dec05) |

The main checkout's 23,141 cache filenames, the three pinned paper files and the legacy trading database are fingerprinted in owned.json. No target crypto tickers occur in those cache responses or account records. The latest retained historical screen enforces a market-close cutoff of November 19 at 21:00 UTC. The SSD snapshot lists 25,818 files. Its eight named crypto-study paths are scripts. The running recorder had no preserved output in that snapshot. The current tests assign November 1–21 to development, November 22 through the partial December 7 snapshot to temporal holdout, and use UTC close date to separate event clusters. The analysis has no historical account-order overlap for the scored crypto tickers.

Run the cash replays offline from the repository root.

    python -m research.edge_search_120.c_replay both

Each event ledger contains decision time, arrival, sampled quote evidence, print ID where a qualifying print exists, actual settlement where needed, and the control counterfactual. An independent raw-source audit uses the original cached requests and their hashes.

    python -m research.edge_search_120.c_verify both

Public refresh commands read the exchange cutoff. A separate output directory preserves the pinned evidence.

    python -m research.edge_search_120.c1_backfill both --out-dir /tmp/kalshi-c1-refresh
    python -m research.edge_search_120.c2_backfill both --out-dir /tmp/kalshi-c2-refresh

The archived one-minute quotes omit displayed size. Same-side prints corroborate trading in the subsequent 15 seconds. Direct-member cash precision applies to one-contract fees. [Public candles](https://docs.kalshi.com/api-reference/market/batch-get-market-candlesticks) · [Public trades](https://docs.kalshi.com/api-reference/market/get-trades) · [Direct-member fee rounding](https://docs.kalshi.com/getting_started/fee_rounding)


A separate October 25 ETH book sample gave 24 UTC half-hour checkpoints and 48 YES/NO comparisons. Independent recorded depth covered one contract inside the frozen cap in 25 cases. The archive print rule supported 24 of those and identified zero additional cases. On two of the 24, the recorded ask exceeded the archive-priced ask by 1.0¢ and 0.2¢ while staying within the cap. Six comparisons matched the frozen control direction and one had both forms of support. No frozen candidate triggered that day. The latest received depth was at most 0.622 seconds old in all cases. Both sides share each underlying event and the sample spans one date. Run the calibration offline with the following command. [Kalshi Eye October sample](https://huggingface.co/datasets/KalshiEye/kalshi-order-book-sample/tree/1547cd11c706cf932af1620d53b584a8d9cb19eb) · [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)

    python -m research.edge_search_120.c_depth_calibration score

At the two C2 decision checkpoints, the same publisher's BTC and ETH books displayed at least one whole contract on both sides in all 96 observations. Both official quotes matched the received bid and ask in 46 of 48 BTC comparisons and 47 of 48 ETH comparisons. Absolute midpoint errors had medians of zero, with maxima of 2.0¢ for BTC and 0.3¢ for ETH. All 24 decision classifications agreed, including four YES control entries, two NO entries and 18 skips. Both sources produced zero filtered signals. The signal comparison was specified after the October ETH arrival calibration and before retrieving the independent BTC book. [Public sample revision](https://huggingface.co/datasets/KalshiEye/kalshi-order-book-sample/tree/1547cd11c706cf932af1620d53b584a8d9cb19eb)

    python -m research.edge_search_120.c_signal_calibration score

The prospective ERCOT display reached 54,731.93 MW at hour ending 19:00. Under a provisional 500 MW downward-revision cushion, the 54,000 MW contract was the single selected threshold. Both direct books showed a 99¢ YES bid with no YES offer at 01:53:16 UTC and 01:54:18 UTC on December 8. The selected book's receipt delay was 62.286 seconds. Both public batch requests returned books for all 19 active markets. Thirteen had a displayed YES offer of at least one contract somewhere in the book at each check. Later first-complete source values would be needed to measure forecast-zone revisions. Replay the preserved observation offline.

    python -m research.edge_search_120.c_ercot_live score
