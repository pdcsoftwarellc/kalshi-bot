# NBA points and made-threes market inventory

Both Kalshi series listed boards for **101 fixtures** from November 21 through December 6, 2026 inclusive. Each exchange catalog matched the 101-game archived schedule exactly. November 26 had no fixtures. All 202 event boards were retrieved in full. [Catalog and schedule comparison](discovery.json) · [Event-by-event coverage](events.json)

| Series | Events | Strike markets | Finalized | Fractional YES payouts |
|---|---:|---:|---:|---:|
| KXNBAPTS | 101 | 5,795 | 5,795 | 261 |
| KXNBA3PT | 101 | 6,342 | 6,342 | 285 |

The boards cover 1,482 distinct player, team and game combinations. Of these, 1,267 have both points and threes strikes and 215 have points strikes only. Every combination has one consistent player display name and team code. The exchange’s player/team UUID pair is carried alongside the game suffix. [Markets keyed by event ticker](boards.json.gz) · [Player/team UUID pairs by fixture](identity-pairs.json.gz)

All 12,137 markets have their published open/close timestamps, exact settlement and settlement timestamp, numeric threshold, rules and player/team UUIDs. The rules’ spelled-out player and threshold match the ticker strike and YES subtitle on every row. After substituting the named statistic, the two series’ secondary rules agree within every fixture. November 21–23 uses the earlier wording on 23 games. The remaining 78 games explicitly state that corrections before expiration count. All market rows include the optional waiver column as null. The original API responses omitted that field on every row. Dated fees and overrides require their own receipts. [Field and rule audit](field-audit.json)

Open and close times come directly from the final market metadata. They do not establish whether Kalshi later revised an originally announced schedule. Neither the first observed quote nor the archive retrieval time substitutes for listing time. The compact boards intentionally omit bid, ask, last-price, trade and candle fields.

Before acquisition, the 23,141-file SSD cache and earlier public directory together held a complete exact request for each points board. One came from the SSD cache and 100 from the earlier public fetch. The new 104 GETs comprised one runtime cutoff, two series-event catalogs and 101 three-point boards. The runtime market settlement cutoff was October 9, 2026 UTC. All market settlements in this study fall after that cutoff. Complete original response bytes for all 205 requests are in the portable archive and are individually hashed. [Initial inventory](initial-inventory.json) · [Request manifest](requests.json.gz) · [Public response archive](public-pages.json.gz)

Run from the repository root. The full verification uses only the delivered files.

    .venv/bin/python -m research.next_edges.nba_threes_markets --verify-raw
