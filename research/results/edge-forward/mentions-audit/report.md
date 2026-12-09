# Historical reconciliation of all 810 non-sports mention orders

The archived paper book credited **+48¢** across 712 completed orders. Requiring a full contract of qualifying public volume changes the same orders to **−90¢**, a **138¢ reduction**. The two previously flagged wins account for 119¢. Two additional YES orders account for the remaining 19¢. The original flow-filter experiment still loses **136¢ relative to its control** across the same 27 complete eligible events. [Order ledger](order-ledger.csv) · [Event ledger](events.csv) · [Computed totals](summary.json)

| Completed historical portfolio | Orders with known P&L | Archived net | Whole-lot net | Change |
|---|---:|---:|---:|---:|
| Resting NO | 356 | −74¢ | −151¢ | −77¢ |
| YES mirror | 356 | +122¢ | +61¢ | −61¢ |
| Both | 712 | +48¢ | −90¢ | −138¢ |

The full portfolio spans 28 completed events and 356 paired terms. It spent 31,890¢ and received 31,800¢, yielding −3.21¢ per completed event and a −0.28% return. The 317 terms with supported fills on both sides earned 995¢ together. Among the 39 terms with just one supported side, the 27 NO-only terms lost 667¢ and the 12 YES-only terms lost 418¢. One-sided inventory accounted for the loss. This whole-archive reconciliation includes prices and placements outside the frozen first-five rule. [Event ledger](events.csv) · [Attribution](summary.json)

## Which credits disappeared

| Market and term | Side | Bid | Archived net | Strict opposite-aggressor lots by close | Same-aggressor lots through | Revised net |
|---|---|---:|---:|---:|---:|---:|
| Ulta, RARE | NO | 23¢ | +77¢ | 0.62 | 0 | 0¢ |
| Urban Outfitters, BACK | YES | 58¢ | +42¢ | 0 | 0.01 | 0¢ |
| Analog Devices, POWE | YES | 85¢ | +15¢ | 0.61 | 7.61 | 0¢ |
| UiPath, MAES | YES | 96¢ | +4¢ | 0 | 5 | 0¢ |

Ulta was the sole correction in the original capped cohort. A check confined to archived counters below one lot would miss Analog Devices and UiPath. All 35 orders originally recorded as expired remained unfilled. [Order ledger](order-ledger.csv) · [Previously identified quantity flags](../../edge-search-120/mention_spread_audit/quantity-flags.csv)

## Timing, outstanding exposure and order acknowledgments

Among 810 placements, 660 had a whole-lot print at the recorded fill microsecond, 66 reached one later, 76 had neither kind of fill and eight had a saved fill without a supported whole contract by the cutoff. The 66 delays ranged from 4.55 seconds to 6.38 days, with a median of 94.52 minutes. Sixty-eight of the 726 supported one-contract fills required multiple distinct trades. The per-order ledger preserves the first qualifying trade, threshold-crossing trade, side-aware quantity at the recorded fill and last poll, full window volume and timestamps. The allocation ledger retains the fractional amount taken from each qualifying print. [Order ledger](order-ledger.csv) · [Print allocations](supporting-prints.csv)

At the December 7 cutoff, 673 orders had supported fills and known settlement, 39 completed their windows unfilled, 53 had supported fills awaiting settlement and 45 were still working. The 98 unsettled orders across Zscaler, AeroVironment, AutoZone and Toll Brothers have blank net P&L. Four recorded fills in that group lacked a whole qualifying contract. Zscaler WIZ NO had 0.98 lots and HEAD NO had 0.30. AutoZone USED YES and Toll Brothers LUMB YES had zero. All 405 public windows had complete reads and classifiable trades. [Order ledger](order-ledger.csv) · [Coverage manifest](coverage.json)

Fifteen acknowledged NO orders existed in the pinned file, all on three still-unresolved December 8 events. By the last recorded order-refresh poll, nine had fully filled with 438¢ in actual cost and 0¢ in fees. All nine paid their original bid. The strict proxy supported seven of those nine and none of the six recorded unfilled orders. The remaining 795 historical paper orders have no stored exchange acknowledgment. No acknowledged YES mirror or completed two-sided event was available for validation. The separate later 32-order extract uses its own as-of time. [Historical ledger](order-ledger.csv) · [Later actual-order comparison](../../edge-search-120/mention_live_execution/report.md)

## Snapshot, public coverage and accounting

