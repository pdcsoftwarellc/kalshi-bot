# ERCOT source and exchange settlement audit

Kalshi's published expiration value exactly matched the maximum hourly TOTAL in ERCOT's first complete forecast-zone CSV on all 32 operating days from November 5 through December 6, 2026. Each day had 19 strict-above contracts. All 608 published YES/NO outcomes and dollar payouts agreed. Every board contained both YES and NO resolutions, so each date had strikes on both sides of the peak. The largest absolute difference in the two sources' reported peak was 0.00 MW. [Operating-day and strike ledger](ledger.json) · [ERCOT report specification](https://www.ercot.com/mp/data-products/data-product-details?id=NP6-346-CD)

Each first complete file was published at 05:50 Central the next morning, 355 minutes after its board closed. These 32 finals verify the series, operating-day alignment, strict comparison and payout accounting. They cannot tell us the value of an earlier public edition or the price and size available when it arrived. The prospective collector measures those separately.

A separate timing replay substituted the following morning's final hourly rows for the missing intraday vintages. In that calculation the first 500 MW crossing occurred by 07:20 Central on 11 of 32 days and by 10:20 on 16. The earliest was 01:20 and the latest 16:20. Those figures describe the hours a recorder needs to cover. The 32 selected proxy markets had a median lifetime trading volume of just 1.00 contract, and four traded less than one contract over their entire lifetime. Actual preliminary values, market status and displayed offers at the decision times remain unknown. [Timing diagnostic by operating day](timing.json)

The ledger carries source URLs, dates, document IDs and SHA-256 digests for the archived files. The replay uses only Python's standard library. Run the following from the main kalshi-bot checkout to print the summary and reproduce the checked ledger.

```sh
cd research/results/edge-forward/ercot-settlements
python3 ercot_settlement_audit.py --index inputs/ercot_release_clock.json --cache inputs --out /tmp/kalshi-ercot-settlements.json
cmp /tmp/kalshi-ercot-settlements.json ledger.json
python3 ercot_timing_diagnostic.py --index inputs/ercot_release_clock.json --cache inputs --out /tmp/kalshi-ercot-timing.json
cmp /tmp/kalshi-ercot-timing.json timing.json
```
