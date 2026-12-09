# Sunday TSA daily versus weekly prices

**Drop the fixed 6 p.m. Eastern Sunday rule.** None of the nine overlapping weeks had both six observable prior counts and a priceable pair. December 6 had active quotes in both markets, but the archived TSA table and settled daily contracts provided only Monday–Thursday counts. November 29 had all six counts and four bracketed weekly strikes, but none of its 15 Sunday daily strikes had a candle ending in the decision minute.

| Coverage through December 7, 2026 at 23:46:17 UTC | Result |
|---|---:|
| Overlapping Sundays, October 11–December 6 | 9 |
| Sunday daily / weekly contracts open at the checkpoint | 135 / 189 |
| Weeks with six counts evidenced before the checkpoint | 1 |
| Weeks with a fresh two-sided candle somewhere on each board | 1 |
| Weeks with six counts and a fresh directly comparable pair | 0 |
| Supported paired fills, October / November / partial December | 0 / 0 / 0 |
| Weeks with seven first-published daily counts and a weekly settlement for comparison | 8 |

**The missing data are consequential.** On eight Sundays, Friday and Saturday counts lacked a timestamped observation by 6 p.m. On each of those weeks, the archived TSA page stopped at Thursday. Each of the nine timestamped captures described weekday updates with possible holiday delays. For Thanksgiving week, the November 29 capture showed counts through Friday. Kalshi's Saturday daily market established the final required first-published count at 15:00:45 UTC on Sunday, eight hours before the checkpoint. A later daily settlement establishes a conservative availability time. The absence of an earlier dated source leaves an input unknown. [November 22 TSA capture](https://web.archive.org/web/20261122205951id_/https://www.tsa.gov/travel/passenger-volumes) · [November 29 TSA capture](https://web.archive.org/web/20261129091521id_/https://www.tsa.gov/travel/passenger-volumes) · [Saturday daily event](https://external-api.kalshi.com/trade-api/v2/events/KXTSAD-26NOV28)

**What the comparison measures.** With all seven days published, the weekly average is the seven-day sum divided by seven, rounded to the nearest passenger. Weekly YES above integer K requires Sunday screenings of at least 7K + 4 minus the first six days' sum. On November 29 the six counts totaled 14,614,573. The weekly 2.45 million strike therefore mapped to a Sunday minimum of 2,535,431, between daily strikes at 2.5 and 2.6 million. A buyer of weekly YES would pair it with NO on the 2.6 million daily strike. A buyer of weekly NO would pair it with YES on 2.5 million. With identical settlement inputs each pair pays at least 100¢ at settlement. The replay prices both legs at executable-side minute-close offers plus separate one-contract taker fees, and would reprice a positive candidate at +60 seconds. No pair reached the decision-pricing step. A missing quote has blank P&L. Return, paired improvement, worse-price stress and date-clustered uncertainty are unestimable. [Week-level ledger](weeks.csv) · [All eight bracket comparisons](brackets.csv)

**Settlement basis.** The daily rule uses the first nationwide count, while the weekly rule includes eligible revisions before expiration and averages across the days available. For the eight weeks with all seven settled daily counts, the rounded mean of first prints equaled the realized weekly expiration value every time. The largest observed discrepancy was 0 passengers. October 11 lacks four daily first-print contracts because the daily series began on October 9. Even eight agreements leave revision and missing-day risk in a future pair. [Weekly contract terms](https://assets.kalshi.com/contract_terms/TSAW.pdf) · [Daily event rules](https://external-api.kalshi.com/trade-api/v2/events/KXTSAD-26NOV29)

**Collection implication.** The missing observation is a Sunday with a timestamped complete six-day sum and simultaneous one-contract depth on a bracketed daily and weekly pair at the frozen checkpoint and arrival. Ten such independent weeks require at least ten weeks even under perfect coverage. The observed complete-count frequency of 1/9 suggests roughly 90 weeks just to see ten complete-count Sundays if that short, holiday-dependent rate persisted. Zero priceable pairs leave the wait for ten supported pairs unknown. A dedicated collection run is unwarranted at this checkpoint.

## Reproduction

The offline bundle contains compact market rules, settlement timestamps, strike ladders, exact-minute bid/ask observations, archived predecision TSA table extracts, vintage URLs and hashes, per-request hashes and series fee changes. The owned inventory scanned 23,141 responses and identified 15 matching response files with 663 daily-market ticker records plus candle or trade coverage on other windows. It reused settled daily observations from the owned market listings. The public catalog contained 60 dated daily events and 281 dated weekly events through the snapshot date. The 50 public Kalshi GET request keys include catalog pagination, a runtime cutoff, recent market and candle data, and fee data. The settlement and trade cutoffs both returned October 8. Each series reported quadratic taker fees at multiplier one with no published historical change or applicable event override. The quotes are candle estimates with unknown displayed size. All nine weeks are exploratory. [Frozen protocol](../../next_edges/tsa_protocol.md) · [Coverage manifest](coverage.json) · [Portable data](inputs.json.gz)

From the worktree root, use the existing Python environment.

```sh
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.next_edges.tsa
(cd research/results/next-edges-tsa && shasum -a 256 -c SHA256SUMS)
```

To repeat acquisition into a separate directory, use the same command with `build --directory data/raw/tsa-new-acquisition`. That stage uses the restored SSD cost cache under `data/raw/edge-169e1c8d/data/raw/cost-research-v1`, official public Kalshi GETs, and archived copies of TSA's own table. The offline replay uses the bundled extract.
