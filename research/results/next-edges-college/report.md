# Men's college underdog passive entry

**Drop this 60-second, one-cent-lower replacement from consideration for the next paper slot.** On the 235 account-accessible games with decision clocks and schedules, actual ask entries earned **+0.65¢ per game**. The passive arm's strict-through estimate ranges from **−0.39¢ to +0.23¢ per game**, with a **−1.04¢ to −0.42¢ paired difference**. These are in-sample bounds under a stated fill model. The December 7 partial holdout supplied zero signals.

| Cohort | Games | Actual ask net ¢/game | Passive minus actual ¢/game, lower to upper |
|---|---:|---:|---:|
| Development, Nov 21–30, clock and access observed | 182 | +0.30 | −0.5625 to −0.0021 |
| Exploratory replication, Dec 1–6, clock and access observed | 53 | +1.85 | −2.67 to −1.85 |
| Both periods, clock and access observed | 235 | +0.65 | −1.04 to −0.42 |
| Same clocked dates, with historical account constraints | 288 | +0.53 | −0.85 to −0.34 |
| All accepted, including 36 games with unknown timing | 271 | +0.85 | −4.15 to +2.91 |
| All signals, including account skips and unknown timing | 324 | +0.71 | −3.47 to +2.43 |

## What accounts for the difference

The actual ask buys earned 152.17¢ on 10,647.83¢ of fee-inclusive cost across the 235 paired games, a +1.43% return. Only three passive bids had at least one contract of ordinary opposite-aggressor volume strictly through the bid after arrival and before expiry. In every one of the three, the minute's ask range included both the passive bid and a higher price. The archive permits either post-only rejection or acceptance. The other 232 games had no qualifying through-print. The sample has zero fills supported jointly by both noncrossing arrival evidence and a through-print.

If all three potential orders posted, Baylor–Alabama earned 53.56¢, Memphis–Wake Forest lost 48.44¢ and Robert Morris–IU Indianapolis lost 43.43¢. The passive arm would have spent 138.31¢ including fees, earned **−38.31¢**, and returned **−27.70%**. Buying one cent lower saved 3.00¢ and paying maker fees saved another 3.91¢ on those three games. Forgoing the other 107 winners and 125 losers gave up **197.40¢** of actual net. The resulting paired difference is −0.81¢ per game. If every ambiguous post was rejected, the passive arm earned zero, trailing the actual buys by 0.65¢ per game. The sign-aware upper endpoint assumes only the winning game posted. It still trails the original ask strategy on the clocked sample.

With one cent of extra all-in cost on every filled contract, the three-fill scenario returned −29.23%. Applying that stress to both arms gives a paired difference of +0.18¢ per game because the actual arm filled 235 times. Removing Baylor–Alabama leaves two losing passive entries, a −100% return and −0.82¢ per game versus the same remaining controls. The fully evidenced passive arm deployed zero capital in November and December. Potential fills numbered two in November and one in December, about 5.7 per 30.44 days over the 16-day clocked study.

Whole-date bootstrap resampling across 14 accepted-game dates gives 97.5% intervals of **−7.59¢ to +5.66¢** for the lower paired endpoint and **−7.07¢ to +6.30¢** for the upper paired endpoint. Both intervals cross zero. The endpoint range in the table describes execution ambiguity on the observed sample. The wider resampling intervals describe uncertainty across game dates.

## How much queue position could matter

A through-print excludes a trade exactly at the bid. **Seventy-two** additional games had at least one opposite-aggressor contract trade at the passive bid and no qualifying through-print. Crediting all 72 at the frozen price and fee gives **−38.03¢** on those games. Crediting every touch-eligible game and all three possible through-fills gives **−76.34¢**, or −0.32¢ per game and −0.97¢ per game versus the actual entries. Selective fills can change that answer. Permitting an arbitrary subset of the 75 games gives extreme descriptive paired bounds of **−8.73¢ to +7.11¢** per game.

