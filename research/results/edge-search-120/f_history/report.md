# Historical feasibility of buying a player-points contract after a buffered score

**Retain this as read-only research.** Across 101 recurrent game-level opportunities, every selected contract eventually settled at 100¢. None showed a qualifying archival offer or any trade in the post-arrival 15-second window. At the close of the minute containing the trigger, every available closing ask on a still-open market was 100¢. A faster scorer feed would require a sub-minute, timestamped book showing a real offer at or below the 97¢ all-in cap before this becomes a plausible trade.

| Frozen development replay | Eligible games | Open at arrival | Open with two observed candles | Capped quote pairs | Supported fills | Net cents/game vs cash |
|---|---:|---:|---:|---:|---:|---:|
| First pregame-listed crossing, regardless of later market closure | 101 | 39 | 20 | 0 | 0 | 0.00 |
| Original first open-at-play crossing, retained as a separate sensitivity | 101 | 47 | 26 | 0 | 0 | 0.00 |

The 101 fixtures fell on 15 Eastern dates, November 21 through December 6. November 26 had no listed fixture in the original universe. There were 68 November and 33 December intents. Both months had zero fills. Cash was the comparator. At 1¢ worse and after dropping the best game, proxy P&L still totaled zero. Net spend and assessed fees were zero. Return on capital, power to detect a 1¢ improvement, and an interval for realized trading returns cannot be estimated. Resampling whole dates mechanically returns zero for the strict tape proxy because there were no prints on any date. All dates were previously studied, and the check supplies no holdout or new familywise test.

## Closing times and missing quotes

The median of the 101 recorded exchange close times was 70 seconds after the scoring play. Fifteen markets closed at or before the ESPN play time, 41 more closed by the decision, and another six closed before arrival. Of the remaining 39, ten lacked the decision candle, another nine lacked the arrival candle, and all 20 complete pairs exceeded the cap. Among all open games, 29 decision candles and 27 arrival candles were present. Every one had a 100¢ ask, the archive representation of an unexecutable price or no offer.

All 101 post-arrival trade queries completed, returned no prints and covered their full 15-second interval, including the 39 open markets. Missing minute candles are a separate category from those observed empty tape windows. Historical displayed size, standing queue, and actual player-market orders were absent. The modeled zero describes the strict evidence proxy. Actual fill availability would require historical depth.

| Completed minute relative to last minute ending at or before trigger | Markets still open | Open markets with candle | With fee-inclusive ask ≤97¢ | With active two-sided ask ≤97¢ |
|---|---:|---:|---:|---:|
| −5 | 101 | 51 | 16 | 14 |
| −4 | 101 | 54 | 13 | 11 |
| −3 | 101 | 54 | 11 | 10 |
| −2 | 101 | 49 | 13 | 12 |
| −1 | 101 | 55 | 8 | 8 |
| 0 | 97 | 56 | 2 | 2 |
| +1 | 70 | 59 | 0 | 0 |
| +2 | 49 | 48 | 0 | 0 |

The two closing quotes in minute 0 preceded their scoring plays. Of 85 available candles spanning a scoring play, three contained an intraminute ask low within the cap (80¢, 94¢ and 85¢ gross). The three corresponding tapes contain 39 total trades. Three were qualifying YES-aggressor prints; all three traded 29.42 seconds *before* the Detroit–Orlando scoring play. Neither of the other two crossing minutes had a qualifying print. In the next wholly post-play minute, zero of 96 available candle ranges contained a sub-100¢ ask. Eleven markets open at the actual crossing had no enclosing-minute candle. [Intraminute checks](intraminute_summary.json)

The panel counts historical quote availability on the same fixed selections. These completed-minute observations leave a sub-minute opportunity unresolved.

## Attribution and clock quality

All 101 ESPN games matched the archived date, teams and scheduled tip. Of 5,315 pregame-listed strikes, 5,112 mapped by exact normalized player name to a unique ESPN roster ID. The 203 unresolved identities were spread over 35 games, so the first crossing describes the exact-matched universe. A separate check against NBA scoring names found one plausible suffix difference, Christian Anderson Jr. versus Christian Anderson, across nine of those strikes in three Charlotte games. His first qualifying buffered cross in the November 25 game came 22 minutes after the frozen selection. He made no qualifying cross in the other two. The other 194 unmatched strikes had no corresponding official scoring name under exact or suffix-only matching. [Unmatched-identity audit](unmatched_identity_audit.json.gz)

Every selected player was named in the corresponding ESPN play description. The 101 selected plays all occurred during the third quarter.

The ESPN feed moved a running team total on a nonscoring event or disagreed with the expected score increment in 71 games. The 30 unflagged paths independently produced zero fills. Most irregularities came from interleaved score markers. Comparing just scoring plays to independently accumulated team totals found prefix disagreement in eight games, including two selected actions. No earlier scoring credit lacked a wallclock or was recorded with a wallclock after the simulated decision. Ninety-nine games contained at least one reordered wallclock on a preceding play of any type.

