# Weather thresholds after publication

**Drop both frozen tests.** Across 86 receipt-confirmed holdout opportunities, the selected NO contract had zero fresh two-sided decision quotes and zero fresh two-sided arrival quotes. The supports for one-lot profit, paired improvement and return are therefore insufficient. Dates run from October 9 through December 5, 2026. The first 44 days are exploratory development. All 14 later dates stayed together across cities.

| Frozen test | Supported net ¢ per eligible event | Paired improvement | Holdout receipt-confirmed events / dates | Supported fills per month | Holdout return / adjusted paired interval | +1¢ execution / remove best |
|---|---:|---|---:|---:|---|---|
| B1, afternoon climate bulletin high | 0.00 across 80 | Unavailable | 80 / 14 | 0 | Unavailable | 0 supported cents / no filled event |
| B2, dawn six-hour minimum | 0.00 across 6 | Unavailable | 6 / 5 | 0 | Unavailable | 0 supported cents / no filled event |

The numerator sums fee-inclusive P&L from supported fills. True event P&L on uncovered order books is unknown. One B1 holdout event had an active decision minute with a zero YES bid. There were zero price-qualified candidate orders, so the control matching fraction has denominator zero. Development produced zero matched P&L pairs for either test, leaving the date-cluster variance and 80%-power sample for a 1¢ improvement unidentified. The registered two-sided, eight-hypothesis threshold is 99.375%. Both tests missed the 16-fill minimum. B2 also missed 30 eligible events and 10 dates.

## Opportunity and quote coverage

| Quantity | B1 afternoon high | B2 dawn low |
|---|---:|---:|
| Listed city-days, development / later | 308 / 98 | 176 / 56 |
| Eligible weather source, development / later | 302 / 98 | 174 / 55 |
| Temperature-qualified band before reading costs, development / later | 266 / 84 | 14 / 6 |
| Qualified band with source received by decision, development / later | 248 / 80 | 14 / 6 |
| Later decision candles on selected band | 11 of 80 | 3 of 6 |
| Later arrival candles on selected band | 12 of 80 | 2 of 6 |
| Later fresh two-sided quote on another still-attainable band at decision | 4 of 80 | 2 of 6 |
| Selected bands paying $1 on NO, all dates | 350 of 350 | 20 of 20 |

