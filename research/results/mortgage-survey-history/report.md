# Wednesday mortgage surveys improved the weekly rate forecast but lost to the baseline at the three observed quotes

**Collect direct books. The historical evidence does not earn a one-contract paper test.** From August 27 through December 3, 2026, adding Wednesday’s MBA change to the previous Freddie Mac rate cut the mean absolute forecast error from 8.64 to 3.93 basis points. On the three weeks with usable arrival quotes, the MBA rule lost an estimated 3.20¢ per priced week and trailed the unchanged-Freddie rule by 12.85¢. Net cents per eligible week remain unknown. Eleven of the 14 selected contracts lack one or both required quote observations. No archived direct book establishes a one-contract purchase on any date.

| Exploratory sample | Weeks | MBA / unchanged mean absolute error (bp) | Paired reduction, descriptive 97.5% interval (bp) | MBA / unchanged correct sides | Quoted pairs | Estimated MBA net / paired improvement per priced week |
|---|---:|---:|---:|---:|---:|---:|
| Full weekly board history | 14 | 3.93 / 8.64 | +4.71 [+0.71, +8.71] | 13 / 6 | 3 | −3.20¢ / −12.85¢ |
| First historical extension, Aug 27–Oct 29 | 10 | 3.90 / 9.10 | +5.20 [+1.70, +9.50] | 9 / 3 | 1 | −29.42¢ / −41.62¢ |
| Previously inspected, Nov 5, 12, 19 and Dec 3 | 4 | 4.00 / 7.50 | +3.50 [−6.25, +11.75] | 4 / 3 | 2 | +9.91¢ / +1.54¢ |

The fixed rule selected one strike per release week from 270 open strict-above strikes across 286 final listings. Each policy buys YES only if its forecast strictly exceeds the same threshold, chosen nearest the prior Freddie first print with ties to the lower strike and then ticker. The two forecasts disagreed on nine weeks. The MBA adjustment reduced absolute error on 12 weeks and increased it on two. Mean signed forecast errors were −1.07 bp for MBA and −4.50 bp for unchanged Freddie. On 13 of 14 weeks the selected threshold exactly equaled the prior rate. Equality settles NO. Rate increases can therefore make the unchanged policy choose an incorrect side even with a small point error.

## Prices and fills

| Freddie release | Strike | Wednesday arrival YES bid / ask | MBA side, one-lot fee, estimated net | Baseline side, one-lot fee, estimated net |
|---|---:|---:|---:|---:|
| Oct 15 | 7.40% | 13¢ / 28¢ | YES, 1.42¢, −29.42¢ | NO, 0.80¢, +12.20¢ |
| Nov 19 | 7.11% | 98¢ / 99¢ | YES, 0.07¢, +0.93¢ | NO, 0.14¢, −2.14¢ |
| Dec 3 | 7.21% | 20¢ / 61¢ | NO, 1.12¢, +18.88¢ | NO, 1.12¢, +18.88¢ |

The three arrival closes imply +9.65¢ per priced week for unchanged Freddie. The candidate spends 209.61¢ including 2.61¢ in fees, loses 9.61¢, and returns −4.58%. The descriptive week-resampled intervals are [−29.42¢, +18.88¢] for candidate net and [−41.62¢, +3.07¢] for paired improvement. Both exact minute bars on all three weeks reported zero traded contracts. Across all 14 selections there were zero public prints strictly after arrival through the next 15 seconds. A zero-volume quoted minute records a closing quote and gives no standing-size guarantee. November 12 had only the required decision quote. The other ten unpriced weeks lacked a valid two-sided quote at both clocks.

Charging each arm a 1¢ worse ask, recomputing fees and assigning zero to the hypothetical Nov 19 candidate purchase at the invalid 100¢ price gives −4.18¢ MBA net and −12.83¢ paired per originally priced week. Charging only the candidate that worse ask gives −13.82¢ paired. Removing the best candidate week, Dec 3, gives −14.25¢ candidate and −19.28¢ paired on the two remaining quotes. The number of supported one-contract fills is zero in every month. Price-only pairs were zero in August and September and one each in October, November and December. The local paper state, mentions, forecast and trader journal contain no overlapping mortgage orders for calibration. Estimating the number of dates needed to detect a 1¢ execution advantage requires a development variance of paired one-lot returns. The historical extension supplied one paired quote and no sized observations.