The price-time queue, subsecond quote path, post-only acknowledgments and market impact of changing the original order were unobserved. In a separate check of the same series, the snapshot contains 23 actual filled resting orders in other rules. At 80¢, 22 orders paid 0.28¢ in fees per contract. At 60¢, one paid 0.42¢. These match the maker fee model. The worker's existing paper logic recorded 22 of the actual fills and expired one. Those orders used different prices and lifetimes and cannot validate the proposed bid's fill rate. [Kalshi order book](https://docs.kalshi.com/getting_started/orderbook_responses) · [Public trades](https://docs.kalshi.com/api-reference/market/get-trades)

## Denominators, timing and fees

The immutable December 6 review inputs reproduced **266 actual fills on 319 completed signals, +1.35% fee-inclusive lift, and a 95% date interval from −9.56% to +12.42%**. SSD snapshot 169e1c8d extends the count to 324 signals across 324 games. All 271 accepted actual entries filled and settled. The other 53 consisted of 45 balance rejections and eight exposure skips. Normalizing recorded costs and fees by filled quantity, the 271 actual entries earned 229.70¢ on 12,270.30¢ of cost, a +1.87% return. The fixed-account comparison assigns zero to both policies for the 53 constrained signals. Releasing funds earlier might alter subsequent eligibility and was outside the replay.

The saved `placed` timestamp is the trader's loop start. Its `start` field stores the pregame underdog price. The protocol uses the first whole second after the clock on the logged order line, joined on ID, event, side and price. That signal clock falls 4.61–25.03 seconds after loop start. The 288 matching stdout lines are pinned here. Every one of these signals also had a previously recorded scheduled tip and a successful game-recorder heartbeat within 30 seconds. The 36 earlier games on November 19–20 lacked both the supplemental stdout entry and the predecision schedule. Full-snapshot bounds allow a fill or a miss on each of those games, retaining its actual settled payoff and dated entry fee.

The post-only bid arrives at signal +2 seconds and expires at the earlier of signal +60 seconds and the known tip. The archival ask minimum and maximum for the arrival minute are used solely to constrain possible execution. The offer for NO is derived from YES bid extrema. Every ambiguous fill remains labeled. The original arm uses actual exchange cash and fees per filled contract and the realized side payout. The series fee feed reports quadratic fees with maker charges, multiplier one, effective November 15, 2025, and no applicable event overrides. [Frozen protocol](../../next_edges/college-protocol.md) · [Candlesticks](https://docs.kalshi.com/api-reference/market/get-market-candlesticks) · [Fee changes](https://docs.kalshi.com/api-reference/exchange/get-series-fee-changes)

## Sample and collection cost

Development data imply about **25,251 to 27,502 accepted games** for 80% power to detect a +1¢ paired improvement, conditional on the all-ambiguous-rejected versus all-ambiguous-accepted scenarios. The calculation uses ten development dates with 182 qualifying games, date-clustered variance and two-sided alpha 0.025. That is about **1,387–1,511 in-season observation days** at the development pace. Even collecting 16 potential strict-through fills would take roughly 85 in-season days at the pooled pace. There is no measured arrival-confirmed fill rate from which to forecast the time for 16 such fills. A future queue study would need a timestamped book at order arrival, the size ahead at the bid, subsequent book changes, trade IDs and, wherever available, actual order acknowledgments and fills under the same lifetime.

## Reproduce

From this worktree root, run the offline command below. It recomputes the full event ledger and metrics using the portable inventory and compressed public inputs. The input manifest contains snapshot hashes, the pinned stdout extract hash, and the rate-limited public GET manifest's request hashes are individually recorded. Both live/historical cutoffs were October 8, 2026 for settlements and trades during acquisition. The 242 request keys consist of four cutoff/fee requests, 235 narrow trade windows, and three exact arrival candles. The extract contains 619 bounded, deduplicated trade rows. The existing 23,141-response cache was inventoried before acquisition. Anonymous candles with a matching end timestamp alone did not establish a one-minute interval.

```sh
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.next_edges.college_replay
(cd research/results/next-edges-college && shasum -a 256 -c SHA256SUMS)
```

The optional acquisition commands reproduce the source inventory from the SSD extract and make a new public GET extract into a separate directory. Later exchange acquisition cutoffs may differ.

```sh
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.next_edges.college_inputs inventory
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.next_edges.college_inputs backfill --directory data/processed/college-passive-reacquisition
```

[Event-level ledger](events.csv) · [Coverage and benchmark](inventory.json) · [Metrics](metrics.json) · [Request manifest](requests.json) · [Public inputs](public-inputs.json.gz) · [Pinned order-clock lines](stdout-order-lines.txt)
