# Displayed soccer depth versus the archive fill proxy

The live read-only recorder observed four upcoming default-route markets across 10 ten-minute intervals on December 8 UTC. A one-contract YES purchase was available at the best ask before the signal and remained within a 1¢ price limit at the arrival snapshot in 40/40 comparisons. The archive candle-and-print proxy supported 0/40. These repeated measurements cover four markets on one overnight period. Historical execution and a population fill rate remain unknown.

| Market | Comparisons | Displayed one-contract support | Archive support | Smallest displayed best quantity |
|---|---:|---:|---:|---:|
| KXEPLTOTAL-26DEC12FULBRE-1 | 10 | 10 | 0 | 2089.90 |
| KXEPLTOTAL-26DEC12IPSNEW-1 | 10 | 10 | 0 | 2025.31 |
| KXEPLTOTAL-26DEC12LFCLEE-1 | 10 | 10 | 0 | 2090.02 |
| KXLALIGA1HTOTAL-26DEC09RVCATH-1 | 10 | 10 | 0 | 7.00 |

Direct receipts ran from 2026-12-08T01:05:00+00:00 through 2026-12-08T02:35:00+00:00. Decision responses arrived 1.28–7.93 seconds before the reference minute. Arrival responses arrived 2.07–8.68 seconds after it. The median interval between book receipts was 9.99s. The data contain no standing time guarantee between the two responses.

The four books are match totals or first-half totals. The paired scoreless-score markets were absent from the captured book universe. No route switch, live order or new trading trial followed from this calibration. Across all 40 corresponding post-arrival tape windows, 0 had any trade. 1 had a valid two-sided arrival candle. Zero tape volume excludes fills under the historical joint proxy even when a one-lot was displayed. The A1/A2 routing decisions still selected the same side and instrument in both arms.

The archive probes resample each instrument from two seconds after the reference minute through the next minute. The displayed arrival is the actual response receipt, recorded on each row. The observed data are suitable for checking whether the proxy missed displayed liquidity. Exact fills, cancellations after receipt and historical execution remain unknown. [Market-level timestamps](event_ledger.csv) · [Numerical summary](summary.json)

Rebuild from the portable historical summaries and saved book payloads with `python -m research.edge_search_120.a_calibration_report`. Re-acquiring the archival windows uses `python -m research.edge_search_120.a_calibrate summarize`.
