# Closing the missing YES tape on ten acknowledged mention NO orders

**Actual NO fills plus the fully observed public YES fill estimate lost 13¢ per completed event.** The two events spent 826¢, returned 800¢ and lost 26¢ after fees, a −3.15% return. Paying 1¢ more on every filled leg gives −22¢ per event. Removing the better event, Toll Brothers, leaves AutoZone at −16¢. Both events settled December 8, so date-clustered uncertainty cannot be estimated.

| Event | Actual NO net | Public YES fills | Public YES net | Pair net | At 1¢ worse per filled leg | Actual NO plus true unsubmitted YES, possible net |
|---|---:|---:|---:|---:|---:|---:|
| AutoZone | −37¢ | 4/5 | +21¢ | **−16¢** | −25¢ | −102 to +81¢ |
| Toll Brothers | +202¢ | 4/5 | −212¢ | **−10¢** | −19¢ | −10 to +236¢ |
| Both | +165¢ | 8/10 | −191¢ | **−26¢** | −44¢ | −112 to +317¢ |

Eight terms had a real NO fill and a supported YES mirror. Those eight paired entries would capture **29¢** at the original resting bids. The other two had an actual losing NO and zero qualifying NO-initiated volume through the YES bid. AutoZone USED lost 27¢ and Toll Brothers FLOR lost 28¢. The two residual losses totaled **55¢**. A YES purchase requires a **NO-initiated** print strictly below the YES bid. All ten real NO fills separately had a full strict NO signal by close. The public tape does not establish the execution time or queue position of an individual account order. [Term-level cash, timestamps, quantities and supporting trade IDs](terms.csv)

The prior observation proved four YES legs, which lost 1¢ together. The terminal tape proves four more. AutoZone TAXR lost 25¢, and Toll Brothers LAND, LUMB and TARI lost 68¢, 66¢ and 31¢. Those four add −190¢. Across all ten, the actual NO legs cost 435¢ and paid 600¢. The eight supported YES legs cost 391¢ and paid 200¢. The result sits at the lower endpoint of the prior public-tape range. The adverse execution check keeps those eighteen filled legs fixed and increases each entry cost by 1¢. After both that adjustment and best-event removal, AutoZone loses 25¢. [Event ledger](events.csv) · [Earlier censored observation](../mention-accepted-pair/report.md)

**The true paired outcome remains unknown.** Every NO order was acknowledged and none of the hypothetical YES orders was submitted. Conditional on the same observed NO cash and a true YES fill between zero and one contract at its original resting bid, the fee-inclusive range is **−56¢ to +158.5¢ per event**. Both series had ordinary quadratic fees, multiplier one, no historical series changes and no applicable event overrides. That evidence was retrieved after settlement and covers each placement through close. Every dated maker fee in the public replay is zero, as are the actual NO fees and the fees under adverse execution. The ten bid sums range from 94¢ to 99¢, permitting simultaneous posting at the quoted prices. A submitted second leg could still change available liquidity or queue priority. Two events on one date and zero true YES acknowledgments do not justify promotion. [Dated fee receipts and event coverage](summary.json)

## Scope and reproduction

The fourth observation uses only the ten settled terms previously selected from the 32-order accepted cohort. Its protocol was frozen at 20:03:03 UTC December 8. Between 20:04:16 and 20:04:34 UTC, 26 public GETs supplied the runtime market and trade cutoffs, ten finalized market records, all ten trade windows and both fee schedules. Both cutoffs were October 9 and the complete December records came from the current market and trade routes. The retrieved responses contain 930 distinct trades, 923 strictly after arrival and before close, and zero prints at the close. Every one of the 261 previously archived trades in the common windows matched by ID, timestamp, fixed-point size, outcome direction, prices and block status. There were zero changed, missing, additional or duplicated IDs in those overlapping windows. Every newly retrieved final payout agrees with the earlier account-state grade. [Protocol](../../../edge_forward/mention_accepted_pair_terminal_protocol.md) · [Hashed source manifest](source-manifest.json) · [Portable public responses](receipt.json.gz)

From the repository root, run the offline replay.

```sh
python3 -m research.edge_forward.mention_accepted_pair_terminal
```
