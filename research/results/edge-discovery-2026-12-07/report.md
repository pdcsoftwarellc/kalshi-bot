# December 7 edge-discovery decision

**Neither rule earns a prospective one-contract paper test.** The mention filter earned 198¢, but the unfiltered bids earned 334¢ on the same 27 completed events. The best NBA discount was 1.76¢ against a frozen 3¢ entry threshold.

| Rank and decision | Net ¢/eligible event | Paired improvement ¢/event (adjusted interval) | Candidate fills, Nov / Dec to cutoff | Fee-inclusive return | Return at 1¢ worse | Return without best event |
|---|---:|---:|---:|---:|---:|---:|
| 1. Non-sports mentions — collect more through the existing recorder | +7.07 across 28, +7.33 on the 27 pairs | −5.04 (−41.19 to +46.90) | 6 / 4 | +39.44% | +36.72% | +27.93% |
| 2. NBA points ladder — collect direct quotes | 0.00 across 31 priceable games | 0.00 across 31 joint skips; selected pairs 0 | 0 / 0 | No capital deployed | No fills | No fills |

The table uses exploratory event dates through December 6. The partial December 7 holdout contributed **zero scorable pairs**. The return columns divide net proceeds by deployed cost. Calendar counts include the partial months. Candidate fill evidence comes from trade prints for mentions. NBA candle estimates have unknown displayed size.

## Non-sports mentions

The snapshot supplied 142 eligible terms in 31 events, including 15 placements for three upcoming December 8 events. On event dates through December 6, the filter passed 10 of 127 terms. It skipped all five terms in the unresolved Zscaler event, so the candidate's zero there is known. Control P&L remains open. The other **122 terms across 27 events** form the paired comparison. All 112 filter skips on those pairs earned zero and stayed in the denominator. Ten candidate fills cost 502¢ and returned 700¢. The unfiltered control had 115 supported fills and seven observed misses. Across the 27 pairs it earned +12.37¢ per event.

Development through November 30 produced +4.47¢ net per paired event and +19.47¢ over control (15 events, five dates). The December 1–6 exploratory replication produced +10.92¢ net and **−35.67¢ versus control** (12 events, three dates). Resampling eight pooled event dates gives a 97.5% interval of 0.00¢ to +13.97¢ for candidate net per paired event. The corresponding improvement interval spans both signs. Candidate fills occurred on three dates. At 1¢ worse all-in cost on each filled arm, the candidate earned +6.96¢ per event and trailed control by 1.15¢. Removing the best candidate event, Victoria's Secret on December 3, left +5.04¢ per event and +0.73¢ over control on the other 26.

The recorded YES mirror lost 471¢ on the completed cohort. The stricter replay also gives YES −471¢, alongside NO +334¢. Both bids had qualifying prints on 108 of 122 terms. Within the ten filtered terms both bids filled every time. NO earned +198¢ and YES lost 156¢. The spread paid 42¢ in total across those ten two-sided positions.

**Execution check.** All 15 accepted one-contract NO orders in the capped opportunities belonged to the upcoming December 8 events. Comparing tape through the last recorded poll for each order, the through-print proxy identified seven of nine actual fills and agreed on the six orders still unfilled. Two filled orders had no qualifying through-print by that check. All nine actual fills paid the recorded bid and zero exchange fees. All 15 terms failed the flow filter and were used only to validate the unfiltered execution proxy. Subsequent outcomes are censored at the snapshot.

**Collection decision.** The missing observation is a new, settled, capped event with a complete pre-placement aggressor tape and matched control P&L. The development estimate for detecting a 1¢ paired improvement is **102,530 events** at 80% power. The date-clustered effective standard deviation was 103.86¢ per event, estimated from five dates. At the observed development pace of 15 complete events per 12 calendar days, 30 new pairs would take about 24 days. Six supported candidate fills in that interval imply about 32 days for 16 new fills. The power target would take about 82,024 days, or 225 years, at that pace. That horizon makes a dedicated campaign impractical. Retain the outcomes the existing recorder already collects.

## NBA player-points ladder

There were 103 recorded NBA games. All 68 previously catalogued points events dated November 21–30 appeared in the recorder. [December 2 series inventory](../2026-12-02-web-sources.json)

At 102 decisions the recorder had already received a scheduled tip and had a successful heartbeat within 90 seconds. The Charlotte–Toronto decision was still ahead of the snapshot. No decision fell inside one of the 26 observed heartbeat gaps longer than 90 seconds. The longest gap across the recording was 8 minutes 53 seconds.

The 102 decisions covered 5,363 listed player strikes. Only 2,249 had a bar ending in the decision minute. Another 1,340 of those bars lacked in-minute quote movement or trade volume, and three active books failed the two-sided quote check. That left **906 fresh two-sided strikes**. Among 2,415 rule-consistent adjacent triples, 54 had three fresh quotes and 51 passed the neighbor-width and monotonicity checks. Those 51 triples occurred in 31 games. The largest fee-inclusive discount was **1.76¢** in Toronto–Houston on December 1. All 31 games earned zero through an observed skip. In the other 71 elapsed decisions the data did not support a comparable triple. Those games have blank P&L in the ledger. Miami–Indiana on December 7 was one of them.

