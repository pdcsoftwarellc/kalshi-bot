# Exit thresholds for late NBA favorites

The NBA paper rule buys a fourth-quarter or overtime leader with a lead of at least six points and an ask of 97–99¢. It holds through settlement. This replay compares that position with an early sale, waiting for a ten-point lead, or skipping the game when its first qualifying ask exceeds 98¢. The broker's separate account-level loss limit can block new real orders.

## Results across both periods

Holding earned **$8.61** on 584 simulated one-contract fills, including three losses. Of 1,056 listed games, 1,046 passed the score and market-data checks. January through June contributed 451 fills and October 20 through November 20 contributed 133. The table shows incremental dollars relative to holding. All differences use unrounded cash totals.

| Rule | Jan–Jun change | Oct–Nov change | Combined change |
| --- | ---: | ---: | ---: |
| Skip the game if the first ask is above 98¢ | +$0.87 | −$0.32 | **+$0.56** |
| Wait for a ten-point lead to buy | −$1.85 | −$0.84 | −$2.69 |
| Sell when the lead falls to three or fewer | −$7.06 | −$1.35 | −$8.40 |
| Stop at an 80¢ bid | −$6.97 | −$1.64 | −$8.61 |
| Stop at a 90¢ bid | −$7.72 | −$2.87 | **−$10.59** |
| Stop at a 95¢ bid | −$8.65 | −$3.97 | −$12.62 |

