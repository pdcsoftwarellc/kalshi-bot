# Historical ERCOT liquidity at the 32 fixed proxy strikes

**Zero of 32 strikes printed a YES price within the 97¢ all-in ceiling, including over their full market lifetimes.** All 47 public trades were non-block, YES-initiated and priced at exactly 99¢. The dated taker fee on one whole YES contract at that price was 0.07¢, giving an all-in cost of 99.07¢. The API reported the same YES side in both taker outcome fields on every print. The four entirely silent operating dates were November 7, 8, 9 and 30. The audited archives contained no clock-matched direct order book for these dates, so the number of opportunities with a provable in-cap displayed one-lot is zero and the number that actually offered one is unknown. [Trade receipts](public-tape.json.gz) · [Direct-book inventory](owned-inventory.json)

| Frozen window | Operating days with trades / 32 | Silent days | Prints | Contracts | In-cap prints |
|---|---:|---:|---:|---:|---:|
| Full market lifetime | 28 | 4 | 47 | 1482.01 | 0 |
| Open to original proxy clock | 22 | 10 | 40 | 1476.00 | 0 |
| Final 60 minutes before proxy | 18 | 14 | 28 | 868.00 | 0 |
| Proxy through +60 seconds, inclusive | 0 | 32 | 0 | 0 | 0 |
| Strictly after +60 seconds through close, exclusive | 6 | 26 | 7 | 6.01 | 0 |
| First 10 seconds after modeled arrival | 0 | 32 | 0 | 0 | 0 |
| First 5 minutes after modeled arrival | 0 | 32 | 0 | 0 | 0 |
| First 60 minutes after modeled arrival | 1 | 31 | 1 | 1.00 | 0 |

All seven post-arrival prints were YES-initiated at 99¢, with six whole contracts and one 0.01-contract print. The operating dates were November 10, 16, 18, 23 and December 5 and 6. December 6 had a 1.00-contract print and a 0.01-contract print with distinct trade IDs at the same exchange timestamp. The November 10 trade was the sole print in the first hour after modeled arrival, at +13m 06.210s. There were zero in-cap NO-initiated prints, zero in-cap YES-initiated prints, zero in-cap partial prints and zero days reaching one in-cap contract by accumulation. [Trade-level ledger](trade-ledger.csv) · [All 32 operating dates and windows](windows-by-day.csv)

Each market’s full public tape exactly reconciled to the previously pinned lifetime contract volume. Across all 32 that was **1,482.01 contracts**, or $1,467.1899 in gross YES-price notional. The three busiest strikes, on November 28, December 2 and December 4, accounted for 1,457 contracts (98.31%); all their trades preceded their proxy clocks. All 32 tape queries completed in one page per ticker. There were zero duplicate IDs, conflicts, unidentified aggressors or block prints. The runtime trade cutoff was October 9 at 00:00 UTC, so all selected lifetimes used the recent public endpoint. Thirty-six archived GET receipts include the cutoff, series rate and fee changes. [Volume reconciliation](reconciliation.json) · [Numerical summary](summary.json)

The clocks are retrospective substitutes from the next morning’s official CSV. A book can display an untraded order; transaction history cannot recover its available size or lifetime. The forward watch records the actual publication and two fresh books. These historical observations characterize turnover at the existing 32 strikes and carry no candidate P&L or paper-test recommendation. [Frozen tape protocol](../../../edge_forward/ercot_tape_protocol.md) · [Original strike and clock inventory](fixed-cohort.json)

From the main checkout, reproduce the summaries, all 288 nested window rows and the 47-trade ledger without issuing requests.

```sh
cd /Users/hyperionpett/code/kalshi-bot
.venv/bin/python -m research.edge_forward.ercot_tape replay
.venv/bin/python -m pytest -q research/edge_forward/ercot_tape_test.py
```
