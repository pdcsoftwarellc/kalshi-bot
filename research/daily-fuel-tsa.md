# Daily gas prices and TSA screenings

Results through November 21, 2026. November 1 onward was reserved for a chronological check. All P&L is simulated in USD for one contract per qualifying day, held to settlement.

## Evening entry results

| Rule | Correct before November | Wins / simulated fills | Net | Correct in November | Wins / simulated fills | Net |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Follow gas when diesel agrees | 50/63 | 3/15 | −$6.30 | 21/21 | 0/0 | $0.00 |
| Follow gas alone | 69/87 | 5/22 | −$8.64 | 21/21 | 0/0 | $0.00 |
| TSA same weekday plus recent change | 12/13 | 0/0 | $0.00 | 11/19 | 1/4 | −$1.48 |
| TSA same weekday alone | 5/13 | 0/0 | $0.00 | 11/19 | 3/6 | −$0.72 |

Every November gas signal called NO. Of the 21 selected contracts, 12 traded in the evening window. All 43 eligible prints valued NO at 98–99¢. With a 60¢ bid, none traded through the limit. Before November, 50 of 63 signals were correct, but only three of the 15 that traded through the limit won.

At 10 a.m. ET the same gas-and-diesel rule lost $3.92 on 16 simulated fills before November and had zero fills in November. Requiring an immediately available ask and a confirming trade within five minutes produced nine evening fills before November for −$1.23, and zero in November. None of the TSA entry quotes had five-minute trade confirmation in either period.

## Buying the market side when it disagrees with gas

The August–October losses suggested checking the opposite side. At 7 p.m. on the same strike, buy the side opposing gas momentum only when its bid exceeds 50¢ and its ask is at most 90¢. Require a fresh two-sided quote and an ordinary same-side trade at the ask or better within five minutes. Charge the displayed ask plus the rounded taker fee.

| Period | Qualifying quotes | Simulated fills | Wins | Net |
| --- | ---: | ---: | ---: | ---: |
| March 28–July 31, separate historical check | 4 | 3 | 2 | −$0.19 |
| August 5–October 31, period that suggested the idea | 7 | 5 | 5 | +$0.90 |
| November 1–21 | 0 | 0 | 0 | $0.00 |

The profitable period also supplied the idea. The separate check lost money, and November offered no qualifying quotes. None of these results justify funding a rule.

## Replay rules

- **Gas.** Starting August 5, use the published national regular-gas change over the two prior calendar dates. Add that change to the latest price. At 7 p.m. ET the evening before the target, select the listed strike nearest that latest price. Follow the change only if the forecast is on the corresponding side of the strike. The diesel filter requires both fuels' latest changes to have the same sign. The 10 a.m. comparison repeats every step using only settlements already available at that hour. AAA describes its daily fuel-price update as occurring around 3 a.m. ET. [AAA methodology](https://gasprices.aaa.com/about-aaa/) · [Kalshi gas contract](https://kalshi.com/markets/kxaaagasd)
- **TSA.** At 6 p.m. ET on the target day, select the listed strike nearest the count from exactly seven days earlier. Adjust that count by the median of the three latest available week-over-week changes. The comparison uses the same strike and eligible dates with no adjustment. The daily contract settles against the first reported nationwide count. There were 42 settled daily boards from October 9 through November 19, of which 32 had sufficient history. [Kalshi TSA contract](https://kalshi.com/markets/kxtsad) · [Bureau of Transportation Statistics](https://www.bts.gov/browse-statistical-products-and-data/preliminary-estimates/preliminary-estimates-enplanements-tsa)
- **Timing and execution.** Inputs become usable at their first recorded Kalshi settlement timestamp. Strike selection uses markets open at the decision time, with ties going to the lower strike. Each simulated bid rests for up to two hours. A fill requires an ordinary opposing trade of at least one contract strictly through 60¢, at least two seconds after entry and before close. The replay charges the full 60¢ plus a 2¢ fee. A miss earns zero. The immediate-entry comparison uses the offer at the decision minute and requires a same-side print at or below it in the next five minutes. Historical prints cannot establish actual order placement or queue position. [Kalshi public trades](https://docs.kalshi.com/api-reference/market/get-trades) · [Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

Run `.venv/bin/python research/daily_fuel_tsa.py` from the repository root to rebuild the ledgers under `data/processed/daily-fuel-tsa/`.
