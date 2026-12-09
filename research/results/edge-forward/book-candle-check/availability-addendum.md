# Delayed publication and endpoint cross-check

Written December 8 at 19:53 UTC after the first matched-candle responses. That read returned 17 preceding NBA candles for 59 direct books and zero preceding candles for both previously excluded mentions batches. No new collector targets are added.

At or after 20:22 UTC repeat the seven exact two-minute query specifications and save the new HTTP receipts independently. Compare presence/absence, quote changes and revisions for identical candles. Keep both vintages. Count prior and containing candles separately. The passing of another half hour tests for reporting lag; later publication outside these two reads remains possible.

For each of the five source groups select the lexically first ticker missing a preceding candle in the first read, tied by earliest direct receipt. Call the single-market candle endpoint for that ticker across the preceding 60 minutes and containing minute. Verify the exact prior and containing candle against the batch response. Find the last actual candle ending by the book receipt within the hour and report its age in seconds and last bid/ask. Exclude synthetic candles. These wider windows diagnose missing data and cannot backfill freshness or position size in the registered strategies. Each source group counts its original observations and multiple timestamps for the same market separately.
