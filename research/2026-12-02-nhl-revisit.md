# NHL overtime-loss rule revisited · December 2, 2026

**Keep the NHL rule off the paper schedule.** The additional games earned 68¢ after fees, of which 64¢ came from Toronto–Colorado on October 10, 2026. The full history lost **$7.44 on $39.44 of entries**. It trailed the same-game favorite by 17¢ in total. The formal classification remains **needs data** because the new sample was profitable and beat its control. The measured return and execution evidence do not earn it a forward slot.

## One unchanged rule, 79 additional games

Ten minutes before scheduled puck drop, buy the team coming off an overtime or shootout loss against a team coming off a regulation win. Each previous game must have taken place in the preceding seven league dates, with its result verified by a settlement available at decision time. Freeze the eligible side's ask on the alphabetically first team's contract. Simulate one buy limit at that cap from decision +2 to +60 seconds, expire any miss, and hold fills to settlement. The comparison buys the market favorite on the identical opportunity. Misses count as zero in both arms. The original protocol specifies the spread, midpoint, depth, aggressor, trade size and fee checks. [Original rule](2026-12-01-game-edges-protocol.md)

Before opening the additional games, I froze four disjoint blocks. They fill every previously untested regular-season date from the opening of 2025–26 through December 1, 2026. All 905 newly examined fixtures matched a two-team market. There were 79 eligible signals, including two missing decision-minute quotes. The first three blocks predate some or all of the original holdout. This is an exploratory historical replication. December 2 onward remains available for prospective work. I tried zero new rule variants. [Revisit protocol](2026-12-02-nhl-revisit-protocol.md)

| New regular-season block | Eligible games | Wins / fills | Cost → proceeds | Net | Paired advantage vs favorite |
| --- | ---: | ---: | ---: | ---: | ---: |
| Oct 7–Dec 31, 2025 | 61 | 14 / 24 | $12.90 → $14.00 | +$1.10 | +$3.38 |
| Apr 1–17, 2026 | 9 | 1 / 2 | $0.84 → $1.00 | +$0.16 | −$0.10 |
| Sep 29–Oct 19, 2026 | 7 | 2 / 5 | $2.20 → $2.00 | −$0.20 | −$0.33 |
| Dec 1, 2026 | 2 | 0 / 1 | $0.38 → $0.00 | −$0.38 | −$0.58 |

The favorite lost $1.69 on the same 79 new opportunities. The candidate improved on it by $2.37, or **3.00¢ per signal**, with a 95% game-date interval of **−5.25¢ to +11.47¢**. Across all 157 games that paired difference fell to **−0.11¢ per signal** (95% interval −5.83¢ to +5.73¢). The combined candidate's 32 wins in 77 fills paid 41.56¢ per contract against an average all-in cost of 51.22¢. Eliminating all $1.54 of fees still leaves a $5.90 loss on those same fills.

## What execution explains

The primary replay requires an ordinary opposing aggressor of at least one contract strictly through the cap on the exact ticker. Under the previously specified alternative check, a same-side buyer at the cap or better supported 26 new fills with **−8.88% lift**. A hypothetical fill at every valid ask plus fees produced **−2.19%** on the 77 additional quotes and **−11.26%** on all 154 quotes. This diagnostic includes entries for which the tape did not establish execution. Even that scenario lost money over the full history. [Kalshi historical data](https://docs.kalshi.com/getting_started/historical_data) · [Public trades](https://docs.kalshi.com/api-reference/market/get-trades) · [Fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

The additional sample supplied **zero** fills with a local sized listing read in the preceding 30 seconds. At the two December 1 decisions the latest available listing reads were about 35 minutes old. The original sample supplied one timely sized listing on a subsequently corroborated fill. Actual liquidity at the checkpoint therefore remains unresolved. The projected **7.79 fills per in-season month** in the added blocks also falls just below the original eight-fill screen. The preregistered 120-day prospective test was never enrolled. [Recorder](live_games.py) · [Original decision](2026-12-02-game-edges.md)

## Reproduce

Run `.venv/bin/python research/nhl_revisit.py report` for the offline result using the original and supplementary event ledgers. Use `.venv/bin/python research/nhl_revisit.py build` to replay from public-source caches or endpoints. Missing local recorder files limit the depth audit. Both commands write the per-block and pooled summaries to `data/processed/2026-12-02-nhl-revisit/summary.json`. [Analysis](nhl_revisit.py) · [Additional game ledger](results/2026-12-02-nhl-revisit.json) · [Original ledger](results/2026-12-01-game-edges.jsonl)

## Decision table

One signal per independent game. The 95% lift intervals use 10,000 resamples of whole game dates, pairing both arms and retaining misses. Monthly rates use every calendar day inside the stated in-season blocks. The full-history row includes the other two rows.

| Sample | Games / signals | Wins / fills | Fill rate | Lift | 95% lift interval | Net ¢/signal | Lift at 1¢ worse | Lift without best game | Tape fills/mo |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original two periods | 78 / 78 | 15 / 45 | 57.7% | −35.12% | −64.16% to −5.38% | −10.41 | −36.36% | −38.54% | 10.38 |
| Previously untested blocks | 79 / 79 | 17 / 32 | 40.5% | +4.17% | −35.67% to +42.50% | +0.86 | +2.16% | +0.25% | 7.79 |
| All eligible games | 157 / 157 | 32 / 77 | 49.0% | −18.86% | −42.28% to +4.92% | −4.74 | −20.42% | −20.72% | 9.12 |
