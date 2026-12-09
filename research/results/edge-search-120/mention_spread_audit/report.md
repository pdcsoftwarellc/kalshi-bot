# Did the non-sports mention orders earn the spread?

**The two resting orders together lost 5.07¢ per eligible completed event.** The 108 terms with both one-contract fills supported by public trades earned 409¢. The 14 terms left with one supported fill lost 546¢. Adding the YES mirror to the original unfiltered NO rule reduced returns by 17.44¢ per event. The evidence supports collecting paired execution records before considering a prospective spread-capture test.

| Strict-through outcome | Terms | Winning / flat / losing terms | NO entry cents | YES entry cents | Settlement cents | Net cents | Net per **all 27** events |
|---|---:|---:|---:|---:|---:|---:|---:|
| Both sides | 108 | 100 / 8 / 0 | 4,906 | 5,485 | 10,800 | +409 | +15.15¢ |
| Only NO | 7 | 0 / 0 / 7 | 260 | 0 | 0 | −260 | −9.63¢ |
| Only YES | 7 | 0 / 0 / 7 | 0 | 286 | 0 | −286 | −10.59¢ |
| Neither | 0 | 0 / 0 / 0 | 0 | 0 | 0 | 0 | 0¢ |
| **Whole portfolio** | **122** | **100 / 8 / 14** | **5,166** | **5,771** | **10,800** | **−137** | **−5.07¢** |

The 230 one-contract fills were public-tape estimates. Net divided by the sum of entry costs was **−1.25%**. The descriptive event-date-clustered 95% interval was **−16.29 to +5.26¢ per event**, and **−3.99% to +1.25%** for the return. Under the original two-hypothesis 97.5% convention the net interval was −17.49 to +5.81¢. Charging an additional 1¢ on every filled leg gave −13.59¢ per event. Removing the best event, Intuit on November 19 (+28¢), gave −6.35¢. The YES mirror added to NO had a 95% interval of −64.26 to +38.23¢ per event. These are descriptive ratio-of-sums intervals from 5,000 resamples of the eight entire event dates with seed 1207. [Event ledger](events.csv) · [Daily ledger](dates.csv) · [Estimates and intervals](attribution.json)

## Which events and orders produced the result?

The frozen universe contains the first five distinct eligible 20–80¢ terms per event in original NO placement order and each term’s recorded YES mirror. Snapshot 169e1c8d at December 7, 2026 23:46:17 UTC contains 31 events and 142 terms. All eligible legs were observable through settlement or a completed no-fill window in 27 events covering 122 terms. The other four events cover 20 terms, five each. Zscaler’s November 24 contract was unresolved. The December 8 AeroVironment, AutoZone and Toll Brothers events lay after the snapshot. They retain their own rows with blank event returns. [Term ledger](terms.csv)

The 15 development events gained 43¢ and the 12 later exploratory events lost 180¢. The snapshot supplied no independent completed holdout. Seventeen events made money, nine lost money and one broke even. Ten events carried a one-sided position. December 3 alone accounted for −193¢ across eight events, with 114¢ of matched spread and −307¢ of one-sided inventory. The other 19 events combined earned 56¢. The largest event loss was Royal Bank of Canada at −132¢, followed by DocuSign at −89¢ and Ulta at −52¢. [Event ledger](events.csv)

Across all terms, the NO arm paid 5,166¢ and received 5,500¢ for **+334¢**, or +12.37¢ per eligible event. The YES arm paid 5,771¢ and received 5,300¢ for **−471¢**, or −17.44¢ per event. There were 115 supported fills of each side. Within the 108 both-filled terms, NO contributed +594¢ and YES −185¢. Together the two claims produced exactly 100¢ of settlement per pair. Which terms eventually filled on both sides could only be inferred after placing the orders.

## What counts as two fills?

