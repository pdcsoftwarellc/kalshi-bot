# November 21 rule review

All amounts below are simulated net dollars for one contract per entry, held to settlement. A missed fill earns zero. All comparisons use the same eligible games or calls on both sides. The fee allowance rounds the multiplier-one quadratic fee up to a whole cent per fill, including 1¢ for a resting order. Historical quotes lack displayed size. A subsequent qualifying trade strengthens execution evidence but cannot establish our queue position or available scale. [Kalshi fees](https://kalshi.com/docs/kalshi-fee-schedule.pdf) · [Candlesticks](https://docs.kalshi.com/api-reference/market/batch-get-market-candlesticks) · [Public trades](https://docs.kalshi.com/api-reference/market/get-trades)

## Men's college basketball

At ten minutes before the scheduled tip, pick the 35–50¢ underdog using the median of at least ten usable minute closes in the last fifteen minutes, each with a spread of at most 4¢. Freeze the cheaper of the two equivalent team-market asks, provided it is within 2¢ of the median. The early entry pays the ask one minute later if it is still within that limit. This approximates the live rule, which uses polling, game status, consecutive observations and displayed size. Historical milestone times can reflect schedule revisions.

| Rule | Nov 1–11, 41 games | Nov 12–18 holdout, 42 games | Nov 19–20, 25 previously monitored games |
| --- | ---: | ---: | ---: |
| Early ask | +$3.07 | +$2.74 | +$1.50 |
| Early ask only when the favourite's named market attracts ≥60% of volume | +$2.89 | +$0.54 | −$0.47 |
| Bid 1¢ below the original ask, cancel three minutes before tip | +$0.33 | +$0.62 | +$1.23 |
| Same bid, then take two minutes before tip within the original limit | +$2.46 | +$4.65 | +$0.51 |
| Wait until two minutes before tip, then take within the original limit | +$2.39 | +$4.62 | +$0.49 |

The early quote filled on 38 holdout games and the late quote on 34. Both bought 32 of the same games. Better prices on those 32 added just **3¢ total**. The remaining **$1.85** of the apparent $1.88 timing gain came from which games filled. On Nov 19–20, delaying entry missed two winning early bets and gave back $1.01.

For an independent execution check, require a regular same-side buyer to print at or below the quoted ask, for at least one whole contract, between two and 60 seconds after that quote. We charge the full quoted ask. In the holdout the early and late rules each had 15 corroborated fills, returning −$0.36 and +$1.73. Across all 108 games the late-minus-early gain was **$0.50 total**, or **0.46¢ per eligible game**, with a 95% day-resampled interval of **−4.61¢ to +4.91¢**. The 18 game days offer limited information about different regimes. Requiring a subsequent buyer also changes which entries qualify.

The favourite-volume test measures which *named team market* received contracts in the previous 20 minutes. Both YES and NO trades contribute. A minimum of 30 contracts was required. We chose 60% among 60%, two-thirds and 75% using only the Nov 1–11 training period. The filter dropped $2.20 relative to the early rule on the holdout and $1.97 on the following two days.

## Women’s college basketball

We transferred the plain 35–50¢ early underdog entry to the women’s league using the same date range, price cap, two-book routing and quote requirements. Seventeen games qualified. Twelve quote-based buys earned $1.63, but just two had a corroborating buyer in the following minute. Those two returned **+$0.10 total**. There were 740 games with insufficient pregame quotes. The modest result and thin coverage give little support for deploying this extension.

## Earnings-call vocabulary

At 20:00 UTC on the day before the dated call, match each exact word or phrase to the same issuer's most recent earlier dated call. Its previous result must already have settled. Use at least four terms with contemporaneous two-sided quotes and spreads of 2–20¢. Add their YES midpoints to estimate the number of phrases the market expects. If that differs from the prior count by at least 1.5, pick one phrase. When the market expects more, buy NO on the previously absent phrase with the highest current YES midpoint. When it expects fewer, buy YES on the previously present phrase with the lowest midpoint.

Fix the bid 1¢ above the same-side decision bid. At 21:00 UTC, post only if it would still rest. Cancel at midnight UTC or earlier market close. A corroborated maker fill requires an ordinary opposite-side aggressor of at least one contract strictly through our price, starting two seconds after posting. The alternative taker test pays the 21:00 ask if it stays at or below the original ask. Its stricter execution check requires a same-side buyer at or below that ask in the next five minutes. The control averages buying one uniformly chosen repeat phrase on the very same call under the same candle assumptions.

The primary panel comprises 147 series outside the earlier 64-series repeat-phrase study and five locally recorded issuers. From October 1 through November 20, 83 dated calls were available, 55 had enough matched quotes, and 14 triggered. All 55 eligible calls passed the existing S&P 500 regime guard. This sample gives no estimate of performance during a sustained bear market. The guard uses only closes preceding each decision date. [S&P 500 closes from FRED](https://fred.stlouisfed.org/series/SP500)

On 14 signals the resting rule earned **+$1.04** on three tape-corroborated fills. Those fills were NO on McDonald's “Monopoly” (+84¢), Morgan Stanley's “Private Credit” (+55¢), and Wingstop's “Lemon Pepper” (−35¢). The matched random-word control returned −4¢ in expectation using candles. The 95% issuer-resampled interval for the candidate was **−5.0¢ to +23.4¢ per signal**. Buying at the displayed ask produced +54¢ on 13 fills. Only one of those 13 had a qualifying same-side print in the five-minute window.

Separating by direction after looking at the primary results exposed a candidate for replication. All three resting fills came from five calls where the market forecast more phrases. Across the nine calls where it forecast fewer, no resting bid filled and buying the ask lost $1.46.

We then applied the same threshold and ranking to the separate 64-series panel previously used to test general phrase repetition. Of 35 dated calls, 24 qualified. Two forecast more phrases and two forecast fewer. One more-phrases resting bid filled, NO on Talen Energy's “Amazon”, earning 52¢. Combined, the more-phrases version had **seven signals, four corroborated one-contract fills, three wins and +$1.56**. The descriptive 95% interval was **−7.1¢ to +51.3¢ per signal**. A uniformly chosen repeat term on those same seven calls earned 4¢ total in expectation on the candle model. All seven directional taker entries lacked a qualifying public buy in the five-minute check. The panel comparison reuses calendar dates and the directional split was chosen after seeing the primary results.

For a prospective test, freeze the more-phrases rule and the existing market-wide guard. Record every qualifying call, the bid, displayed depth, and one matched random-repeat control at the same timestamp. Score the next 30 qualifying calls once, including misses. A positive after-fee return and a positive paired lower confidence bound would justify a separate sizing review.

## Reproduction

Run these commands from the repository root. Generated results, the cached index history, and event-level ledgers go under `data/processed/november-rule-trials/`. Public exchange responses are cached under `data/raw/cost-research-v1/`. The saved snapshot supports replay after markets roll to the historical API. A fresh download after archival requires using the historical endpoints for the affected periods. Confidence intervals use 5,000 resamples of whole game days or issuer series. They are descriptive and do not adjust for trying multiple hypotheses.

```sh
.venv/bin/python research/november_rule_trials.py sports
.venv/bin/python research/november_rule_trials.py tape
.venv/bin/python research/november_rule_trials.py womens
.venv/bin/python research/november_rule_trials.py earnings
.venv/bin/python research/november_rule_trials.py earnings-repeat-panel
```