The control match denominator is zero selected games, so the match rate is undefined. There were zero orders requiring an arrival ask and zero overlapping actual points orders. Both 1¢ stress and deletion of any one priceable game leave net at zero. Resampling the 14 priceable game dates yields only zeros. An interval for trading performance and a development estimate of the sample needed to detect 1¢ are unavailable because the observed rule never traded.

**Collection decision.** Capture the complete player ladder with receipt timestamps and displayed size at the decision minute, then the selected and matched asks at 60 seconds of latency. The missing observation is a ≥3¢ candidate with an executable arrival ask, a matched control, and settlement of both. A pilot of 30 newly priceable games over at least ten dates would take about **16 in-season calendar days** at the observed pace of 31 priceable games in 16 days. The wait for a qualifying discount or for 16 candidate fills cannot be estimated from zero selections. This is a quote-collection pilot only. [Kalshi order-book data](https://docs.kalshi.com/getting_started/orderbook_responses)

## Accounting, pin and replay

The December 6 benchmark reproduced from that review's own state file and journal. The women's college 15¢ dip had **12 fills / 38 completed signals**, 846¢ of one-contract cost, 1,000¢ of settlement proceeds, and **+18.20%** lift. The original 5,000 game-date resamples give **−22.98% to +43.04%**. The return falls to +16.55% at 1¢ worse and +15.24% after the best game is removed. The extract retains the 38 accounting rows. [Pinned review](../2026-12-06-live-sizing-review.txt)

The analysis uses SSD snapshot `169e1c8d` from December 7 at 5:46:17 p.m. Central. The journal on disk is `journal.jsonl`. Inventory preceded public acquisition. The 23,141 anonymous cost-cache responses included 63 identifiable target strikes and five candle series for the November 28 Orlando–Washington game. One exact event listing request was reusable. The remaining 442 unique request keys came from public Kalshi GETs. Both settlement and trade-time cutoffs returned October 8 at 00:00 UTC, placing the needed rows in the recent endpoints. Requests were paginated where applicable, bounded in time and cached. The extract preserves 14,661 time-bounded, ID-deduplicated prints, market rules, eligible schedules, decision-minute quote times, and settlement values available at cutoff. It retains 259 fractional NBA settlement values among inventoried strikes. The recorder's winner-market listing was used for scheduling only. [Historical API](https://docs.kalshi.com/getting_started/historical_data) · [Public trades](https://docs.kalshi.com/api-reference/market/get-trades)

All 32 series returned quadratic fees with multiplier one, no reported historical series changes, and no applicable event overrides. The replay uses the dated change feed and the series setting when there is no reported change. Resting fills incurred zero modeled fees. The NBA discount includes the one-lot taker fee rounded up to centicent precision. Fees and settlement values are stored in the portable inputs. [Series fee changes](https://docs.kalshi.com/api-reference/exchange/get-series-fee-changes) · [Event overrides](https://docs.kalshi.com/api-reference/events/get-event-fee-changes) · [Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

The frozen protocol fixes the neighbor estimate, matching tolerances, tie-breaks, flow window, latency, expiry and event-date split. For the two hypotheses, each two-sided interval uses 97.5% coverage, equivalent to a Bonferroni familywise 95% comparison across the two hypotheses. Resampling uses 5,000 whole-date draws with seed 1207. The power calculation uses development data only. The independent review requires at least 30 paired eligible events or the larger powered sample, ten dates, 16 supported fills, positive adjusted lower bounds for net and improvement, and positive stressed candidate net. The separate injury and weather trial ledgers and reporting commands were outside this acquisition. [Frozen protocol](../../edge_discovery/protocol.md)

Run the offline replay from the root of this worktree with the existing Python 3.12 environment. The inventory and compressed public inputs travel with the study. The command regenerates the event and term ledgers, coverage and metrics, and checks the benchmark.

```sh
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_discovery.replay
(cd research/results/edge-discovery-2026-12-07 && shasum -a 256 -c SHA256SUMS)
```

To audit the snapshot-derived inputs and repeat acquisition, restore the named files into this worktree from the SSD. The public backfill takes a separate output directory and reads the current cutoffs. Later exchange responses can change as markets move between tiers. The original raw public response cache for this run is in `data/raw/edge-public-2026-12-07/`.

```sh
restic --repo '/Volumes/Extreme Pro/KalshiBackup' --insecure-no-password --no-lock restore 169e1c8d \
  --target data/raw/edge-169e1c8d \
  --include /data/paper/state.json --include /data/paper/journal.jsonl --include /data/paper/mentions.json \
  --include /data/processed/2026-12-06-promotion-review-112835/state.json \
  --include /data/processed/2026-12-06-promotion-review-112835/journal.jsonl \
  --include /data/raw/cost-research-v1 --include /data/raw/live-games --include /data/raw/live-games-heartbeat
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_discovery.inventory
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_discovery.backfill data/processed/edge-reacquisition
```

[Coverage by series and date](coverage.json) · [Pre-backfill inventory, recorder gaps and source hashes](inventory.json) · [Event-level candidate/control ledger](events.csv) · [Ordered terms, mirrors and execution evidence](mention-terms.csv) · [Metrics by split](metrics.json) · [Request parameters and raw response hashes](requests.json) · [Portable public data](public-inputs.json.gz)