Two Kalshi candlestick endpoints agreed on each later selected band at decision. Every observed decision or arrival candle there closed at 0¢ YES bid, 1¢ YES ask. Buying NO requires selling into a positive YES bid. For B1, 78 of the 80 prior-hour windows had at least one candle before decision. None of those candles showed even an intraminute positive YES bid. For B2, one of six candidates had a prior-hour in-cap offer. The Boston December 4 candle showed a 72¢ NO ask, 30¢ spread and 73.42¢ one-lot all-in cost. It ended **44 minutes before** MADIS received the required six-hour report and 49 minutes before decision. The earlier station reports in this event did not establish the selected two-degree margin. A scan of earlier issues independently proved the same margin for 47/80 B1 events and 4/6 B2 events, with median leads of 212 and 61 minutes. [Kalshi order-book conventions](https://docs.kalshi.com/getting_started/orderbook_responses) · [NOAA Aviation Weather Center](https://aviationweather.gov/data/api/)

Full trade tapes for the 370 selected contracts contained seven prints in six development city-events in the 60 seconds after arrival. All seven were YES-aggressor trades at 1¢ YES / 99¢ NO. The locked later windows had zero prints, and zero source-confirmed arrivals had a fresh in-cap quote lacking tape corroboration. These are observed statements about posted prices and public prints. A resting order could have existed during an uncaptured minute.

## Source, settlement and fees

The 11 series cover eight non-New York airport stations. Each selected market names its station's CLI and The Weather Company. Daily extrema refer to the local-standard climate day. The B2 six-hour interval always fits inside that day, including on both sides of the daylight-saving transition. MADIS retained original routine METAR text for 229/232 city-days. Three retained reports were corrections. A separate NOAA AWC feed contained the identical original report, received by decision, for all 55 available holdout low observations. NWS high bulletins passed the prescribed timing and text checks on 400/406 city-days. Public IEMbot posts matched 399 of 400 bulletins by original product ID and integer high, with 375 indexed by decision. A separate relay search for 25 missing or late receipts recovered three matches, all late. [NWS ASOS operational manual](https://www.weather.gov/media/asos/aum-toc.pdf) · [NOAA MADIS METAR archive](https://madis.ncep.noaa.gov/madis_metar.shtml) · [IEMbot public relay](https://mesonet.agron.iastate.edu/projects/iembot/)

All 638 actual winning bands include the last NWS final value published before exchange grading. The 635 numerical Kalshi expiration values equal those values. Three events report a band label only. The Weather Company's current table agrees in 637/638 cases. On October 22 in Los Angeles, NWS first issued a final high of 72°F and disseminated 71°F 14 hours 56 minutes later. The exchange awarded 70–71°F on October 27. The Weather Company currently displays 72°F. This illustrates both revision risk and the cost of grading from today's downloadable weather history. The protocol uses actual exchange payouts. Kalshi's dated listing text allows for material errors, and the contract terms identify the source order and revision limits. [First NWS report](https://bsky.app/profile/lox.weather.im/post/3myjsbavhp52c) · [Revised NWS report](https://bsky.app/profile/lox.weather.im/post/3mylecfa4vi2x) · [Graded Los Angeles market](https://kalshi.com/markets/kxhighlax/kxhighlax-26oct22) · [The Weather Company historical observation](https://weather.com/kalshi/api/climate/primary?date=2026-10-22) · [Kalshi temperature terms](https://assets.kalshi.com/contract_terms/GLOBALTEMPERATURE.pdf)

The high-source gaps were Boston October 13, October 27 and November 14, and Los Angeles November 10, with no qualifying afternoon product. Philadelphia October 27 reported a missing maximum. Austin October 28 used a different valid-time label. The correction-only dawn days were Miami October 17 and November 1, and Atlanta December 4. Each remains in the city-day inventory.

All 3,828 contracts used the whole-cent price grid and no market fee waiver. The dated series fee queries returned zero changes and the event query returned zero applicable overrides. The replay uses the exchange's one-contract quadratic taker fee, including subcent fee rounding. [Kalshi fee rounding](https://docs.kalshi.com/getting_started/fee_rounding)

## Missing observation and time to collect

The missing observation is a timestamped direct book containing one available lot at the selected NO ask after latency, with the resting YES bid, size, sequence continuity and contemporaneous receipt of the weather report. Nothing in the owned order logs overlaps these tickers. The sports recorder's heartbeat covers game listings. The public KacData catalog includes all 370 selected tickers during their required UTC day ranges, but its exact historical file requires a key and the catalog cannot establish per-minute coverage. Its free tier advertises a 21-day delay. Kalshi Eye's public sample covers New York for weather. The PMXT Kalshi archive's object host returned HTTP 403 on the historical index's sample and three requested research hours. [KacData historical market data](https://kacdata.com/kalshi-historical-data) · [KacData access rules](https://kacdata.com/docs/api-reference) · [Kalshi Eye sample](https://huggingface.co/datasets/KalshiEye/kalshi-order-book-sample) · [PMXT archived file listing](https://web.archive.org/web/20260606112705id_/https://archive.pmxt.dev/Kalshi)

At the development rate, B1 produced 30 weather-qualified events in an estimated 5.3 calendar days, with the registered floor requiring 10 distinct dates. B2 produced 14 over 44 days, implying about 94 days to reach 30 weather-qualified events. These are collection rates for qualifying observations. The study supplies no measurable rate for reaching 16 economic fills or the powered paired sample.

## Reproduce

```sh
python -m research.edge_search_120.b_replay
python -m pytest -q research/edge_search_120/b_tests.py
```

Run at the repository root in its Python environment. The replay verifies the frozen protocol and input hashes before rebuilding the 638-row candidate/control ledger, per-series/date coverage, scores and diagnostics offline. The raw owned-inventory snapshot is `169e1c8d`. It contained 23,141 cost-cache files with no target event IDs. Quote and transaction requests were GET-only, cached, and partitioned using the runtime historical cutoff. The extract includes raw source hashes and request records. To produce a separate acquisition, set `KALSHI_B_RESEARCH_OUTPUT` and `KALSHI_B_RESEARCH_CACHE` to fresh directories and run the B modules in this order: `b_inventory`, `b_weather`, `b_public list`, `b_receipts`, `b_twc`, `b_public quotes`, `b_tape`, `b_candle_audit`, `b_receipt_audit`, `b_prior_weather`, `b_depth_access`, `b_provenance`, then `b_replay`. The owned-data scan requires the original mounted snapshot.
