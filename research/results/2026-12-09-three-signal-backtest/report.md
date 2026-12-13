# NBA timeout leaders were the only side profitable under both execution checks

**The NBA leader at a fourth-quarter timeout merits a forward paper test.** Buying one YES on the team ahead by 1–3 points earned $2.59 on 35 displayed entries and $2.07 on 30 entries supported by a subsequent public trade. All three originally selected teams lost money under both execution checks. The football defense earned 13¢ at displayed asks and lost $1.99 with trade confirmation.

The replay covers the frozen November 21–December 9 recordings. Of 156 eligible games, the selected side had 113 timely, usable quotes and all 113 settled by the cutoff. Each simulated entry buys one contract at the first subsequent sized ask within 30 seconds and holds to the official payout. Cost includes the dated taker fee, rounded to the direct-member balance precision. The trade check requires at least one cumulative contract of non-block YES buying at that ask or cheaper within the following 15 seconds. It provides evidence of trading activity at the entry price. A particular order could miss. [Frozen rules and methods](protocol.md) · [Kalshi trade fields](https://docs.kalshi.com/api-reference/market/get-trades) · [Kalshi fee rounding](https://docs.kalshi.com/getting_started/fee_rounding)

| Signal and team bought | Eligible games | Displayed entries | Net | ROI | Trade-supported entries | Net | ROI |
|---|---:|---:|---:|---:|---:|---:|---:|
| NBA timeout, trailing team | 46 | 35 | −$4.01 | −28.64% | 34 | −$3.44 | −25.58% |
| NBA timeout, leading team | 46 | 35 | +$2.59 | +11.57% | 30 | +$2.07 | +10.91% |
| Football fourth-and-short, offense | 64 | 44 | −$1.67 | −6.03% | 28 | −$0.17 | −1.06% |
| Football fourth-and-short, defense | 64 | 44 | +$0.13 | +0.70% | 36 | −$1.99 | −13.30% |
| NHL opening goal in first five minutes, scoring team | 46 | 34 | −$0.90 | −3.91% | 25 | −$0.03 | −0.19% |
| NHL opening goal in first five minutes, conceding team | 46 | 34 | −$0.44 | −3.56% | 25 | −$2.30 | −24.77% |

ROI is total settled net divided by fee-inclusive cost. Each side uses its own contemporaneous team-market quote, size and tape. An unfilled game earns zero. [Game-level quotes, trade evidence, fees and settlements](events.json) · [Returns and uncertainty](metrics.json)

## What supports a paper test

The NBA rule buys the leader at the first recorded Q4 timeout with 1–3 points between the teams and time on the clock. The feed must mark a timeout within the previous 30 seconds. The timeout caller is unknown. The 30 trade-supported buys spanned 11 dates, won 21 times and cost $18.9335. They earned $1.1672 in November on 21 entries and $0.8993 in December on nine. The December slice is retrospective.

Adding 1¢ of cost to every supported entry still leaves **+$1.77 and +9.18% ROI**. Removing the single best game leaves +$1.44. Removing the best calendar date leaves +$0.57. Across all 46 eligible games the rule averaged +4.49¢ per opportunity, with a descriptive whole-date 95% interval of −5.21¢ to +14.19¢. The six-direction adjusted interval is −8.01¢ to +17.13¢. Fresh games are needed to establish a repeatable advantage.

## Does waiting for the timeout add anything?

After seeing the directional results, I tested an ordinary-play comparison across every recorded NBA game. It buys the leader at the first explicitly non-timeout observation that satisfies the same Q4 margin, play freshness, clock and quote checks. It produced 61 signals, including all 46 games with timeout signals.

| Same 46 games | Timeout leader | Ordinary-play leader | Timeout minus ordinary play |
|---|---:|---:|---:|
| Displayed asks | +$2.5921 on 35 entries | +$2.4333 on 44 | +$0.1588 |
| Trade-supported asks | +$2.0665 on 30 entries | +$0.3366 on 36 | +$1.7299 |

Across all 61 games reached by either rule, ordinary-play leaders earned $3.35 on 58 displayed entries and $0.01 on 43 trade-supported entries. The timeout rule remained at $2.59 and $2.07 respectively. In 43 of the 46 common games the ordinary-play signal came first. The median elapsed-time difference was 4.9 minutes, and the team in front could change. The paired trade-supported advantage on the common games was +3.76¢ per game, with a whole-date 95% interval of −5.65¢ to +12.17¢. The timeout's incremental value is still uncertain. [Ordinary-play comparisons and evidence](nba-control.json)

## Same-game checks for the original six directions

On the 29 NBA games with confirming trades on both teams, the leader earned $1.5339 and the trailer lost $2.7113. Both sides had tape support in 25 football games, where the offense earned $0.2719 and the defense lost $1.1693, and in 19 NHL games, where the scoring team earned $2.0003 and its opponent lost $2.7545. Those common-fill subsets are determined after the entry decision. Standalone returns in the main table include every fill supported for that side. The football teams each had 44 valid asks, with 43 games in common.

For a paper trial, use the unchanged timeout and ordinary-play rules side by side. Record signal time, chosen team, the next ask and displayed size, subsequent trade evidence and settlement for every eligible game. Use fee-inclusive net per eligible game as the primary comparison, retaining misses at zero.

## Reproduce the results

Run `.venv/bin/python -m research.three_signal_backtest` for the frozen-ledger summaries. Add `--collect` to rebuild the price, settlement and trade joins from the original recorder rows and cached public receipts. Run `.venv/bin/python -m research.three_signal_nba_control` for the exploratory ordinary-play comparison. All cash in the event ledgers uses $0.0001 units. [Original coverage ledger](../2026-12-09-unused-fact-coverage.jsonl) · [Main replay](../../three_signal_backtest.py) · [Ordinary-play replay](../../three_signal_nba_control.py)
