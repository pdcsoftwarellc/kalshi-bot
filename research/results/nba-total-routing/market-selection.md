# NBA duplicate total market selection

At noon Eastern, 158 of the 170 registered games had the same open full-game threshold under identical written terms on both boards. Kalshi listed both boards for all 170. The standard board had 5,234 contracts, ranging from 29 to 42 per game. The precise board had 262 contracts per game, or 44,540 total. No board had duplicate threshold values. The registered catalog search began November 8, 2026. The first paired fixture was November 12 and the last was December 7. [Registration](registration.json) · [Selection by game](selection.json)

| Reason a game missed the comparison | Games | Evidence |
|---|---:|---|
| Precise board opened after noon | 4 | On November 12, all four precise boards first opened just after 1:01 p.m. Eastern. The selected standard contracts were already open. |
| Standard board opened after noon | 1 | On November 18, Golden State at Dallas first opened on the standard board at 12:11 p.m. Eastern. |
| Secondary terms differ | 7 | In every November 30 game, the standard terms awarded YES for a total already reached if play was abandoned and did not resume within 48 hours. The precise terms omitted that sentence. The primary wording agreed. |

The selection uses the lower median of distinct standard-board thresholds open from 11:59 a.m. through 12:01 p.m. Eastern and looks up that threshold on the precise board. It matches the game, type, notional, session and both written clauses. Only whitespace is normalized in the clause comparison. The selection is independent of quotes and scores. [Protocol](protocol.md) · [Archived listing descriptors](markets.json.gz)

The exchange’s archived-market cutoff was October 9. All 49,774 markets had settlement timestamps in the current tier. The complete paginated series requests covered seven standard pages and 46 precise pages, and used the owned December 7 Miami–Indiana boards as a cross-check. The offline replay verifies every page hash and cursor, reconstructs the compact boards, and reproduces the selected contracts. [Coverage and request receipts](market-manifest.json) · [Original cache inventory](market-inventory.json)

From the main checkout, run `.venv/bin/python -m research.next_edges.nba_routing_markets verify`. SHA-256 for `selection.json` is `2b363f24f3aaa5d8b2a8cd9a1e3f1cba0aa72360fb0513c25e6d9f06a2da118d`.
