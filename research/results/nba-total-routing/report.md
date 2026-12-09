# NBA full-game total routing

**Drop the registered noon routing rule.** The standard board posted a lower YES ask in 41 of 41 observable decisions. The median price difference was 3¢. Under the series fees the router always chose standard. The earlier December 8 live example at a different strike and time was outside this test.

The standard and precise boards had matching event IDs for 170 games over 25 dates. At the registered noon Eastern checkpoint, 158 selected contracts had matching rules, strike and cash notional. 41 games had two valid decision quotes, 46 had two arrival quotes, and 25 had all four quotes. 5 showed positive volume or a bid/ask move in each of the four minutes.

The fixed purchase is YES at the lower median of the standard board's distinct open thresholds. At noon the router chooses the cheaper fee-inclusive ask and keeps that choice for the 12:01 arrival. Ties use the standard board. The control always uses the standard board for the identical purchase. One game can contribute one observation. Spot quotes from December 8 are outside this archive.

Mean savings per comparable game were **+0.00¢** over 25 games. Total modeled savings were +0.00¢. The route switched 0 times on those games. The alternative was still cheaper after 60 seconds in 0, tied in 0 and more expensive in 0.

The descriptive 97.5% date-clustered interval was +0.00¢ to +0.00¢. Average savings after charging a further cent to switched purchases were +0.00¢. Removing the largest saving gave +0.00¢ per remaining comparable game.

Cost improvement per eligible game remains unknown across the full 170-game cohort. A missing candle cannot establish the available offer, size or a zero-cost improvement. Among priced comparisons, 13 had dated event metadata supporting the fee on both boards. Other estimates assume the series fee applied. The public fee-changes endpoint returns pending changes only.

This route comparison measures purchase cost. A historical one-minute candle cannot establish display size or priority. The missing execution evidence is a one-contract offer captured on both tickers at the decision and again after 60 seconds.

[Registered rule](protocol.md) · [Selections](selection.json) · [Event ledger](event-ledger.json) · [Minute candles](quote-inputs.json.gz) · [Fee evidence](fees.json) · [Summary](summary.json)

Replay offline from the main checkout with `.venv/bin/python -m research.next_edges.nba_total_routing`.
