# Cross-product soccer execution

**Drop both frozen routing rules.** The alternate route never earned the one-cent fee-inclusive discount. Candidate and control therefore selected the same instrument and side on all 290 eligible fixtures. Even perfect historical order books could not create a paired gain on these particular decisions.

| Held-out route | Candidate net ¢/eligible | Paired gain ¢/eligible | 99.375% date-cluster interval, candidate / paired | Eligible / dates | Same fresh minute / switched / supported switched | All candidate fills, Nov / Dec 1–6 | Return on costs | All fills 1¢ worse, absolute / paired* | Delete best absolute event, candidate / paired |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| A1 EPL regulation over 0.5 vs exact 0–0 NO | +0.187 | 0 | [0, +0.759] / [0, 0] | 40 / 11 | 1 / 0 / 0 | 1 / 0 | +8.08% | +0.164 / 0 | 0 / 0 |
| A2 La Liga first-half over 0.5 vs halftime 0–0 NO | 0 | 0 | [0, 0] / [0, 0] | 31 / 12 | 3 / 0 / 0 | 0 / 0 | No deployed cost | 0 / 0 | 0 / 0 |

*Absolute stress worsens every supported fill by 1¢ and recalculates its fee. The registered route comparison worsens switched fills only. Applying equal stress to both copies of the fallback yields the same zero improvement. For A1 the only supported trade was Sunderland–Tottenham on November 29. Both arms paid 92¢ and 0.52¢ in fees for a 100¢ payout. Removing the best **paired** event, with ties broken by ticker, removes a different event and gives +0.192¢ candidate and zero paired per remaining game.

## Quotes, payouts and coverage

The EPL universe contained 140 fixtures. Everton–Chelsea on October 17 listed totals of 2.5 and above. It had no 0.5 target. The La Liga universe contained 152 complete-date fixtures. The October 21 Levante–Bilbao fixture lacked the default total listing. The December 7 La Liga fixture is present in listings and excluded as a partial observation date. Old and recent tiers were joined before deciding coverage. The October 8 market-settlement and trade-time cutoffs used separate route fields. Series fees were quadratic with multiplier 1 across the four series, with no reported series changes or applicable event overrides. The July 7 schedule charges fee plus position cost to the next centicent. [Historical tiers](https://docs.kalshi.com/getting_started/historical_data) · [Fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

The primary signal was the first active, two-sided regular-total minute with a spread of at most 10¢ between 10:00 and 20:00 UTC on the originally listed date. The alternate had to be active in that same completed minute and carry matching event-specific interruption language. The common clock uses the date embedded in the originating event ticker and requires no reconstructed kickoff. Across all held-out decision minutes, the EPL alternate produced no candle on 26 games and an unchanged two-sided candle with no volume on 13. The La Liga counts were 23 and five. The existing live game recorder monitored other series; its heartbeat cannot establish book depth on these markets. When the alternate is missing, the router sends the default. Other hours, later fresher quotes and looser matching are outside the cards.

- EPL development had 99 eligible fixtures on 32 dates. Two matched quotes offered zero fee-inclusive savings. In holdout, 37 of 40 fixtures had compatible listing language. One matched quote offered zero savings, 36 lacked a fresh alternate at that minute and three had different interruption clauses.
- La Liga development had 120 eligible fixtures on 50 dates. Differing event-specific interruption wording precluded switching on all 120. Both arms had three common supported fills and lost 0.994¢ per eligible game. In holdout, 26 of 31 had compatible terms. The three matched alternatives were more expensive by 3.86¢, 0.96¢ and 2.89¢ after fees. Twenty-three fixtures lacked an active matched minute and five had differing interruption language.

For both strategies the taker check used a two-second modeled arrival, a one-cent limit, the worst ask within the following minute and at least one qualifying same-side non-block print through the limit or at it during the specified arrival window. Timestamps and sizes are available on the trade tape. Candle extrema do not reconstruct the two-second order book. A complete tape with zero corroborating volume cannot meet this particular joint proxy. The ledger separately records whether both arrival-minute quotes existed, which happened on 13/40 EPL and 6/31 La Liga holdout fixtures. All 71 holdout trade windows returned complete. The snapshot contained no identifiable direct orders in these four series. A separate overnight calibration showed one contract of displayed depth in 40 of 40 repeated observations across four upcoming default instruments. The archive corroborated zero executions. There was one usable arrival candle and zero qualifying trades. The sample covers four markets on one night. [Read-only calibration and receipt clocks](../a_calibration/report.md)

## Exceptional grades and sample planning

On an ordinarily completed game, the two contracts encode the same score condition. Binding documents differ. For example, a post-kickoff administrative forfeit can make the totals contract follow an awarded score and the exact-score contract follow the on-field score. A prematurely abandoned match can also grade differently or at fair prices. September 16 Levante–Bilbao actually paid 71¢ on first-half total YES and 72¢ on exact 0–0 NO. October 10 Vallecano–Bilbao paid 48¢ on each side. All 71 matched holdout settlement pairs agreed. The same-route decisions excluded actual basis exposure. One later genuinely switched one-lot could face up to 100¢ of adverse payout difference, equivalent to 2.50¢ per EPL intent or 3.23¢ per La Liga intent in cohorts these sizes. [Totals rules](https://assets.kalshi.com/contract_terms/SOCCERTOTALS.pdf) · [Exact-score rules](https://assets.kalshi.com/contract_terms/SOCCEREXACTSCORE.pdf)

Whole-date resampling used 50,000 draws and the eight-slot family error budget. The zero paired intervals describe observed identical actions. Development had no switches, so its measured paired variance gives no estimate of the sample required to detect a future 1¢ improvement. The 30-game and 10-date floors were met in both holdouts; the 16 supported switched-fill floor was missed by 16 in each. The missing observation is a fresh same-minute discounted alternate with one contract of depth after latency. The observed switch rate gives no finite collection horizon. Under the explicitly optimistic assumption that *every* fresh same-minute alternate would meet the discount and fill, holdout supply was one match per 18 calendar days in EPL and three per 18 in La Liga, implying roughly 288 and 96 in-season days to collect 16. The observed fresh quotes all failed the discount.

Previously studied dates through November 18 are exploratory. The local prior-exposure scan found no identifiable later target games in the snapshot's trade/candle objects, paper records and previous analysis outputs. Anonymous single-market candle responses do not establish which symbols an analyst previously saw. The held-out period is retrospective. The frozen cards and ledgers preserve all figures needed to reproduce it.

## Reproduce offline

Run from the repository root with the project virtual environment active.

```sh
python -m research.edge_search_120.a_replay
python -m research.edge_search_120.a_verify
python -m pytest -q research/edge_search_120/a_tests.py
```

The receipts include SHA-256 for 18 replay inputs and outputs. The original public response cache has 606 unique request identities, verifiable with `python -m research.edge_search_120.a_verify --raw-cache`. The archived endpoint encodes bare OHLC decimal strings in dollars; the regression test locks that conversion. The direct-book auxiliary calibration has its own clock and output.
