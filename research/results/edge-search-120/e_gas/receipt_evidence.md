# California AAA publication receipts

The source-only replay reconstructs a current and prior calendar-day California regular price on **34 of the 37 dates from November 1 through December 7, 2026**. All 34 pairs have a public receipt no later than their decision. Source prices and changes retain all four published dollar decimals. The December 5, 6 and 7 dates lack an intraday receipt in these archives. Search-indexed official pages show their values, but the crawler exposes only a day-scale time, which cannot establish availability before an intraday close.

| Receipt series | Dates | What the timestamp establishes |
|---|---:|---|
| First-party California and 51-state archive, all-vintage agreement | 31 | Later of the earliest receipts for the two explicitly dated prices |
| Additional independently dated state-vector matches from AAA's national map and GitHub scrapers | 31 | Earlier publication bounds on some days; state-vector corroboration may arrive later |
| Chronological first accepted state update | 34 | Entire decision reproduced using only public-source observations at or before its own timestamp |

The chronological tier first observed a changed price by 04:00 Eastern on two dates, by 05:00 on six, by 06:00 on 11 and by 07:00 on 33. The median observation was 06:05:45 Eastern; the full range was 03:35:41 to 07:01:06. These are archive observation times. Thirty-three first accepted observations came from a changed full state vector and one from an explicitly dated California current/yesterday table.

The raw sources comprise 47 California state pages, 129 all-state summaries, 280 national homepages and 21 independent Common Crawl WARC responses. All 456 Internet Archive bodies were matched to their exact Memento capture timestamp. The Common Crawl extractor verifies the compressed record range, embedded WARC time/URL and content SHA-1 against the public index. All-state summaries and the homepage’s embedded maps include other state prices from the same pages. [AAA California](https://gasprices.aaa.com/?state=CA) · [AAA state table](https://gasprices.aaa.com/state-gas-price-averages/) · [Common Crawl November 2026](https://index.commoncrawl.org/CC-MAIN-2026-47/)

A displayed calendar-date change can precede the price refresh. On November 20 at 08:18 UTC the California page displayed a November 20 date, $5.5105 current and $5.5249 yesterday. Those values repeat the previous day's pair. At 11:05:47 UTC the state summary contained $5.4956 for California. Three days had a different sign for the change inferred from the first date-labeled observation and the first accepted refresh, including the transition between zero and a decrease. The affected dates were November 1, 18 and 20. [Stale California capture](https://web.archive.org/web/20261120081800id_/https://gasprices.aaa.com/?state=CA) · [Refreshed state capture](https://web.archive.org/web/20261120110547id_/https://gasprices.aaa.com/state-gas-price-averages/)

The chronological rule consumes timestamped observations once in ascending order. It requires an already observed previous-day current price. A current state vector advances the date when at least 48 states overlap the previous day and at least one state's value changes. A named California page can advance it when the current value changes and its yesterday field agrees with the previously observed current. The first accepted values remain the simulation input even if later archives disagree. The output separately preserves earlier stale observations, later conflicts, the signed raw-versus-selected difference, source links, full-precision values and the UTC time at which both prices were known. An earliest verified receipt remains an upper bound on availability. It does not prove that the rule captured the first AAA publication.

The GitHub receipt audit linked the exact commit to a successful hosted workflow by checking its parent against the run's starting SHA and checking the commit fell between run start and completion. The workflow completion provides the time bound. Fifty snapshots retained four-decimal observations, comprising 34 gas-tracker and 16 AAAGas workflows. All matched a complete independently dated state-summary vector. Two gas-tracker commits had UTC dates one day later than the actual AAA vector. Bipartisan Policy Center's code rounds to two decimals. Its numbers cannot resolve a full-precision change. The December 5 and 6 gas-tracker and gastax fetch steps failed. The December 5–7 AAAGas jobs failed during Python setup. [gas-tracker pinned scraper](https://github.com/jacobschulman/gas-tracker/blob/74d3c9509007e2bd3af592ae7e3aa8db14cb7659/src/scraper.ts) · [AAAGas pinned scraper](https://github.com/jgreathouse9/AAAGas/blob/2b1199135207e5915da26b14497a0ecbe0093ae3/gas.py) · [gastax rounding](https://github.com/Bipartisan-Policy-Center/gastax/blob/f426126d48558a2b08496f361d1d8ad1e0bc44ae/update_gas_prices.py)

## Offline replay

```sh
python -m research.edge_search_120.e_receipts build
python -m research.edge_search_120.e_receipts build-v2
python -m research.edge_search_120.e_receipts_v3
```

The published source checksums and the July-to-December Git commit lineage are independent of any Kalshi quote or settlement. Use the explicit date key in `receipts_v3.json.gz["by_date"]` after decompressing and loading JSON. The primary chronological receipt is `chronological_official`. The date key resolves to a null receipt when evidence is absent. Version 1 is also frozen separately in `receipts_v1.json.gz` and version 2 in `receipts_v2.json.gz`.
