# Tennis match-winner rules across 2026

**None of the four new rules qualified for year-round paper testing.** Across 6,593 distinct 2026 matches, the recent-winner rule produced the most promising summer result. It buys the player whose last exchange-settled match was a win within 48 hours when the opponent’s last settled match was at least 72 hours earlier. The first sample returned +56.2% on nine fills. A second sample returned +37.3% on four fills. The larger follow-up lost **$2.67 on $30.11 spent across 82 modeled fills (−8.9%)**.

In the follow-up, July–September earned **$2.31 on 20 fills (+33.5%)**, followed by a **$2.45 loss on 21 fills (−30.6%)** from October through December 9. July–September was profitable in all three samples, all from the same summer. September supplied $1.78 of the focused sample’s $2.31 summer gain on four fills. Its summer 95% date-clustered return interval ran from −18.9% to +88.8%. A second summer would test whether this seasonal pattern repeats.

## Primary sample

From 69,813 eligible listings across six tours, the primary sample contains 2,295 matches and 876 with a qualifying entry quote. The retrieved Challenger listings begin in January 2026 and ITF listings begin in April 2026. The main tours have listings back to June 2025.

Each period shows modeled one-contract fills and fee-inclusive return on the amount spent. The last three columns cover the whole primary sample. Dates are unique UTC signal dates with a settled modeled fill. Overlapping rules can enter the same match.

| Rule | Jan–Jun | Jul–Sep | Oct–Dec 9 | Fill dates | Total cost | Net |
|---|---:|---:|---:|---:|---:|---:|
| Elo win probability ≥10 percentage points above market | 10 / +15.4% | 7 / −37.9% | 5 / −41.9% | 22 | $7.23 | −$0.96 |
| 55–80¢ favorite confirmed by Elo | 15 / −2.3% | 10 / −9.7% | 7 / −18.0% | 31 | $21.56 | −$1.76 |
| Win within 48h, opponent’s last result ≥72h ago | 6 / +57.8% | 2 / +80.6% | 1 / −100.0% | 9 | $3.84 | +$2.16 |
| Favorite up 3–10¢ | 0 / — | 1 / −100.0% | 0 / — | 1 | $0.73 | −$0.73 |
| 55–80¢ favorite (benchmark) | 25 / −3.8% | 19 / −2.9% | 14 / −27.7% | 54 | $38.47 | −$3.67 |

## Replication on different matches

The next hash-ranked matches supplied another 1,199 events and 515 qualifying quotes across July–December. The July–December portions of both samples share calendar dates and can include the same players. The final column charges an additional 1¢ for every settled modeled fill across both replication periods.

| Rule | Jul–Sep fills / ROI | Oct–Dec 9 fills / ROI | Signals → settled fills | Fill dates | Net | Net with 1¢ extra |
|---|---:|---:|---:|---:|---:|---:|
| Elo win probability ≥10 percentage points above market | 5 / +77.5% | 6 / +17.0% | 139 → 11 | 11 | +$1.64 | +$1.53 |
| 55–80¢ favorite confirmed by Elo | 8 / +17.4% | 6 / −48.7% | 201 → 14 | 14 | −$1.01 | −$1.15 |
| Win within 48h, opponent’s last result ≥72h ago | 2 / +11.9% | 2 / +77.6% | 47 → 4 | 4 | +$0.54 | +$0.50 |
| Favorite up 3–10¢ | 0 / — | 0 / — | 0 → 0 | 0 | +$0.00 | +$0.00 |
| 55–80¢ favorite (benchmark) | 11 / +21.8% | 11 / −27.8% | 320 → 22 | 22 | −$0.31 | −$0.53 |

Neither Elo rule earned a reproducible seasonal return. Buying a player priced below Elo lost in both primary validation periods and gained in both replication periods, with five to seven scored fills per period. The Elo-backed favorite lost money in autumn in both samples. The rising favorite produced one modeled fill across the two samples. The benchmark favorite also lost money in autumn in both.

## Focused test of the recent winner

The initial gain on nine fills led us to select this rule for a larger test before reading the replication results. The history condition was already present at the 30-minute gate in 8,753 remaining matches. Sampling up to 180 per tour and quarter supplied 3,099 additional, distinct matches. Of those, 1,071 had a usable entry quote. The same player still qualified within the 15–85¢ price band in 901 matches. Settlement time measures exchange-recorded results, so a 72-hour gap can include matches absent from these listings.

| 2026 period | Signals | Settled fills | Fill dates | Total cost | Net after fees | ROI |
|---|---:|---:|---:|---:|---:|---:|
| Jan–Mar | 161 | 15 | 10 | $5.90 | −$2.24 | −37.9% |
| Apr–Jun | 227 | 26 | 15 | $9.30 | −$0.30 | −3.2% |
| Jul–Sep | 303 | 20 | 16 | $6.90 | +$2.31 | +33.5% |
| Oct–Dec 9 | 210 | 21 | 16 | $8.02 | −$2.45 | −30.6% |
| All | 901 | 82 | 57 | $30.11 | −$2.67 | −8.9% |

Twenty-six of the 82 filled contracts paid the full $1 at settlement. January had zero modeled fills, and December 1–9 had two. For July–December the 95% date-clustered interval for return was **−35.5% to +34.0%**. Adding 1¢ per fill left −$0.55 in those months. Removing the best signal date left −$1.04. Waiting 60 seconds to post produced −$0.59 on 35 fills. Taking the ask with a supporting trade produced −$0.30 on 27 fills. [Focused metrics](recent-winner-followup/metrics.json) · [Focused match ledger](recent-winner-followup/matches.jsonl.gz)

