# What actual NO fills establish about paired mention entries

**Two previously acknowledged events have since settled. Actual NO earned +82.5¢ per completed event. Once the four publicly supported YES legs are included, the paired result spans −13¢ to +115¢ per event before any unobserved later YES fees.** Allowing every unsubmitted YES leg to fill anywhere from zero to one contract at its recorded bid widens that interval to **−56¢ to +158.5¢ per event**. Both events settled December 8. One settlement date cannot support a date-clustered uncertainty estimate. The other five events remain ungraded.

| Completed event | Actual NO payout / cost / net | Proven YES legs / accepted | Net from proven YES legs | Actual NO plus public mirror, possible total | Actual NO plus unobserved true YES, possible total |
|---|---:|---:|---:|---:|---:|
| AutoZone | 200 / 237 / −37¢ | 3 / 5 | +46¢ | −16 to +41¢ | −102 to +81¢ |
| Toll Brothers | 400 / 198 / +202¢ | 1 / 5 | −47¢ | −10 to +189¢ | −10 to +236¢ |
| Both events | 600 / 435 / **+165¢** | 4 / 10 | **−1¢** | **−26 to +230¢** | **−112 to +317¢** |

All ten actual NO orders ultimately filled one lot at their recorded limits, with zero authenticated fees. The four supported YES legs cost 201¢, paid 200¢, and incurred zero maker fees under the archived dated terms. The six remaining YES legs had no full strict crossing through the archived observation window. Later YES prints could move the result in either direction. Adding only the four known legs to actual NO gives +164¢, an attribution subtotal. The eventual public-mirror P&L and actual paired P&L remain unidentified.

The ranges hold actual NO cash fixed. They use each original YES bid and complementary exchange payout, including fractional values when present. All ten observed markets had binary payouts. For the public estimate, already supported legs are fixed and each unresolved leg contributes between zero and its full signed payoff. For a true resting YES fill, every leg can range from zero to one contract under the fixed maker-price assumption. The ten settled bid sums were 94–99¢, so all ten pairs fit inside the dollar simultaneously at their recorded prices. Two other pairs met at 100¢, Adobe TAIL and AeroVironment ROBO. A same-account incoming post-only leg cannot rest through its own opposing order using the recorded taker-at-cross setting. Queue position, changes before arrival, external liquidity and actual NO fills conditional on posting a second order are unobserved.

**Fee qualification.** The three original series had archived quadratic series terms, multiplier one, no dated series changes and no applicable scheduled event override. All six supported YES legs across the seven events occurred within that fee evidence, including the four above. The last complete local combination of series, historical changes, and event overrides for the two settled series was obtained just after 00:03 UTC December 8. Later updates through the 16:23–17:54 UTC settlement detections lack complete local fee evidence. If additional YES maker fees were charged, subtract those fees from the realized member of each displayed interval. For example, the public lower endpoint is −26¢ less any fees on the six unresolved legs and the upper bound is at most +230¢ under nonnegative fees. For the wider interval, fee uncertainty applies to any hypothetical true YES fill after that horizon. Actual NO fees come from recorded account cash. [Fee receipts and hashes](source-manifest.json)

## What changed when exact NO executions replaced the public proxy

| Observation | Accepted terms / events | Actual NO filled units / debit | Public strict full NO / modeled debit | Extra actual NO debit per accepted event | Settled terms then |
|---|---:|---:|---:|---:|---:|
| Dec 7 23:46:17 UTC, original SSD | 15 / 3 | 9 / 438¢ | 7 / 351¢ | **+29.00¢** | 0 |
| Dec 8 02:08:34 UTC, expanded accepted cohort | 32 / 7 | 14.35 / 759.55¢ | 10 / 520¢ | **+34.22¢** | 0 |
| Dec 8 19:51:29 UTC, same 32 follow-through | 32 / 7 | 21 / 1,002¢ | Later tape incomplete | — | **10** |

At the second cutoff, strict-through understated cost by **239.55¢**, including the 0.35-contract AutoZone TAXR partial at 73¢ (25.55¢). Ten of 14 full NO orders showed a full strict crossing by the last poll, but two crossings occurred after the recorder had already observed the full fill. Eight of 14 had timely full strict support, with no full strict indications among the other 18 partially filled or empty orders. The same six YES proxy fills appeared at both historic cutoffs. Four were paired with nonzero actual NO at each cutoff. None of the 32 terms passed the frozen prior-hour volume/YES-aggressor filter. These executions diagnose the unfiltered rule.

Using the two eventual settlements to grade **only the positions already held by 02:08**, actual NO would earn +3.45¢ against −19¢ for the public strict NO positions. The **+22.45¢ difference, or +11.225¢ per completed event**, is entirely AutoZone. IEEP adds +41¢, FX loses 28¢, and 0.35 TAXR adds +9.45¢. Both versions use identical YES proxy positions, so including those YES legs leaves the difference unchanged. This retrospective calibration excludes every post-cutoff increase in actual NO quantity. Later fills brought the ten real NO positions to +165¢. At the later observation, 11 additional full actual NO lots costing 567¢ were still ungraded across the other five events. Their grades and the all-seven-event net remain missing.

## Receipts and reproduction

The frozen universe contains the 15 original acknowledgments plus 17 from four subsequently discovered events, all within the prior 02:08 extract. It covers the first five distinct regular 20–80¢ terms per event with an acknowledged NO order. Broadcom supplied two eligible accepted terms. All 32 have an accepted NO and zero accepted YES orders. The account submitted a one-lot post-only, good-till-canceled NO at the recorded outcome price, represented by its complement on the YES book. The recorder stored aggregate maker-plus-taker cash and fees. Every actual debit equals filled fractional quantity times original NO bid. The timestamped stdout provides acknowledgments, aggregate fill detections and ten observed exchange settlement values. Those are polling receipts. The exact private match timestamps, counterparties, per-fill fee splits and successful refresh timestamps on working orders are unavailable.

For each side the fill estimate requires a cumulative full contract in distinct non-block, **opposite-outcome-aggressor** prints strictly through its own recorded bid, strictly after its own placement plus two seconds. Decimal trade prices and contract quantities are preserved. The public prefixes stop at the last recorded order poll for each market, 01:41:55–02:04:17 UTC in the second extract. A later 02:46 listing receipt still showed every market ungraded. Eight earlier study cache families yielded no additional matched print beyond those individual ceilings. Existing simulated YES flags lack the required evidence. The later projection reads only the fixed 32 previously acknowledged terms. Settlement logs agree with the stored side-specific values and actual account P&L on all ten. [Scope and freeze](../../../edge_forward/mention_accepted_pair_protocol.md) · [Term and trade-ID ledger](terms.csv) · [Event ledger](events.csv) · [Public cache inventory](public-inventory.json)

Run from the repository root. The scorer reads only the portable inputs, the fixed account projection and log excerpt. It checks placement clocks and ranks, acknowledgments, strict trade direction and size, cross-side ID disjointness, actual cash and settlement identities.

```sh
python3 -m research.edge_forward.mention_accepted_pair
```

A direct observation capable of narrowing the result would include time-stamped, one-lot queue and fill evidence for **both** legs of the same entry, and final market and dated fee receipts. A complete archived public tape through close first narrows the six unresolved proxy legs. It cannot identify a never-submitted YES fill. These seven excluded events remain outside prospective validation.
