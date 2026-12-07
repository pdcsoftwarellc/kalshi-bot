# Paper enrollment and existing-rule audit · December 5, 2026

Two new paper workers are running under the logged-in macOS user's launchd. The NBA worker watches official injury updates and teammate points. The weather worker watches the Central Park forecast band. The three existing live college rules were audited from their local exchange-reconciled order records. The live service and its limits were left as configured.

## Paper enrollment

| Rule | Enrollment and execution | Review |
| --- | --- | --- |
| NBA teammate points | First directly observed Questionable-to-Out change at least 35 minutes before tip for a player averaging at least 30 minutes in the preceding ten team games. Select the remaining available leading scorer and the narrow pre-news strike nearest a 50¢ midpoint. Five minutes after receipt, buy one YES if the ask has risen by at most 2¢. The control buys at the same ask without the 2¢ filter. | Recording began December 5. December is for validating joins. January 1–February 28 is sealed in the reporting command until the period ends and pending outcomes settle. The previously specified screen requires 16 fills, positive paired net per eligible game and positive lift both at 1¢ worse and after deleting the best game. Otherwise end the experiment. [Frozen rule and subsequent 90-day criteria](2026-12-02-injury-data-plan.md) |
| NYC forecast band | At 8 a.m. Eastern, use an as-issued Central Park forecast and up to 90 earlier morning forecast errors. Buy one NO on the closed two-degree range containing the forecast when estimated outside probability exceeds the full quoted entry cost by at least five points. Compare with unfiltered NO on the same band-days. | The December 5 decision preceded startup. I chose December 6–February 3 as a 60-calendar-day paper window for this previously shelved idea. Require 16 supported fills, positive paired net and positive lift under both stresses to merit additional paper testing. Otherwise close the trial. [Frozen entry rule](2026-12-02-web-ideas-protocol.md) |