Both recorded bids stood 1¢ above the original best bid on their respective sides, so the two orders could capture the displayed spread less 2¢. Each bid had its own placement and arrival clock. The two clocks happened to coincide within each of the 142 pairs. Starting strictly after placement plus two seconds and ending strictly before market close or the snapshot, the replay accumulates non-block opposite-outcome-aggressor volume at a price strictly below the acquired-side bid. A leg uses one contract at its bid when cumulative qualifying volume reaches one. The ledger retains partial quantities, distinct IDs and the final print’s timestamp. It applies the dated series and event fee rule at completion. All completed NO and mirror maker charges were zero. Settlement uses the recorded YES dollar payout × 100 and its complement for NO. All 122 observed payouts here were binary. [Print allocations](supporting-print-allocations.csv) · [Source verification](source-audit.json)

All 108 dual fills had distinct qualifying public completion IDs. In total 249 distinct public prints support the 230 completed one-lot fills, including 17 legs requiring multiple prints. Two more prints contributed partial volume to the unsupported Ulta NO order. No contributing public print was allocated twice. The original 142 raw trade-query responses reproduce all 14,661 bounded trade IDs and their aggressor fields. On dual fills, NO completed first 62 times and YES completed first 46 times. The time between the two completing prints ranged from 154 seconds to 44.22 hours, with a median of **12.78 hours**. This is inventory exposure during which the second order could lose priority, expire or be cancelled.

