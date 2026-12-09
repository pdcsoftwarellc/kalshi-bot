# ETH prices during the frozen 60-second delay

All 11 historical signals had ETH bid and ask observations at both timestamps. The eight signals whose offer rose above the frozen cap gained 7.50¢ on average at midpoint. A hypothetical immediate purchase and sale 60 seconds later retained 3.11¢ after crossing both spreads and paying both fees. The three signals that stayed within cap lost 17.17¢ at midpoint and 21.03¢ after costs. This association is descriptive. The original strategy learns whether the cap holds only after the 60 seconds have elapsed.

Across all 11 signals the average aligned midpoint rose 0.77¢. The decision ask and entry fee consumed 2.11¢ against that midpoint gain. Selling at the arrival bid and paying the exit fee consumed another 2.14¢, leaving **−3.47¢ per immediate round trip**. Eight signals moved favorably at midpoint and six retained a gain after costs. The three later-period signals averaged +2.81¢ after both fees, while the eight development signals averaged −5.83¢. Only the December 4 signal arrived within cap in the later period. The later-period unfiltered rule supplied 131 fully priceable directions with mean midpoint change +2.32¢ and immediate net markout −1.65¢. The corresponding development figures were 142 directions, +0.71¢ and −3.22¢.

All values below are cents per contract on the chosen side. Each decision is six minutes before the UTC contract expiry. Entry cost includes the dated taker fee. Net markout assumes buying the observed decision ask and selling at the arrival bid, with both fees and no financing. These archive candles do not report displayed size. The formal strategy's hold-to-settlement cash results use a different holding period.

| Decision UTC, 2026 | Period | Side | Decision bid/ask | Entry cost | +60s bid/ask | Bid change | Ask change | Mid change | Net markout | Within cap |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| Nov 01 14:24 | Development | NO | 32 / 33 | 34.55 | 15 / 16 | −17 | −17 | −17.0 | −20.45 | Yes |
| Nov 11 09:24 | Development | NO | 29 / 30 | 31.47 | 34 / 36 | +5 | +6 | +5.5 | +0.95 | No |
| Nov 11 21:24 | Development | YES | 49 / 50 | 51.75 | 51 / 52 | +2 | +2 | +2.0 | −2.50 | No |
| Nov 12 19:24 | Development | NO | 28 / 30 | 31.47 | 32 / 33 | +4 | +3 | +3.5 | −1.00 | No |
| Nov 16 14:24 | Development | NO | 69 / 70 | 71.47 | 74 / 75 | +5 | +5 | +5.0 | +1.18 | No |
| Nov 16 18:24 | Development | YES | 32 / 33 | 34.55 | 44 / 45 | +12 | +12 | +12.0 | +7.72 | No |
| Nov 16 19:24 | Development | NO | 48 / 49 | 50.75 | 15 / 16 | −33 | −33 | −33.0 | −36.65 | Yes |
| Nov 18 06:24 | Development | NO | 66 / 67 | 68.55 | 74 / 75 | +8 | +8 | +8.0 | +4.10 | No |
| Dec 02 21:24 | Later temporal | NO | 39 / 40 | 41.68 | 48 / 51 | +9 | +11 | +10.0 | +4.57 | No |
| Dec 04 02:24 | Later temporal | NO | 31 / 32 | 33.53 | 29 / 31 | −2 | −1 | −1.5 | −5.98 | Yes |
| Dec 06 09:24 | Later temporal | YES | 28 / 29 | 30.45 | 42 / 43 | +14 | +14 | +14.0 | +9.84 | No |

Six separately captured October 25 controls had at least one contract at both the required entry offer and the later bid. Mean 60-second markout was +8.61¢ on archive prices and +8.57¢ on independently received depth. Direct-minus-archive differences ran from −0.22¢ to zero, with a median of zero. The one-day sample contained zero filtered signals. [October book source](https://huggingface.co/datasets/KalshiEye/kalshi-order-book-sample/tree/1547cd11c706cf932af1620d53b584a8d9cb19eb)

Run `python -m research.edge_search_120.c_markout` offline. The full directional ledger retains 273 unfiltered opportunities. The exact signal CSV also includes fee components, entry and exit half-spreads, and midpoint marks. [Signal CSV](signals.csv) · [Unfiltered event ledger](event_ledger.json.gz) · [Group statistics](summary.json)