Both workers use public GETs, keep one opportunity per game or station-day, and hold fills to Kalshi's actual settlement value, including fractional settlements. Each arm models one contract. The order expires within 60 seconds of the decision. A fill needs a sized direct book within the cap after simulated arrival, followed by a non-block, opposite-aggressor trade of at least one contract strictly through it. The order, book and trade retain their timestamps. After a restart, a missed decision is never reconstructed from later prices. The new simulations charge the frozen whole-cent-ceiling taker fee, a conservative assumption relative to the exchange's centicent schedule. Matched candidate and control signals share the same execution evidence. [Kalshi's fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf) · [Exchange order book](https://docs.kalshi.com/getting_started/orderbook_responses)

The NBA worker captured the December 5 11:30 a.m. Eastern injury report and sampled books on 102 open points strikes. The roster and ten-game inputs use ESPN's published team box scores, including its minute precision. The NBA receipt baseline begins at startup. Prior days and changes between missed report editions are coverage gaps. The weather worker bootstrapped 90 previous errors, fetched the November-to-present forecast and climate bulletins, and checked archive time against WMO issue time. Its forecast matrix parser matched all 49 daytime-high cells tested against the frozen September 2, October 2 and November 1 extracts. The calibration backfill creates no simulated trades. Neither worker had reached a supported forward fill at setup. [Official injury reports](https://www.nba.com/players/injury-report) · [NWS Central Park matrices](https://api.weather.gov/products/types/PFM/locations/OKX) · [Climate reports](https://api.weather.gov/products/types/CLI/locations/NYC)

Service labels are `com.kalshibot.injury-paper` and `com.kalshibot.forecast-paper`. Each has a separate writer lock, atomic ledger in `data/paper`, log in `logs`, and launch-on-login/crash-restart settings. Read the ledgers with the commands below. The corresponding `run` command is the foreground runner. There is no live execution option. Netflix and Spotify retain the prior cadence and availability decisions. [Worker](../paper/candidate_trials.py) · [December 2 decision](2026-12-02-web-ideas.md)

```sh
.venv/bin/python -m paper.candidate_trials injury report
.venv/bin/python -m paper.candidate_trials forecast report
.venv/bin/python research/current_rule_audit.py report
```

## Existing live trials

Snapshot at **10:32 a.m. Central on December 5**. For each resolved live order, divide the exchange-reported cost and fee by its filled quantity and count one settlement per filled entry. Lift is 100 × (summed settlement / summed fee-inclusive cost − 1). Count a logged risk skip, an explicit rejection and an accepted miss as zero when calculating net per eligible signal. Actual account P&L uses the real quantities. The 95% intervals use 5,000 resamples of whole game dates. The 1¢ stress adds 1¢ to observed all-in cost per fill. The last column removes the best game of each rule. Overlapping paper and live rows cannot be added.

| Rule and decision | Eligible games | Accepted | Filled | Fill / eligible | One-contract net | Real account net | Lift (95% game-day interval) | Net ¢/eligible | Lift +1¢ / without best |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |
| Women's college 15¢ relative dip · strongest, keep small | 33 | 23 | 11 | 33.3% | +$1.27 | +$3.81 | +16.43% (−29.25% to +43.60%) | +3.85 | +14.80% / +12.99% |
| Men's college 35–50¢ underdog · marginal, no increase | 280 | 252 | 252 | 90.0% | +$1.01 | +$5.18 | +0.89% (−11.37% to +12.92%) | +0.36 | −1.29% / +0.34% |
| Men's college 60¢ favorite dip · execution unproven | 22 | 20 | 0 | 0% | $0 | $0 | Undefined | 0.00 | Undefined |

Nine of the eleven filled women's contracts won. Since the November 30 6:23 p.m. Central snapshot, two newly placed orders filled and both won, for +60¢ at one contract per fill. The men's underdog won 115 of 252 overall. Its 34 fills placed after the prior snapshot lost 30¢ and returned −1.97%. All nine men's 60¢ paper fills occurred on the 85 signals before live enrollment (+11.11% across the filled entries). During the 22 live-eligible opportunities both the paper and exchange cohorts had zero fills.

**Execution constraint.** The ledger records 32 insufficient-balance rejections on December 3–4: 20 men's underdogs, ten women's dips and two men's 60¢ dips. Eight additional men's underdogs were skipped at the configured exposure cap. All 252 accepted men's underdog orders filled. The simulator filled all 280 and returned +4.24%. On the 252 accepted games the paper ledger earned $1.016 at one contract per entry and actual normalized execution earned $1.013. The simulator earned another $3.00 on the 20 balance rejections and $1.35 on the eight exposure skips. Those 28 games explain almost the entire gap. These are hypothetical earnings on opportunities the live service missed.

At the time of the audit, the sports worker was scheduled to exit on December 6 at about 1 p.m. Central. At the user's request later on December 5, the sports trader, paper mentions worker and game recorder were reloaded with continuous runtimes. The sports trader also runs the road-underdog paper rule. The two new paper experiments retain their fixed review dates.

A read-only balance check at 11:05 a.m. Central found $0.0160 available on exchange index 3. The market and series metadata for both college basketball series specify that index. The aggregate balance over all indexes was $1,027.1069. The index-specific balance explains the rejected basketball orders at the time of the check. [Kalshi balance endpoint](https://docs.kalshi.com/api-reference/portfolio/get-balance)

## Other existing rules

| Paper rule | Settled outcomes | One-contract finding | Decision |
| --- | --- | --- | --- |
| Non-sports mention NO, 20–80¢ | 175 fills / 182 completed signals, 27 completed events | +7.01% lift, +3.02¢ per signal. YES on the same quoted terms returned −5.61%. NO's date-clustered interval is −11.63% to +26.68%. | Keep the existing paper comparison. Both signs reversed from the November 30 snapshot. |
| NBA late favorite, validated taker | 83 / 83 | +0.83% lift, falling to −0.19% at 1¢ worse. | Paper only. |
| Men's road underdog, 25–34¢ | 5 fills / 29 signals | −39.76% lift and −2.28¢ per signal. The simpler executable-ask comparison lost 36¢ over its 26 settled quotes. | Deprioritize. |
| Gasoline momentum | 4 fills / 12 signals | Flat after fees. The favorite control made 3¢. | Continue to its original 30-fill review. |
| Earnings phrase repeat | 66 fills / 70 completed word signals; 82 quoted over 8 calls | −69¢ after the worker's fee allowance. Always-YES made $2.96 on the paired completed terms. | Deprioritize until there are more calls. |
| Earnings vocabulary | No qualifying calls | Eleven calls below the threshold and eleven lacked sufficient quotes. | Needs qualifying data. |

Earlier live cohorts also fail to justify restarting. The men's and women's 80¢ dips returned −1.66% and −6.25% respectively, and the tennis 10¢ relative dip returned −17.61%. The qualifying tennis 80¢ dip broke even at one contract per filled entry but lost $60 at historical account sizes. The saved result covers all tracked sports rule/tier combinations, non-sports mention arms, the road and gasoline controls where recorded, and the earnings summaries. Paper returns use each original worker's recorded fee convention, including zero assumed maker fee on legacy resting rows. The ledger snapshots are local to this checkout. The aggregated dated results are included for offline review. [Reproducible audit](current_rule_audit.py) · [Dated metrics](results/2026-12-05-rule-audit.json)