## Inputs and decision clock

The registration predates examination of the ten additional outcomes and prices. It freezes Wednesday 10:00 a.m. New York time and a 60-second arrival using exact completed minute closes. The previous Freddie first print and MBA conforming 30-year week-over-week change determine the candidate. The public board contains 16 events. The Thanksgiving release moved to Wednesday, November 25, so it supplies the prior for December 3 but is excluded as a target. December 10 lies beyond the archive. The 97.5% intervals resample distinct weeks with replacement, 5,000 times with seed 1207. This is a short historical period with adjacent observations and four previously inspected weeks. The intervals describe this sample and may understate uncertainty under persistent rate regimes.

All 14 Wednesdays have date-labeled original MBA releases and contemporary reports proving the figures public by the 10 a.m. decision, including sources recording the prior value when a given article only states the new level. The ledger’s known-by field is a conservative bound from the corroborating publication/update and any supplementary precision confirmation. The exact historical posting time of MBA’s own website remains unknown. The evidence file retains the distinction. All 16 original Freddie Mac wire releases, including the two extra priors, match their ALFRED release-day vintages. All 14 Kalshi expiration rates and graded binary payouts match the original Freddie release and its strict rule, including the two unchanged results on Oct 15 and Dec 3. [MBA weekly release](https://www.mba.org/news-and-research/newsroom/news/2026/10/07/mortgage-applications-decrease-in-latest-mba-weekly-survey) · [October 14 contemporary rate confirmation](https://www.newsquawk.com/headlines/us-mba-30-year-mortgage-rate-oct09-750-prev-749) · [November 4 contemporary confirmation](https://bloomberg.com/news/articles/2026-11-04/us-mortgage-rates-retreat-for-third-week-while-holding-above-7) · [Freddie Mac December 3 first release](https://www.globenewswire.com/news-release/2026/12/03/3415130/0/en/mortgage-rates-hold-steady-at-7-21.html) · [ALFRED vintages](https://alfred.stlouisfed.org/series?seid=MORTGAGE30US)

The dated strike rules specify the first Freddie Mac print. Generic series metadata also describes an unrelated SOFR contract and was excluded as a source for the outcome definition. The public cutoff for both markets and trades was October 9 at 00:00 UTC. Both historical and recent routes were checked as needed. Per-series and event fee histories showed a direct-member quadratic taker multiplier of one and no event overrides. [Kalshi July 7 fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf) · [Direct-member rounding](https://docs.kalshi.com/getting_started/fee_rounding)

The next regular opportunity at publication of this report is Wednesday December 9 at 10:00 and 10:01 a.m. ET, followed by Thursday’s December 10 release. The missing observation is a timestamped, one-contract direct ask on the selected side at arrival, with its actual fee and resolved payout on that same strike for each policy. A prospective denominator of 14 eligible Wednesdays would take at least 14 regular release weeks. The date of a first supported fill cannot be estimated from this archive.

## Reproduce offline

From the root of the main checkout run the following.

```sh
.venv/bin/python -m research.next_edges.mortgage_survey_history replay
.venv/bin/python -m pytest -q research/next_edges/test_mortgage_survey_history.py
```

The replay code and dated registration are in `research/next_edges/mortgage_survey_history.py` and `research/next_edges/mortgage_survey_protocol.md`. In this result directory, `event-ledger.csv` contains all 14 denominator rows and directions, and `summary.json` gives metrics and date strata. `market-coverage.json` holds quote bars and dated rule text. The two compressed market-input files contain the exchange request responses and receipt provenance. The four previously inspected boards reuse their original captured listings and candle batches. `mba-releases.json` and `source-evidence.json.gz` supply the Wednesday facts, timing and URLs. `freddie-first-releases.json` and `alfred-vintages.json.gz` contain the first-release evidence and vintage CSV responses. `manifest.json` pins inputs and implementation. The original contemporary media responses and source discovery snapshots are retained locally in `data/raw/mortgage-survey-history-v1/`.
