# December 2, 2026 · NBA halftime rest and NHL overtime-loss recency

**Start zero new paper trials.** Drop the NBA rested-team rule. Keep the NHL rule in the needs-data category without assigning it a paper slot. Across 32 later NHL games it lost $1.92 on $8.92 of one-contract entries. The favorite lost $2.03 on the same opportunities. That 11¢ difference is the only reason the NHL rule escaped the predeclared drop threshold.

The November 30 rule-lift report put the women's college 15¢ relative dip at +10.58% on nine live fills, the men's 35–50¢ underdog at +1.80% on 217 live fills, and the men's 60¢ favorite dip at +11.11% on nine validated paper fills. The last figure is the comparable cohort reported for that live-enabled rule. The two candidates below trade professional game-winner markets. They have zero games in common with those three trials. Earlier NBA work covered fourth-quarter leaders, halftime scoring runs, and entry and exit thresholds. Earlier NHL work included price-only late favorites. Neither comparison answers the fatigue or previous-result question tested here. [November 30 rule lift](../data/processed/rule-lift-2026-11-30-1823.txt) · [NBA thresholds](nba-thresholds.md) · [Halftime run study](basketball_reversion.py) · [Prior NHL results](parallel-round4.md)

## What was tested

| Candidate | Who might misprice what | Observable decision |
| --- | --- | --- |
| NBA rested team | Bettors extrapolating the first half might underprice the second-half cost of playing on consecutive dates. | In a game within eight points at halftime, exactly one team played the previous league date. Verify the prior game's settlement and buy the rested team. Decide at the first whole minute at least two minutes after the first Q2 zero clock. |
| NHL overtime loser | Bettors reacting to the latest W/L might overvalue a regulation winner relative to an opponent that was tied after 60 minutes and lost in overtime or a shootout. | Ten minutes before scheduled puck drop, buy the previous overtime/shootout loser against a previous regulation winner. The current and both prior games must be regular season. Each prior game must be on one of the previous seven league dates and have an already-published Kalshi settlement agreeing with the NHL winner. |

I froze two directional rules, one specification apiece, on December 1 before scoring either period. January 1–March 31 was development. October 20–November 30 was the 42-day chronological holdout. Each rule had one same-game favorite control, one alternative tape check, and two prespecified stress tests. No parameters or directions were selected on holdout profits. Other researchers in this repo have examined the same markets and some of the same games. These results are **exploratory**. [Frozen protocol](2026-12-01-game-edges-protocol.md)

The paper screen required positive development net, 12 later fills, an in-season rate of at least eight per month, positive later lift with either stress, and positive incremental later cents per signal versus the favorite. A candidate with 12 or more later fills qualified for dropping when both 1¢-stressed lift and the paired increment were nonpositive. The remaining cases were assigned to needs-data.

## Returns against buying the favorite

Each game contributes one eligible signal. Both arms start with the same games, ticker and decision times. Each spends at most one contract and earns zero when it misses. Cost includes fees. Proceeds come from Kalshi settlement. Lift is 100 × (total proceeds / total cost − 1). The last column subtracts the favorite's net cents per eligible game from the candidate's.

| Period and candidate | Games | Orders | Wins/fills | Cost → proceeds | Lift | Net ¢/signal | Favorite wins/fills | Favorite lift | Favorite ¢/signal | Paired Δ ¢/signal |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Jan–Mar NBA | 73 | 66 | 27/64 | $35.95 → $27.00 | −24.90% | −12.26 | 42/62 | −1.87% | −1.10 | −11.16 |
| Oct–Nov NBA | 32 | 29 | 14/29 | $15.22 → $14.00 | −8.02% | −3.81 | 19/26 | +5.09% | +2.88 | −6.69 |
| Jan–Mar NHL | 46 | 46 | 8/29 | $14.20 → $8.00 | −43.66% | −13.48 | 8/19 | −30.74% | −7.72 | −5.76 |
| Oct–Nov NHL | 32 | 31 | 7/16 | $8.92 → $7.00 | −21.52% | −6.00 | 7/15 | −22.48% | −6.34 | +0.34 |

The later NBA rule and favorite both filled in 26 games. Choosing the rested team cost $2.77 on those games. Three additional NBA fills recovered 63¢. In the NHL, both arms filled in 12 games, adding $1.07 for the candidate relative to the favorite. Four candidate-only fills added 17¢ and three favorite-only fills cost $1.13 in relative terms. The favorite and NHL rule chose the same side on 21 of 31 quoted games.

Resampling 10,000 times by whole signal date, keeping both arms together, gives a later NBA 95% interval of **−21.93¢ to +8.09¢** for the paired difference per eligible game. The NHL interval is **−8.90¢ to +10.27¢**. For the candidate's own net cents per signal the intervals are −17.30¢ to +8.92¢ and −18.70¢ to +6.06¢ respectively. Repeated teams and stretches of the season can remain correlated across dates. These are descriptive intervals.

## Execution, coverage and what is missing

