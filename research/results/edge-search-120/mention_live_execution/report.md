# Actual resting NO fills and public prints

At **02:08:34 UTC on December 8, 2026**, the 32 acknowledged one-contract orders had recorded **14 full fills and one 0.35-contract partial**. The recorded cost was 759.55¢ for 14.35 contracts, and fees were 0.00¢. Every cost equalled the original NO bid times actual filled quantity. The other 17 orders were resting and empty. The partial was still resting. All seven mention events lacked a settled account P&L at the freeze.

| Event labels | Accepted | Fully filled | Partial, still working | Actual contracts | Cost | One-lot strict / touch-or-through by last poll | Strict by logged full-fill detection |
|---|---:|---:|---:|---:|---:|---:|---:|
| December 8 · original snapshot cohort | 15 | 10 | 1 | 10.35 | 523.55¢ | 7 / 10 | 5 |
| December 9 · subsequent orders | 17 | 4 | 0 | 4.00 | 236.00¢ | 3 / 3 | 3 |
| Total | 32 | 14 | 1 | 14.35 | 759.55¢ | 10 / 13 | 8 |

The frozen proxy starts two seconds after each placement. It sums non-block YES-initiated trade quantity at NO prices strictly below the resting NO bid through the recorded start of the order’s last fill poll. A full-contract strict crossing appeared on 10 of the 14 filled orders. For two Toll Brothers terms, FLOR and CUST, the first such crossing arrived 1,024 and 141 minutes after the recorder had already logged the full fill. **Eight of 14** had timely strict support. Thirteen had a full contract at or through the limit by the last logged fill detection. Both proxies recorded zero full-contract indications on the other 18 orders during their observed windows.

The remaining full fill, Adobe NHL, had a single one-contract print exactly at its 67¢ bid 1.141 seconds after placement. It followed the upper bound of the acknowledgment’s logged second and preceded the frozen two-second arrival. The 0.35-contract AutoZone TAXR partial had exactly 0.35 contracts touching its 73¢ bid. AeroVironment REDD filled a whole contract while the public tape traded just 0.39 strictly through its limit. The recorded paper statuses show 11 fills, while the exchange-status records show 14 full fills. Thirteen of the 32 post-arrival tape windows were genuinely empty. All 32 public tape requests completed with classifiable trade attributes.

**The advance filter passed zero orders.** Thirty-one had fewer than ten non-block contracts in the preceding 60 minutes, including 24 with zero volume. The remaining Chewy TAIL order had 23.42 contracts and zero YES-initiated volume. These records calibrate the unfiltered execution proxy. They provide zero filtered fills or settled candidate outcomes.

Across the seven events, the paper file contained 82 regular NO placements. Twenty-six fell outside the 20–80¢ YES-mid band. Another 24 came after the first five eligible terms. The remaining 32 matched the 32 one-lot acknowledgment lines, including only two eligible terms for Broadcom. No account skip or rejection was recorded on these events. One earlier timeout while refreshing the already-accepted Toll Brothers CUST order preceded a later recorded fill. The original 15 account order IDs, tickers, prices and placements match SSD snapshot 169e1c8d. That earlier state recorded nine contracts and 438¢ of cost. The retained research projection omits account and client order IDs.

The recorder writes `polled` from the start of the public-tape poll before issuing its private-order refresh. It writes `checked` during the market settlement check. In 27 orders `checked` was more recent than `polled`. Each comparison ends at `polled`, 4.28–26.65 minutes before the freeze. Every acknowledgment and all 16 logged fill updates matched a public ticker. Exact successful account-read and execution timestamps are absent on all 32. Fourteen executed statuses came from successful recorded reads. The 18 working statuses may change after their last read. This study used local account records and public market GETs. [Runner](../../../../paper/mentions.py) · [Dated source reconciliation](source_reconciliation.json)

Reproduce the sanitized ledger and independently verify it against 33 hashed public GETs, including 322 distinct public trade IDs.

    python -m research.edge_search_120.mention_live_execution score
    python -m research.edge_search_120.mention_live_execution_verify

[32-order ledger](orders.csv) · [Coverage and source hashes](inventory.json) · [Summary](summary.json) · [Independent raw-data check](verification.json)
