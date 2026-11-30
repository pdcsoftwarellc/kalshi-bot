# Public-information backtest, November 21, 2026

All dollar amounts are simulated net profit from one contract per attempted entry, held to settlement. An unfilled signal earns zero. A quote alone cannot establish that size was available. The five-minute check requires a subsequent, ordinary same-side buyer of at least one contract at or below the observed ask, beginning two seconds after observation. We charge the full quoted ask and a multiplier-one quadratic taker fee rounded up to the cent. [Kalshi candlesticks](https://docs.kalshi.com/api-reference/market/batch-get-market-candlesticks) · [Trade history](https://docs.kalshi.com/api-reference/historical/get-historical-trades) · [Fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

## Earnings letters

We screened every available settled earnings-call board for five selected shareholder-letter issuers, from April 2025 through November 21, 2026. Nine Netflix and Roku calls used identifiable opening bullets. At the first whole minute at least five minutes after EDGAR accepted the 8-K containing the letter, try to buy YES on every listed single-mention term in those bullets. The term must match a named alternative, plural, or possessive. Hyphens and repeated whitespace are normalized. Each check finishes before the scheduled call. The comparison buys the same number of other terms on the same call, selected by a fixed ticker hash. [Netflix SEC filing](https://www.sec.gov/Archives/edgar/data/1065280/000106528026000290/0001065280-26-000290-index.html) · [Netflix call archive](https://ir.netflix.net/investor-news-and-events/investor-events/default.aspx) · [Roku shareholder letter and call time](https://image.roku.com/bWFya2V0aW5n/3Q25-Shareholder-Letter.pdf)

| Sample | Calls | Words settling YES / signals | Fills | Rule net | Control net |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original July and October 2026 Netflix examples | 2 | 5 / 6 | 2 | −$0.35 | −$0.39 |
| Additional Netflix and Roku calls | 7 | 14 / 16 | 2 | −$0.55 | +$1.17 |
| All opening-bullet calls | 9 | 19 / 22 | 4 | −$0.90 | +$0.78 |
| Opening-prose variant on Airbnb, Coinbase and Duolingo | 10 | 8 / 8 | 1 | +$0.24 | +$0.65 |

Across the nine bullet calls, 54 of 111 other terms settled YES. Eleven highlighted terms had no usable ask at the decision minute and seven more lacked a corroborating print. Two of the four simulated buys won. The four net outcomes were −62¢ on “World Cup,” +27¢ on “Price Change / Price Point,” −63¢ on “Warner Bros,” and +8¢ on “Acquisition.” Crediting every quoted entry instead produces +24¢. In a timing sensitivity, a missing ask can arrive during the next 15 minutes. The same five-minute print check then gives seven fills and **−$1.35**. All search and confirmation windows end before the call.

For the ten transfer calls, the filings had different layouts. We tested the first 200 words following the shareholder-address or body-title marker as a separate rule. One Airbnb filing required checking the issuer's visual PDF because that page's text was missing in the SEC HTML. Extracted reading order and footnotes can affect this variant. Same-call controls are descriptive. Issuer selection, correlated words on the same call, and the small fill sample limit generalization. [Airbnb letter, page 3](https://s26.q4cdn.com/656283129/files/content_files/Airbnb-Q3-2026-Shareholder-Letter.pdf)

## CPI nowcast crossings

Kalshi's strict above-threshold contracts settle on the headline monthly CPI change reported to one decimal. For example, a contract above 0.2% needs a reported 0.3% or higher. We therefore look for a forecast crossing 0.25%, accounting for rounding. Use the first crossing of an open, listed threshold per target month. If an update crosses several, use the one closest to the new forecast. Estimate the probability for the crossing direction using forecast errors at the same stage of up to 36 previous target months, requiring at least 24 earlier first releases. Buy only if estimated probability exceeds the all-in entry price by at least five cents. No parameter was fitted to Kalshi P&L. [Cleveland Fed publication schedule and methodology](https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting) · [Dated nowcasts and first releases](https://www.clevelandfed.org/-/media/files/webcharts/inflationnowcasting/nowcast_month.json?sc_lang=en) · [Kalshi monthly CPI market](https://kalshi.com/markets/kxcpi)

Of 65 settled monthly boards, 64 had a first release in the Fed archive and 46 produced a crossing while a matching market was open. Crossings ran from January 2022 through October 2026. At 10:10 a.m. Eastern on the forecast date, 39 had no usable ask from the previous five minutes, three failed the price test, and four had eligible quotes with no corroborating buy. The quote-only net across those four was +4¢. The execution-checked net was **$0 on zero fills**.

We also tested a fixed one-hour limit after the same signal, paying the full cap plus the conservative taker fee. It requires an ordinary opposing trade of at least one contract strictly through the limit. Only six of 46 hour-long windows had any ordinary print of a whole contract. One supported a simulated fill, which lost **68¢**. The Fed archive identifies the forecast date. The exact historical time it became public is unknown. At 9:55 a.m. on the next weekday, both the five-minute and one-hour versions had zero fills.

## Replay

Run from the repository root. Generated JSON records contain the issuer filing, SEC timestamp, selected terms, observations, simulated P&L, and corroborating trade IDs where available. CPI records also include the forecasts, threshold, model probability, and delayed results.

```sh
.venv/bin/python research/public_signal_replay.py letters
.venv/bin/python research/public_signal_replay.py cpi
```

Results are in `data/processed/public-signal-replay/`. The local raw snapshots preserve the public source versions and market history used for this study.