- **Decision-time information.** Match each scheduled game by league date and both team identities. The NBA replay lags archived ESPN play timestamps by 120 seconds, uses the latest available Q2 zero-clock score, and checks for a third period on that delayed feed. Final scores from the current game never select the trade. The historical puck-drop schedule and play log can contain later corrections. Forward replication needs received schedules and game states. [NBA scoreboard source](https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=20261128) · [NHL schedule and prior results](https://api-web.nhle.com/v1/schedule/2026-11-20)
- **Price and depth.** Use the alphabetically first of the two listed team contracts and its completed one-minute YES bid/ask. Require a positive spread of at most 4¢, valid interior prices and a YES midpoint of 15–85¢ inclusive. Buying NO uses 100¢ less the YES bid and the displayed YES bid size. Buying YES uses the YES ask and its size. Candles have no historical depth. Charge the full entry cap plus the multiplier-one 7% quadratic taker fee, rounded up to whole-cent cash cost, even on fills that might have rested. Settlement carries no exit fee. [Kalshi order books](https://docs.kalshi.com/getting_started/orderbook_responses) · [Fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf) · [Balance precision](https://docs.kalshi.com/getting_started/fee_rounding)
- **Fill evidence.** A buy limit at the side's observed ask starts two seconds after the checkpoint and expires at +60 seconds or earlier market close. Credit it only when a non-block opposing aggressor of at least one contract trades strictly through that limit on the same ticker. Hold to settlement. A print at the limit can sit behind the queue. Even a through-print cannot reconstruct our private fill or order acknowledgement. The later median number of ordinary whole-contract prints per quoted window was 38 in the NBA and three in the NHL. The alternative same-side buyer check gave NBA −13.36% on 26 fills and NHL +0.72% on 12 fills. That NHL result was **5¢ total**, or +0.16¢ per eligible game. Which trades count has a material effect. [Kalshi public trades](https://docs.kalshi.com/api-reference/market/get-trades)
- **Recorded size.** During the local recorder's November 21–30 game dates, six NBA and seven NHL orders cleared the minute-quote gate. Zero NBA and one NHL order had a same-ticker listing read within 30 seconds before decision. The six NBA readings immediately before entry were 96–140 seconds old on the quote clock. On Nashville at Detroit, the listing offered 28,435.28 contracts at the 54¢ NO cap, and an opposing 172.87-contract print followed at 52¢. This was the only fill with contemporaneous recorded listing size. The recorder suppresses unchanged prices and can receive cached quotes. The month estimates below project tape-supported fills. The actual direct-book fill rate remains unknown. [Recorder implementation](live_games.py) · [Dated event ledger](results/2026-12-01-game-edges.jsonl)
- **Coverage and stress.** In development, 641 of 646 NBA schedule entries and all 556 regular-season NHL games matched a two-team market. The NHL feed also returned 30 non-regular-season games. In the later period all 303 NBA and 295 NHL schedule entries matched. Three later NBA setups failed the price gate and one NHL setup lacked an exact minute close. All four remain in the signal denominator. The 1¢ stress uses the original fills and recomputes the fee at the worse price. The best-event stress removes the largest net winner, Indiana–Chicago on November 28 for NBA and Colorado–Nashville on October 25 for NHL.

## Exact rule and prospective decision for the highest-ranked candidate

The NHL rule ranks first only by the registered decision criteria. It lost money in both periods. The missing evidence is a set of new schedule-stamped, direct-book observations with complete signal and miss records. It does not earn a trial slot on this evidence.

For any independently authorized replication, at the whole minute on or immediately before ten minutes to scheduled puck drop in a regular-season NHL game, identify each team's latest game on the preceding seven league dates. Verify both prior settlements. Buy one contract on the OT/shootout loser only against a regulation winner. Use the alphabetically first team's market, YES if it names the target and NO otherwise. Require a completed decision-minute spread above zero and at most 4¢ and YES midpoint 15–85¢. Freeze the side's ask. Two seconds later check the fresh direct book for at least one contract within that cap. Simulate a buy limit for one contract at the cap and cancel at decision +60 seconds or earlier close. Require the ordinary opposing whole-contract through-print, charge the full cap and conservative fee, and hold to settlement. Run the favorite control at the same instant and count every miss in both arms.

Review once, after 120 consecutive in-season calendar days starting on a preannounced future date. **Consider a one-contract live trial only if** at least 32 fills span at least 24 game dates, the rate reaches eight fills per 30.44 days, both stressed and best-game-removed lift are positive, and the lower 95% date-clustered bounds exceed zero for both lift and paired net cents per eligible game. **End the experiment if any condition fails.** The retrospective replay did not enroll a cohort or submit orders.

## Reproduction

From the repository root, the first command recomputes all returns, date-clustered intervals and stress checks offline from the included game ledger. The next commands rebuild the historical evidence from local caches or public endpoints and regenerate the ledger. The dated ledger includes missed signals, source times, prior results, quote caps, sides, confirming trade IDs, trade sizes and exchange payouts for both arms. The original listings and candles reside in the repo's ignored public-data caches. Rebuilding the depth audit also requires the local November recorder files. [Analysis code](game_edges.py) · [Event ledger](results/2026-12-01-game-edges.jsonl) · [Frozen rules and gates](2026-12-01-game-edges-protocol.md)

```sh
.venv/bin/python research/game_edges.py report
.venv/bin/python research/game_edges.py development
.venv/bin/python research/game_edges.py holdout
.venv/bin/python research/game_edges.py export
```

## Ranked decision · October 20–November 30

The 95% ranges below resample whole game dates. One eligible game yields one signal. Monthly rates use all 42 calendar days, including days without signals.

| Rank and decision | Independent games / signals | Signal dates | Fills / fill rate | Holdout lift | 95% lift interval | Net ¢/signal | Paired Δ ¢/signal | Lift at +1¢ | Lift without best game | In-season fills/mo |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 · NHL overtime loser · Needs data | 32 / 32 | 24 | 16 / 50.0% | −21.52% | −67.21% to +22.36% | −6.00 | +0.34 | −22.91% | −30.07% | 11.6 |
| 2 · NBA rested team at halftime · Drop | 32 / 32 | 18 | 29 / 90.6% | −8.02% | −37.16% to +17.85% | −3.81 | −6.69 | −9.74% | −12.99% | 21.0 |