SSD snapshot 169e1c8d ends December 7, 2026 at 23:46:17 UTC. Its 810 regular NO and YES-mirror rows cover 405 tickers in 32 events and 32 series. The sanitized portable input carries the original paper sequence number, economic and timing fields, and actual aggregate fills where recorded. The extraction excludes account order IDs. There were 145 complete public trade windows already cached and 260 additional windows to cover. Together they contain 33,861 distinct bounded trade IDs. The request manifest pins 503 source responses, including the runtime historical cutoffs. All studied public trades and market settlements postdate the October 9 trade and settlement cutoffs or were still unresolved. [Inventory by event, date and series](inventory.json) · [Coverage](coverage.json) · [Request parameters and hashes](requests.json.gz) · [Kalshi historical data routing](https://docs.kalshi.com/getting_started/historical_data)

The corrected fill requires a tagged non-block trade initiated on the opposite outcome, strictly after placement plus two seconds and strictly before the earlier of market close and the snapshot. The acquired-side trade price must be strictly below its resting bid. Decimal quantities from distinct trade IDs accumulate to one. The bid pays the full contract and its fee at the first crossing, ordered by timestamp then trade ID. Touches and same-aggressor trades stay visible as diagnostics. Public prints estimate executable quantity and cannot identify this order or its queue position. Actual comparisons end at each acknowledged order’s recorded poll start, conservatively truncating any prints during its refresh. [Kalshi public trade fields](https://docs.kalshi.com/api-reference/market/get-trades) · [Portable tape](tape.json.gz)

The fee resolver uses the schedule effective at the crossing and applicable event overrides. All 32 public series records have quadratic fees, multiplier one, no published series changes and no applicable event override. The resulting maker fee is 0¢ on all 726 supported executions. Missing rates produce an unknown cost. Payout uses the public YES settlement amount and its complement for NO, only if settlement was recorded by the cutoff. All observed settled payouts happened to be binary. A regression covers a fractional settlement and an effective-dated, nonzero maker fee. [Dated terms](fees.json) · [Kalshi rounding](https://docs.kalshi.com/getting_started/fee_rounding)

The permissive historical replay independently reproduces every archived first-fill timestamp or empty status and all 810 saved quantities to within 0.0000001 contract. Three saved quantities included post-close prints. Dick’s Sporting Goods TARI counted 187.03 lots at +0.189 seconds, Marvell AWS counted 233.79 at +34.186 seconds and DocuSign IRIS counted 21.41 at +40.851 seconds. One existing raw response and two tightly bounded supplemental public trade requests establish these increments. The three post-close prints appear only in the legacy reconciliation. [Post-close diagnostic extract](legacy-tails.json.gz) · [Legacy tail hashes](legacy-tail-sha256.json)

## Original hypothesis check

The extract matches all 142 originally eligible capped terms in 31 events, their placement ranks, and their original prior-hour total volume, YES-initiated volume and pass flags. Four events remained unresolved. For 122 terms in the other 27 events, 115 NO fills produced +334¢ and 115 YES fills produced −471¢. The unfiltered two-side total was −137¢. Filtered NO earned +198¢ with skipped rows carried at zero, giving −136¢ versus unfiltered NO, or −5.04¢ per eligible completed event. Candidate, control and mirror cash agree with the original event ledger separately in every complete event. The earlier archived-state version of those capped NO orders credited +411¢. [Event comparison](events.csv) · [Original frozen event results](../../edge-discovery-2026-12-07/events.csv)

## Reproduction

Run these commands from the repository root in its Python environment. The first is fully offline. It verifies the portable inputs and reconciles the fresh computation with the archived study. The second additionally checks local raw response hashes, pagination, trade fields, market terms, fee responses and legacy tails. Synthetic regressions exercise strict time and price boundaries, duplicates, partial quantities, fractional settlement, uncertain inputs and fee changes.

```sh
python -m research.edge_forward.mentions_audit
python -m research.edge_forward.mentions_audit --verify-raw
python -m pytest -q research/edge_forward/mentions_audit_tests.py
```

The existing bundle is immutable. In a fresh output workspace, `python -m research.edge_forward.mentions_audit_data both` inventories the SSD extract and collects the minimal public requests. Then `python -m research.edge_forward.mentions_audit_data legacy-tails` collects the three separate legacy diagnostics. These optional acquisition steps use cached, paginated public GETs. The execution test and cash calculation use offline inputs exclusively. [Portable input checksums](input_sha256.json) · [Independent simulator cross-check](simulator-verification.json)
