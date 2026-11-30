# Men's college basketball home underdogs

November 23, 2026. We tested whether the existing 35–50¢ underdog strategy can extend to teams trading at 25–34¢ on their own court. The NCAA accounts for home, road and neutral sites when evaluating teams. The question here is whether Kalshi's ask already incorporates that advantage. The rule and price band were fixed before checking returns. [NCAA on game location](https://www.ncaa.org/news/march-basketball/media-center-how-do-net-rankings-work-in-ncaa-tournament-selection/)

## What the 25–34¢ entry earned

| Home underdogs | Signals | Buys supported by trades | Wins | Net on one contract per fill | With 2¢ extra cost per fill |
| --- | ---: | ---: | ---: | ---: | ---: |
| Prior season, Nov 2025–Apr 2026 | 202 | 48 | 11 | −$4.42 | −$5.38 |
| Later test, Nov 1–21, 2026 | 15 | 5 | 2 | +$0.45 | +$0.35 |
| Combined | 217 | 53 | 13 | −$3.97 | −$5.03 |

The 53 purchases cost $16.97 including fees. They needed 17 winners to break even and produced 13.

In November, buying at every qualifying displayed ask would have earned $1.80 across 13 entries. Only five had a supporting trade. One fewer win on those five would turn the 45¢ gain into a 55¢ loss. The later sample spanned eight dates with signals. Resampling those dates gives a 95% interval from −11.46¢ to +15.42¢ per signal, counting a miss as zero.

## Road and neutral-site comparisons at the same prices

| Venue | Prior-season fills | Prior-season net | November signals | November fills | November net |
| --- | ---: | ---: | ---: | ---: | ---: |
| Road | 113 | +$10.18 | 16 | 0 | $0.00 |
| Neutral | 49 | +$0.23 | 14 | 4 | +$1.86 |

Road underdogs were the comparison group. Their prior-season profit remained $7.92 after deducting an extra 2¢ per fill, with $7.74 of the original gain in February. The result depends on how fills are inferred. Buying all 369 qualifying displayed asks would have lost 60¢. The trade-confirmed version bought 113 and won 46. In November, 14 road asks passed the second quote check. Ten then had no qualifying ordinary trades in the minute, and four had trades only from buyers of the opposite side. There is no later fill sample to establish that the prior-season profit persists. Recording executable prices and sizes on both team books would test this candidate prospectively.

## What happened inside the existing 35–50¢ rule

These are observations of the existing two-book underdog strategy. Before its live trial, the November 1–18 replay had seven trade-supported home buys and earned 61¢ at one contract each. During the November 19–22 real-money trial, home teams won 11 of 18 matched bets and earned $9.34 after fees at the actual sizes. Road bets earned $2.05 on 25 fills and neutral-site bets earned $5.20 on 36. A home-only filter would have forgone $7.25 across those matched bets. Three historical signals and one live fill lacked a unique venue match. The live trial provides four game days.

## Replay method

- Match both named Kalshi contracts uniquely to the two ESPN teams on the listing date using exact team codes or normalized team names, verify both settlements, and use ESPN's explicit neutral-site flag. Of 6,222 listed games, 141 lacked a unique usable scoreboard match and two had a settlement mismatch. Freeze the prior season and November through the 21st against the local November 22 market listings. Dates with November games had already been used to study other rules. The later test is retrospective.
- Ten minutes before ESPN's listed tip, read the alphabetically first team contract. Require ten usable closes over fifteen minutes with spreads at most 4¢. The underdog median midpoint must be at least 25¢ and below 35¢. Accept a 25–34¢ ask no more than 2¢ above that midpoint. Check the same contract one minute later and require an ask still in range and at or below the initial limit. College teams on a neutral court are a separate group regardless of which team ESPN designates home. [ESPN men's scoreboard](https://www.espn.com/mens-college-basketball/scoreboard)
- Simulate one purchase only if an ordinary buyer of the same side trades a whole contract or more at the second ask or better, at least two seconds later and before another minute elapses. Charge the entire second ask and round the general taker fee up to a whole cent. Hold to settlement. Displayed quotes can overstate fills, the trade check can miss real fills, and the single-book route can miss a better offer on the other team's contract. Archived tip times may include schedule corrections. The source bars cover the six hours before settlement, so coverage can fall short for delayed settlements. [Kalshi trade history](https://docs.kalshi.com/api-reference/market/get-trades) · [Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

Run `.venv/bin/python research/cbb_home_underdogs.py` with the cached rules-refresh listings, candles and November trial ledger. The game decisions, fill IDs and per-venue summaries are written to `data/processed/cbb-home-underdogs/`.