Two separately published extracts of the NBA's official data, covering the same 101 action IDs, agree on all 101 scorers. They corroborate exactly 100 ESPN threshold crossings. At 7:35 in the third quarter of Milwaukee–Detroit on November 27, ESPN credited a three-pointer to Jaime Jaquez Jr., which took his reconstructed total from 10 to 13. Both NBA sources credit action 407 to Kyle Kuzma. Jaquez stayed on 10 and later finished with 16. The selected 10+ market nonetheless paid 100¢. The official sources corroborated the two other disputed selected *team* scores as score-marker errors while the selected player credits remained correct. Six of the eight flagged games also have direct NBA gamebook play-row checks. [Official final scorer's report](https://statsdmz.nba.com/pdfs/20261127/20261127_MILDET.pdf#page=1) · [NBA play-by-play](https://www.nba.com/game/0022600065/play-by-play) · [Public NBA source details](official_source_manifest.json) · [Gamebook links](official_gamebook_checks.json)

In the 100 officially corroborated crossings, the player had first reached the listed points threshold a median 20 minutes 11 seconds before the three-point-buffer play. The range was 26 seconds to 77 minutes 32 seconds. In 71 games the original threshold had already been reached at least five minutes earlier. These wall-clock differences include halftime and other game stoppages. [Official action-by-action threshold ages](official_threshold_age.json.gz)

The NBA’s event timestamps were 0.013–0.990 seconds later than ESPN’s integer-second wallclock (median 0.479). This is consistent with the same underlying event time rounded down. All of those sources were obtained after the games. The local game recorder independently observed the expected team score around 97 plays, including 94 where it also recorded the immediately preceding score. In those 94, the median lag from ESPN event time to receipt of the new team score was 8.74 seconds, ranging from 0.41 to 98.89 seconds. None of these recorder rows named the scorer. Heartbeats at play, decision and arrival were within 65 seconds for every game.

Kalshi’s official full-game definition includes overtime and uses official statistics at expiration. NBA records outrank ESPN. Corrections before expiration count. Early expiration and certain last-fair-price settlements are possible. The series rules PDF was last modified November 20. The original market-specific terms are retained per ticker. The replay used the actual payout field and would retain fractional values. All 101 primary and all 101 alternate selections paid 100¢. [Kalshi contract terms](https://assets.kalshi.com/contract_terms/NBAPLAYERSTAT.pdf) · [Source fingerprint](rule_provenance.json)

## Construction and reproduction

The first card specified an open-at-play condition. Before inspecting any joined candles, prints or payouts, a dated clarification aligned the primary opportunity with the requested first listed crossing. Fifteen game-level selections changed. The original variant and both opportunity digests are retained. The delay of 120 seconds plus a round-up to the next completed minute gave median trigger-to-decision time of 151 seconds, range 120–179. Arrival was 60 seconds later. The strict proxy requires active two-sided candles at both instants, a non-increasing arrival price within the 97¢ all-in ceiling and a non-block, YES-aggressor print ≥1 contract at or below the arrival ask strictly within the next 15 seconds. The one-contract fee uses the dated quadratic schedule and any event overrides. The read-time settlement/trade cutoff was October 8. All fixtures and prints fell on the recent API side. [Original card](../../../edge_search_120/f_history_protocol.md) · [Clarification](../../../edge_search_120/f_history_clarification.md) · [Event ledger](primary_ledger.csv) · [Coverage and hashes](coverage_manifest.json.gz)

Run the following from the repository root to reproduce the two ledgers and the supplemental tables from the portable extracts. These commands use no network.

```sh
python -m research.edge_search_120.f_history_intents
python -m research.edge_search_120.f_history_quality
python -m research.edge_search_120.f_history_replay
python -m research.edge_search_120.f_history_liquidity
python -m research.edge_search_120.f_history_intraminute
python -m research.edge_search_120.f_history_official
python -m research.edge_search_120.f_history_verify
python -m pytest -q research/edge_search_120/f_history_test.py
```

For an independent re-acquisition, run `f_history_source`, `f_history_intents`, `f_history_market`, `f_history_market --primary`, `f_history_liquidity --fetch`, `f_history_intraminute --fetch`, and `f_history_official --fetch` as Python modules under `research.edge_search_120`. The source stage needs the original dated public-input and inventory files. The optional `f_history_recorder` module scans the 169e1c8d local game and heartbeat files. `f_history_verify --raw` also verifies the original ESPN and exchange responses in the dedicated local request cache.

An executable observation would require a timestamped receipt with player identity and cumulative score, plus same-ticker displayed one-contract depth below the 97¢ fee-inclusive cap after that receipt and at the modeled arrival, followed by the prescribed print. Historical storage cannot resolve this. At 101 games per 16 calendar days, prospectively observing another 30 games takes roughly five calendar days, while 10 observed dates take at least 10 days. With zero supported fills the time to 16 fills is unknown. Collect this only as a read-only capability check, with any different latency registered separately.
