# Quarter-three times, player credits and source reconciliation

The NBA CDN and NBA Stats archives cover all **101 NBA games** on the ESPN schedule from November 21 through December 6, 2026. Every game has an NBA UTC third-quarter end action. **2,035 of 2,153 participating player-games** had positive on-court interval evidence by the decision. Another 118 players first appeared later. Comparing the archived ESPN scoring plays uncovered one disputed three-pointer affecting **two** player-games. The primary study can use 2,033 entered, source-confirmed player-games. [Game and player inputs](q3.json.gz) · [Coverage](coverage.json) · [Disagreement mask](vendor-q3-disagreements.json)

## Decision and roster

Use the NBA period-end action at game clock 0:00 to timestamp Q3. The decision is the ceiling of that UTC time to the next minute, retaining an exact minute, followed by 60 seconds of latency. All 101 ESPN Q3 markers fell in the same decision minute. ESPN reports whole seconds, a median 0.539 seconds earlier than the NBA’s millisecond timestamp. In 29 cases a generated marker and an official period-end record had identical timestamps and scores. The decision lagged the recorded Q3 end by 0.378 to 57.466 seconds. Even the latest arrival preceded the start of Q4 by at least 45.412 seconds. [Coverage and input hashes](coverage.json)

The compact data use game keys `YYYY-MM-DD_AWAY_HOME`, canonical NBA team abbreviations and a Kalshi-compatible `game_suffix`. Each player is keyed by NBA person ID. The first positive playing interval or made field goal supports entry. The 2,035 players with verified entry include 256 with zero Q3 points. Unknown or later entrants have an explicit flag. The base `usable_for_selection` fields use the Q3 game clock, score, identity, on-court evidence and NBA-source consistency. The primary comparison also excludes the two positive cross-provider disagreements by game suffix and player ID. Full-game checks are diagnostics. [Machine-readable inputs](q3.json.gz) · [Per-player ESPN checks](vendor-q3-checks.json.gz)

## A three-pointer changed scorer across historical sources

All 8,590 NBA scoring actions through the third quarter matched across the NBA CDN and NBA Stats archives by game, action number, scorer, team, and points. The ESPN check independently parsed play IDs, first credited participants, team IDs, score values and wall clocks. Each team’s ESPN credit sum reconciled to its third-quarter scoreboard in all 101 games. All 2,153 participant identities matched. ESPN’s play record agreed on 2,151 player-game Q3 totals. Missing corroboration affected zero players. [Vendor check](vendor-q3-checks.json.gz)

At 7:35 in Q3 of Milwaukee at Detroit on November 27, NBA action 407 credits Kyle Kuzma with a three at 02:01:22.309 UTC. The ESPN play at 02:01:22 UTC credits Jaime Jaquez Jr. The NBA records have **Kuzma 11 points, 3 threes** and **Jaquez 14 points, 1 three** at quarter end. The ESPN plays imply **8/2** and **17/2** respectively. Both NBA archives and ESPN’s final box scores agree on the final individual totals for points and threes in all 2,153 player-games. A separate, general NBA Stats box-score validation field was false for Indiana–Chicago on November 28. The focused player-points and made-threes checks passed in that game. [Two discrepant identities](vendor-q3-disagreements.json) · [NBA/ESPN finals by player](q3.json.gz)

The parquet archives were published on December 7 after these games. Their play clocks identify the occurrence in the later historical record. None of the 101 games has immutable observer receipts proving exactly when each scorer attribution or revision became public. The ESPN play and final box can therefore describe different versions of the same play. The public archives do not establish when that attribution changed. [Sources and publication timestamps](coverage.json) · [ESPN request and raw-response hashes](espn-input-refs.json.gz)

## Listing joins and settlements

Exact same-team normalized names identified 1,405 of 1,482 listed player-games. Two same-team aliases added nine participant-games: Miami’s Bobby Portis maps to NBA 1626171, Bobby Portis Jr., and Charlotte’s Christian Anderson Jr. maps to NBA 1643515, Christian Anderson. The remaining 68 had no verified identity in the fixture’s participant roster. ESPN explicitly marked 17 as DNP and omitted 51 from that team’s box. No Kalshi player UUID mapped to multiple NBA IDs. [Identity ledger](identity-join.csv) · [Join audit](join-audit.json)

Of 11,591 finalized markets matched to a participant, three payouts differed from the threshold indicator based on later official individual totals. All three concern the same Milwaukee–Detroit scoring credit. Kuzma 10+ points and 3+ threes paid NO. Jaquez 2+ threes paid YES. Only the Jaquez 2+ ticker occurred in the original set of 6,075 linked pairs, paired with his 15+ points market. Both paid YES. Nine linked pairs involve those two disputed identities, four of which fail the study’s unresolved-threshold conditions using the alternate ESPN Q3 values. Excluding both affected players leaves **6,066** pairs. All 6,075 original links satisfy the realized settlement payoff inequality. None of these checks used prices to choose or exclude observations. [Settlement exceptions](settlement-exceptions.csv) · [Affected linked pairs](linked-settlement-check.json)

## Reproduce from the retained public-source caches

Run from the study checkout with its Python environment and PyArrow installed. The first command verifies the two original parquet files and the ESPN request index, then verifies the checked responses before reconstructing Q3. The vendor check independently rebuilds the ESPN credit ledger. The final command uses only identity, rule targets and actual settlements from the frozen market files. The optional plan verification expects the original 6,075-pair NBA-only plan.

```sh
python -m research.next_edges.nba_threes_source
python -m research.next_edges.nba_threes_source_vendor
python -m research.next_edges.nba_threes_source_join --plan research/results/nba-threes-history/plan.json.gz
```