Eight pairs summed to 100¢ in bids and earned zero. Their orders can meet each other at an economically identical price if submitted from the same account. Kalshi’s taker-at-cross setting cancels the crossing order, while its maker setting cancels the resting order and continues matching. Two distinct public prints cannot establish that both strategy orders were simultaneously accepted or held their places. The other 100 dual fills had a positive combined spread. [Kalshi order-book conventions](https://docs.kalshi.com/getting_started/orderbook_responses) · [Order submission and self-trade prevention](https://docs.kalshi.com/api-reference/orders/create-order-v2)

## Why did the paper state overstate earnings?

The stored YES mirror nets agree on every completed term. The stored NO book earned +411¢, compared with +334¢ under the full-lot criterion. This changes the stored pair’s −60¢ to −137¢. **All 77¢ of the difference came from Ulta’s RARE term on December 3.** The legacy worker recorded a 23¢ NO bid as filled when a first 0.50-contract YES-aggressor print traded through at 22¢. A later YES-aggressor trade supplied another 0.12 at 22¢. The two public IDs were `072acab6-b799-8a63-2030-b943d4b316d9` and `072acab5-49d9-be47-4bf0-7b9200327655`. By close, 0.62 contracts had traded strictly through. The NO contract paid 100¢. Another 15.55 correct-direction contracts traded at the 23¢ bid. Determining participation in those touches requires order and queue evidence. Among 230 supported fills, the older paper clock preceded the qualifying full-lot clock on 14 legs. Nine of those early times had some opposite-aggressor volume strictly through and five lacked such a print. [Term ledger](terms.csv) · [Print allocations](supporting-print-allocations.csv)

A separate screen covered all **810 regular non-sports NO/mirror paper orders** on 405 terms in 32 events, including terms outside the first five. Four had a paper-filled or settled status with a saved through counter below one. The snapshot contained 677 settled, 57 filled awaiting settlement, 41 open and 35 expired orders. The four short counters all matched aggregate tape at their last recorded poll. Two closed orders carried a total +119¢ paper credit without a full one-contract strict-through by close. This screen audits the terminal sub-lot counter condition. Identifying other premature fills and wrong-direction prints would require individual full-tape checks beyond this sub-lot screen. [Quantity checks for all four flags](quantity-flags.csv)

| Regular book flag | Original first-five cohort | Correct-direction strictly-through lots | What the paper state recorded |
|---|---|---:|---|
| Ulta RARE, NO at 23¢ | Yes | 0.62 | +77¢ at settlement |
| Urban Outfitters BACK, YES at 58¢ | No | 0 | +42¢ at settlement. The only strictly-through print was 0.01 at 55¢ from a YES aggressor. A further 208.86 correct-direction lots traded exactly at the bid. |
| Zscaler WIZ, NO at 89¢ | No | 0.98 | Paper filled, unresolved at snapshot |
| Zscaler HEAD, NO at 79¢ | No | 0.30 | Paper filled, unresolved at snapshot |

## Could the first acquired side have been flattened?

A single quote check was specified before acquiring exit data. For every completed term with a supported first leg, the replay took the first complete minute at least 60 seconds after cumulative one-lot support. It marked a sale at the acquired side’s bid, charging the original dated maker fee and a dated one-lot taker exit fee. A strictly two-sided uncrossed candle had to record within-minute volume or a quote move. The prospective corroboration window was the next 15 seconds, counting one non-block lot of opposite-outcome-aggressor volume at an acquired-side price at least as good as the exit bid. The procedure used the first fill on all 122 terms without knowing their eventual pair completion or settlement. [Frozen protocol](../../../edge_search_120/mention_spread_audit_protocol.md) · [All exit checkpoints](exit-checkpoints.csv)

All 122 markets were still open and awaiting their second strategy leg at the checkpoint. No second leg completed during the following 15 seconds. **50 fresh, two-sided quotes** were observable, 38 after NO and 12 after YES. Twenty more candles were inactive and 52 exact minutes were missing. At the 50 fresh quotes, the one-lot round trip marked **−344.68¢ in total**, **−6.89¢ on average**, and −4.725¢ at the median, including 73.68¢ of taker fees. Forty-nine marked losses. The range was −46.35¢ to +0.62¢, with only Marvell XCON positive. All 122 trade windows returned successfully with **zero public trades**. Historical candles gave no displayed size. The 50 quotes measure marked exit costs; no exit earned a corroborated fill. The original portfolio results above retain settlement on residual inventory. [Exit summary](exit-summary.json)

## What prospective observation would settle the question?

For each eligible term, retain sequence-numbered book state and receipt time, displayed size and queue ahead, both order IDs, per-side post-only acknowledgments and cancellations including self-trade prevention, and any fill IDs, timestamps, quantities, aggressor/maker status, prices and actual fees. Sum paired realized spread on the smaller of actual YES and NO quantities. Grade every residual leg against actual settlement and include every original event. Zero terms in the completed cohort had an acknowledged exchange NO or YES order. In 15 still-unresolved later NO acknowledgments, the strict proxy supported seven of nine observed fills by last poll and none of six observed zero fills. All nine observed fill records showed zero fees. The archive contains zero exchange-acknowledged YES mirrors anywhere in the 142 terms. A read-only recorder can improve depth and queue estimates. Actual fill identity and order-side cancellation require consented, independently existing paired order records. [Kalshi per-order fill fields](https://docs.kalshi.com/api-reference/portfolio/get-fills)

At the observed rate of 27 completed events on eight distinct event dates over November 19–December 6, a new 30-event, ten-date descriptive collection would take roughly **23 calendar days** if that cadence repeated. The rate of confirmed *paired* actual executions is unmeasured. This audit makes no formal hypothesis claim and allocates no additional test slot.

## Offline replay

Run from the repository root in its Python environment. The original portable public inputs and these compact, dated audit extracts are sufficient for all three default commands.

```sh
python -m research.edge_search_120.mention_spread_audit
python -m research.edge_search_120.mention_paper_quantity
python -m research.edge_search_120.mention_spread_exit
python -m research.edge_search_120.mention_spread_audit_verify
```

Pass `--verify-source-files` to the first command to check the SSD extract and each original full trade-response hash before replay. The two supplemental collectors support explicit `--acquire` runs with cached read-only GETs. Their portable inputs include the runtime historical routing cutoffs, request parameters and hashes. [Original snapshot manifest](source-audit.json) · [Attribution fixture](owned-pairs.json.gz) · [Exit inputs](exit-inputs.json.gz) · [Quantity-flag inputs](quantity-flag-inputs.json.gz)

The independent verifier recalculates the per-leg cash identities and every event net. With `--raw` it also checks hashes for all 230 exit and four quantity-audit GET responses, reconstructs exact-minute quotes and 15-second tapes, and recalculates the exit marks and fees. On the immutable inputs it reproduced −137¢ for the original portfolio and −344.68¢ across the 50 fresh exit marks. [Independent verification](independent-verification.json)