The **90¢ stop caught all three losing contracts** and sold **96 eventual winners**. One rescue came on March 7. The delayed scoreboard showed Detroit up 17 at its 99¢ entry, Brooklyn ultimately won 107–105, and the trade history supported an 84¢ exit when the 90¢ stop fired. A three-point-lead exit recovered 22¢ before fees on that game. [NBA game recap](https://www.nba.com/game/bkn-vs-det-0022500916)

The 98¢ entry cap produced **$9.16 on 429 fills**. Of 155 skipped 99¢ fills, 153 won and two lost. Each winner at that price earned 0.93¢ after fees, and each loser cost 99.07¢. Both losers occurred in the earlier period. The paired 95% interval for the combined improvement ran from **−$1.53 to +$3.60** when resampling whole game dates. This is a paper comparison candidate with little evidence for increasing profit on new games.

## What a stop has to earn

A sale at 90¢ on the direct-member, one-contract fee assumption returns 89.37¢. Holding an eventual winner pays 100¢ and holding a loser pays zero. If every exit were possible at exactly 90¢, more than 10.63% of the stopped positions would have to lose at settlement for selling to improve expected profit. A price gap makes that hurdle higher. The original entry cost cancels when comparing the two decisions on the same position. [Kalshi fee formula](https://kalshi.com/docs/kalshi-fee-schedule.pdf) · [Fee rounding and membership types](https://docs.kalshi.com/getting_started/fee_rounding)

## Recorded entries

Replay of one contract on each settled, validated entry present in the paper ledger by November 21 at 7:47 p.m. Central. The exit trigger is the first completed minute with a bid at or below the threshold after the recorded fill. Dollar changes below are relative to holding the same filled contracts.

| Family | Stop bid | Entries | Sold eventual winners | Sold eventual losers | Change after exit fees |
| --- | ---: | ---: | ---: | ---: | ---: |
| NBA late favorite | 95¢ | 16 | 8 | 0 | −$0.60 |
| NBA late favorite | 90¢ | 16 | 5 | 0 | −$0.78 |
| NBA late favorite | 80¢ | 16 | 2 | 0 | −$0.54 |
| Men's college favorite bought at 80¢ | 65¢ | 7 | 4 | 2 | −$0.44 |
| Women's college favorite bought at 80¢ | 65¢ | 8 | 2 | 1 | −$0.15 |

The five NBA sales triggered at 90¢ received 89¢, 90¢, 84¢, 87¢ and 76¢ before fees. Every one of those teams ultimately won. College entries are observed paper fills even where a corresponding live order exists. The replay measures incremental one-contract proceeds.

The recorded NBA positions earned 29.76¢ combined under the replay's fee assumptions. A 98¢ entry cap would have kept ten of the 16, earning 24.18¢.

## Later historical sample

October 20 through November 20, 2026 had 235 settled NBA markets in the dated listing. Two games failed the score-source winner check. Of the remaining 233 games, 139 generated the six-point entry, and 133 had a confirming purchase. All 139 first signals picked the eventual winner. The November 18–20 historical games overlap some recorded paper entries, so the samples should not be added.

| Rule | Filled entries | Early sales | Net for one contract per game | Change from hold |
| --- | ---: | ---: | ---: | ---: |
| Hold six-point entry | 133 | 0 | +$2.67 | — |
| Stop at a 95¢ bid | 133 | 58 | −$1.31 | −$3.97 |
| Stop at a 90¢ bid | 133 | 22 | −$0.21 | −$2.87 |
| Stop at an 80¢ bid | 133 | 7 | +$1.02 | −$1.64 |
| Exit when the lead falls to three or fewer | 133 | 14 | +$1.32 | −$1.35 |
| Wait for a ten-point lead to enter | 97 | 0 | +$1.83 | −$0.84 |
| Skip the game if the first ask is above 98¢ | 99 | 0 | +$2.35 | −$0.32 |

## Historical replay method

- Use the alphabetically first team contract, as the runner does. Match the two teams and listing date to a unique final ESPN game and verify the reported winner against Kalshi's settlement. Read completed one-minute exchange quotes. At each checkpoint use only play-by-play timestamps at least two minutes old, with a positive game clock. Stop opening positions before the last period's first zero-clock timestamp. Archived ESPN timestamps approximate what the bot could know. [ESPN NBA scoreboard](https://www.espn.com/nba/scoreboard) · [Prior timing audit](parallel-round4.md)
- For the first qualifying signal per entry rule, require an ordinary buyer of the same side to trade at the quoted ask or better between two and sixty seconds later, before the game ends. Charge the full ask. A miss earns zero. Waiting for ten points can generate a later entry. The price-cap variant skips the game if its original six-point signal costs more than 98¢.
- The three price stops monitor the closing bid of each minute after the simulated fill. The score stop fires when the held team's observed lead falls to three points or fewer, including a deficit. Once triggered, try to sell on the first ordinary aggressor selling the held side in the subsequent two-to-sixty-second window. Credit the lower of that trade price and the bid at the execution checkpoint. If the window has no qualifying sale, retry at the next usable bid through the end of play. Any unsold position receives settlement. Public trades must be non-block trades for at least one whole contract. These are simulated fills with one-minute monitoring. Intraminute stops, depth and queue priority can give different results. [Kalshi trade history](https://docs.kalshi.com/api-reference/market/get-trades)
- The primary cash ledger uses one contract with the series's general 7% quadratic taker fee on each entry and exit, with cash flows rounded against the trader to 0.01¢. A whole-cent account-precision sensitivity is included in the JSON summary. Held contracts pay no exit fee. Compare total net dollars on the same calendar sample, scoring skipped games at zero. Intervals resample paired P&L changes by game date.

Run `.venv/bin/python research/nba_thresholds.py` for the public historical replay and local paper-ledger cross-check. The game-level decisions and trade IDs are saved in `data/processed/nba-thresholds/`.

## Late-game 10–20% stop-limits

Holding earned **$8.61** after modeled fees at one contract per game. Every tested late stop reduced that profit. The table uses individual trades to detect a trigger in the final two game-clock minutes of Q4 or any overtime. Each sell limit equals its trigger price.

| Stop | Games triggered | Sold eventual losers | Sold eventual winners | Change from holding |
| --- | ---: | ---: | ---: | ---: |
| Price falls to 10¢ | 4 | 2 | 1 | −$0.72 |
| Price falls to 15¢ | 5 | 2 | 2 | −$1.44 |
| Price falls to 20¢ | 5 | 2 | 2 | −$1.24 |
| Lose 10% of entry price | 52 | 0 | 48 | −$6.30 |
| Lose 15% of entry price | 38 | 0 | 35 | −$6.43 |
| Lose 20% of entry price | 31 | 1 | 28 | −$5.86 |

At 20¢, selling two eventual losers recovered 37.76¢ combined. Selling two eventual winners gave up $1.62 combined. On the fifth position, Cleveland on May 19, the first qualifying trade was already at 2¢. The subsequent tape did not confirm a 20¢ sale before the whistle. Crediting the actual prices of the confirming trades instead of the limits still left this rule 80¢ behind holding. Giving the order 5¢ of room also trailed holding, by $1.44.

All five deep drops occurred in January through June. The 133 October–November entries produced no 10–20¢ trigger. Monitoring from entry yielded losses relative to holding of $0.63, $1.30 and $1.06 at the respective 10¢, 15¢ and 20¢ levels. Using completed-minute bids, a 5¢ lower sell limit, or the more generous confirming-trade prices also left every tested variant behind holding.

The follow-up keeps the same 584 simulated purchases. It tests both a contract trading down to 10¢, 15¢ or 20¢ and a contract losing 10%, 15% or 20% of its purchase price. Percentage triggers round down to the next whole cent. For example, a 98¢ purchase has triggers of 88¢, 83¢ and 78¢. Each rule can run from entry or only when the latest available Q4 or overtime game clock shows two minutes or less and time remains. The replay applies the same two-minute scoreboard reporting lag as the entry study.

The trade-by-trade test triggers on the first ordinary one-contract-or-larger print at or below the threshold. A separate version triggers on the closing bid of a completed minute. Two seconds after triggering, the simulated sell order rests until the end of play. To count a sale, an aggressor must subsequently buy the held side strictly above the limit. The replay credits the limit and charges the full modeled taker fee. A touch at the limit gives insufficient evidence of queue priority. An unconfirmed exit receives its actual settlement. Both trigger sources also run with the sell limit 5¢ below the trigger to measure the effect of allowing a worse sale price. Historical trades support a fill estimate, and actual fills can differ in either direction. [Kalshi public trades](https://docs.kalshi.com/api-reference/market/get-trades) · [Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

Run `.venv/bin/python research/nba_salvage.py` after the entry replay. The trade-level evidence and comparisons across trigger, clock and sell-limit choices are in `data/processed/nba-thresholds/salvage-games.json` and `salvage-summary.json`.