### Focused test by month

| 2026 | Signals | Fills | Net | ROI |
|---|---:|---:|---:|---:|
| Jan | 22 | 0 | +$0.00 | — |
| Feb | 43 | 3 | −$0.35 | −34.6% |
| Mar | 96 | 12 | −$1.89 | −38.6% |
| Apr | 95 | 14 | −$0.74 | −15.6% |
| May | 60 | 5 | +$0.08 | +3.9% |
| Jun | 72 | 7 | +$0.37 | +14.0% |
| Jul | 77 | 8 | +$0.99 | +32.8% |
| Aug | 136 | 8 | −$0.46 | −18.7% |
| Sep | 90 | 4 | +$1.78 | +124.7% |
| Oct | 111 | 7 | −$1.31 | −45.6% |
| Nov | 73 | 12 | −$2.22 | −52.6% |
| Dec | 26 | 2 | +$1.08 | +117.4% |

### July–December by tour in the focused test

| Tour | Signals | Fills | Net | ROI |
|---|---:|---:|---:|---:|
| ATP | 119 | 11 | −$1.01 | −25.2% |
| WTA | 88 | 6 | +$1.31 | +69.1% |
| ATP Challenger | 202 | 13 | +$0.07 | +1.4% |
| WTA Challenger | 45 | 2 | +$0.19 | +13.8% |
| Men’s ITF | 34 | 5 | −$0.77 | −43.5% |
| Women’s ITF | 25 | 4 | +$0.07 | +7.5% |

## Primary sample by month

Cells show primary-sample settled fills and return on cost. An em dash denotes zero fills. Quotes count all primary matches with a usable two-sided entry. December runs through the 9th.

| 2026 | Quotes | Elo discount | Elo favorite | Recent winner | Rising favorite | Benchmark |
|---|---:|---:|---:|---:|---:|---:|
| Jan | 28 | 1 / −100.0% | 2 / −24.7% | 0 / — | 0 / — | 4 / −24.7% |
| Feb | 46 | 1 / +50.6% | 3 / −46.0% | 1 / +37.0% | 0 / — | 5 / −4.4% |
| Mar | 63 | 2 / +141.6% | 1 / +80.4% | 1 / +265.6% | 0 / — | 2 / −13.7% |
| Apr | 65 | 4 / −19.4% | 4 / −28.1% | 2 / +59.6% | 0 / — | 7 / −35.2% |
| May | 64 | 2 / −100.0% | 2 / +52.7% | 1 / +72.4% | 0 / — | 2 / +52.7% |
| Jun | 67 | 0 / — | 3 / +26.7% | 1 / −100.0% | 0 / — | 5 / +35.6% |
| Jul | 90 | 2 / +44.1% | 5 / −38.9% | 0 / — | 1 / −100.0% | 7 / −35.3% |
| Aug | 79 | 4 / −76.5% | 2 / −20.9% | 1 / +190.7% | 0 / — | 8 / −1.4% |
| Sep | 90 | 1 / −100.0% | 3 / +42.3% | 1 / +31.0% | 0 / — | 4 / +51.1% |
| Oct | 88 | 0 / — | 4 / +11.2% | 0 / — | 0 / — | 5 / −9.0% |
| Nov | 116 | 4 / −23.1% | 2 / −33.5% | 1 / −100.0% | 0 / — | 6 / −30.3% |
| Dec | 80 | 1 / −100.0% | 1 / −100.0% | 0 / — | 0 / — | 3 / −51.9% |

## How to read the estimate

The sample took up to 36 matches per opening month per tour. Its tour mix therefore differs from the mix of all exchange listings. The earliest tight, positive-volume minute 30 minutes to three hours after opening supplied the quote. The timing refers to market opening and can fall during play. Player features use only results the exchange had settled before the signal. Rest for one contract at the displayed bid, then hold to official settlement. Each modeled fill required at least one sold contract to trade strictly through the bid after a two-second delay and within 30 minutes. Apply the dated fee schedule and waivers using direct-member balance precision. Candle history omits queue position and displayed size. Returns are one-contract historical estimates. [Historical candles](https://docs.kalshi.com/api-reference/historical/get-historical-market-candlesticks) · [Historical trades](https://docs.kalshi.com/api-reference/historical/get-historical-trades) · [Fee rounding](https://docs.kalshi.com/getting_started/fee_rounding)

Rules had to earn a positive net on at least 20 fills in **each** validation period and earn a positive pooled net after adding 1¢ per fill. Both match samples use those thresholds. Only 2026 supplies a January-through-December comparison, with December 10–31 still unmeasured. Date-clustered bootstrap intervals resample full signal dates. The same player or tournament can appear on several dates. Four-rule adjusted intervals, later entry, buying at the ask, and opposite-side estimates are available in the metrics. [Frozen protocol](protocol.md) · [Primary metrics](metrics.json) · [Replication metrics](replication/metrics.json)

The three match ledgers record signal timing, prices, player information available at entry, modeled fills and settlement. To reproduce the estimates offline, run `.venv/bin/python -m research.tennis_calendar score` and repeat with `--replication` and `--focused`. The `collect` subcommand retrieves the underlying public data. [Backtest code](../../tennis_calendar.py) · [Primary ledger](matches.jsonl.gz) · [Replication ledger](replication/matches.jsonl.gz)

The existing set-two favorite paper rule uses the first-set break-point counts. Its earlier replay earned +7.17% on 44 supported entries, 42 from ATP Challenger, over November and December. Those recordings cover a different entry condition and a shorter part of the season. [Set-two favorite study](../2026-12-09-tennis-fact-backtest/report.md)
