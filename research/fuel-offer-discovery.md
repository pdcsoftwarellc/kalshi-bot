# Buying intraday gasoline and diesel offers

Two rules and a favorite baseline were replayed on daily U.S. gasoline and diesel contracts from September 24 through November 21, 2026. The first 38 target dates form the development period. The last 21 were held out for these rules. Earlier research had examined November fuel settlements for a different strategy.

The scan covered 2,290 contracts. It found 2,015 qualifying offer observations across 102 of 118 commodity-days. A contract can appear at several checkpoints, and both sides can qualify. Each rule could submit only one simulated one-contract order per commodity-day.

| Commodity and rule | Development wins / fills | Development net | November wins / fills | November net |
| --- | ---: | ---: | ---: | ---: |
| Gasoline, neighbor discount | 12/24 | +$1.24 | 2/6 | −$0.03 |
| Gasoline, 30-minute move | 10/18 | +$0.61 | 2/4 | −$0.68 |
| Gasoline, favorite | 10/21 | −$3.87 | 3/4 | +$0.15 |
| Diesel, neighbor discount | 0/0 | $0.00 | 0/1 | −$0.37 |
| Diesel, 30-minute move | 2/3 | +$0.17 | 0/3 | −$1.11 |
| Diesel, favorite | 0/2 | −$1.18 | 3/3 | +$0.86 |

The November gasoline discount trades lost 15¢ with an extra 2¢ of entry cost per fill. Requiring a matching buyer within one minute produced −24¢. A separate test requiring an opposing seller to trade strictly through the intended bid within five minutes produced +15¢ on three fills. The five-day block bootstrap interval for primary November P&L per gasoline market day ran from −8.10¢ to +7.86¢.

## Earlier gasoline check

After seeing the November results, the same rules were run on every gasoline board from August 1 through September 23. This separate block added 54 target dates and 981 contracts. The discounts that looked attractive in development lost $7.40 on 28 fills here. Requiring an opposing seller to trade through the bid still lost $3.22 on 24 fills.

| Gasoline rule | Earlier wins / fills | Earlier net | Net across all three periods |
| --- | ---: | ---: | ---: |
| Neighbor discount | 6/28 | −$7.40 | −$6.19 |
| 30-minute move | 10/19 | +$1.15 | +$1.08 |
| Favorite | 18/31 | −$2.54 | −$6.26 |

Gasoline momentum had 41 primary fills across the three periods. Charging 2¢ more per fill left 26¢ total. Both the November loss and the small margin make a capital increase hard to justify. Pooling gasoline and diesel, November momentum lost $1.79 across seven fills. Its favorite baseline earned $1.01 on seven fills that month after losing $5.05 in development.

## How an order qualified

- Every 15 minutes from 1 to 3 p.m. Eastern on the preceding day, inspect strikes open at that instant. The latest two-sided quote must be at most two minutes old, with a spread of at most 6¢ and a buy offer of 20–80¢. At the first qualifying checkpoint each rule chooses one order and uses its daily slot even if it misses.
- **Neighbor discount.** Estimate a contract's price from the bids on the same side of its immediately lower and higher strikes. Interpolate linearly in log odds using strike spacing. Both neighbors need a two-sided quote no older than five minutes and a spread of at most 10¢. Their YES midpoints must descend or stay flat as the strike rises. Choose the largest discount that leaves at least 3¢ after the entry fee. The estimate depends on the shape of the price curve between strikes.
- **30-minute move.** Choose the side whose midpoint rose the most over the preceding 30 minutes, with a minimum 5¢ rise and a quote within two minutes of both observations. **Favorite baseline.** Buy the favored side of the qualifying contract whose midpoint is nearest 50¢. A tied midpoint selects YES. Remaining ties use ticker and then side. Each rule runs independently.
- **Execution and fees.** Starting two seconds after the scan, look for an ordinary same-side buyer of at least one contract at the quoted ask or better within five minutes. Charge the full quoted ask and the general taker fee rounded up to a whole cent per contract. Hold through settlement and score a missed order at zero. The separate trade-through and one-minute checks use the original order choices. Historical trade evidence approximates execution. Available depth, queue position and live fills were unobserved. [Kalshi public candles](https://docs.kalshi.com/api-reference/market/batch-get-market-candlesticks) · [Kalshi public trades](https://docs.kalshi.com/api-reference/market/get-trades) · [Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

Run `.venv/bin/python research/fuel_offer_discovery.py` from the repository root. The per-day decisions, quote timestamps, trade IDs and summaries are in `data/processed/fuel-offer-discovery/`.
