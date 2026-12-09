# Why the historical NBA ladder produced zero 3¢ selections

**The neighboring prices usually implied too little discount before fees.** Across 33 priceable games, eight had any middle strike at least 3¢ below a log-odds estimate made from neighboring midpoints. Using the original neighboring YES bids reduced that count to two. Charging the executable side of the middle quote left one. Its taker fee removed the final qualifying discount. The closest fee-inclusive margin was **1.7631¢**, 1.2369¢ short. The median game-best margin was −3.3751¢, 6.3751¢ short. [All 33 games ranked by original discount](games.csv)

| First obstacle to 3¢, in calculation order | Games, considering every eligible middle | Among the final game-best middles | All comparable middles |
|---|---:|---:|---:|
| Interpolated neighboring midpoints already imply less than 3¢ | 25 | 26 | 47 |
| Replacing neighboring midpoints with the YES bids | 6 | 5 | 7 |
| Paying the middle ask instead of its midpoint | 1 | 1 | 1 |
| Charging the dated one-contract taker fee | 1 | 1 | 1 |
| **Total** | **33** | **33** | **56** |

The first column tracks every strike still available at each stage. The second follows only the strike with the highest final discount in each game. One game had a different strike leading before costs. Only two of the 56 final discounts were positive, both below 2¢. [Triple ledger](triples.csv) · [Computed counts](summary.json)

## The two positive discounts

| Game and middle | Neighbor estimate | Middle YES bid / ask | Fee | Final discount | Shortfall to 3¢ | Comparable control for that middle |
|---|---:|---:|---:|---:|---:|---|
| Dec 1, Toronto–Houston, Kevin Durant 20+ | 61.4731¢ | 57¢ / 58¢ | 1.71¢ | +1.7631¢ | 1.2369¢ | None |
| Nov 23, Brooklyn–Minnesota, Danny Wolf 10+ | 48.3054¢ | 43¢ / 46¢ | 1.74¢ | +0.5654¢ | 2.4346¢ | None |

Durant’s 15+ quote was 85¢/86¢ and his 25+ quote was 31¢/33¢. Linear interpolation of their midpoints implied 1.2500¢ above the 20+ midpoint. Log-odds interpolation added 3.7376¢. The neighboring bid haircut cost 1.0146¢, the middle half-spread cost 0.5000¢, and the fee cost 1.7100¢. The saved decision candles for all three strikes qualified on traded volume alone. The closest extension game was Dec 7 Charlotte–Toronto at −0.1496¢. [Game ledger](games.csv)

All 56 comparable middles had adjacent strikes five points apart on either side. The frozen rule interpolates the two neighboring **bid** probabilities on the log-odds scale, then subtracts the middle ask and dated fee. Linear midpoint residual, log-odds adjustment, bid haircut, half-spread and fee reconcile to the final discount for each row. The respective medians were +4.8750¢, −3.1184¢, 2.1425¢, 1.0000¢ and 1.6100¢. These are separately computed medians. Log-odds curvature adjusted 42 of 56 linear midpoint estimates downward. [Per-strike decomposition](triples.csv) · [Original frozen reference functions](../../../edge_forward/nba_margin_audit_reference.py)

## What the archive observed

The original snapshot supplied 31 priceable games and 71 decision windows without a fresh comparable triple. One additional original fixture had its decision after the snapshot. The previously studied December 7 extension supplied two priceable games and one further window without a comparable triple. Across the 33 priceable games there were 782 listed, rule-consistent interior triples. The first eligibility failures were a missing minute candle for 571, an inactive candle for 151, an invalid active quote for two, and an over-10¢ neighboring spread for two. The remaining 56 passed. These counts assign each row its first obstacle. For example, 436 triples had an inactive candle when overlapping failures are included. [All triple flags](triples.csv) · [Source manifest](source-manifest.json)

| Decision-minute evidence on the three comparable strikes | Triples | Median fee-inclusive discount | Highest discount |
|---|---:|---:|---:|
| All three have intraminute variation in at least one quoted side | 33 | −4.3949¢ | +0.5654¢ |
| Some have quote variation and others qualify solely on volume | 17 | −4.2526¢ | −2.0820¢ |
| All three qualify solely on volume | 6 | −2.8495¢ | +1.7631¢ |

All 56 triples had two-sided closing quotes for the same completed minute. Five had intraminute variation on **both** bid and ask at all three strikes. A changing range establishes movement within that minute. A volume-only candle establishes traded volume. Neither identifies the exact bid and ask update times or the displayed quantity at the decision. Recorder heartbeats preceded the decision by 1.56–15.10 seconds, median 8.90 seconds. The game-listing timestamps were 7.89–900.13 seconds old and served only to verify the game schedule. [Quote evidence by ticker](quotes.csv)

Across 1,726 listed strikes, 927 raw decision candles contained 1,854 closing bid/ask values. Every closing value was an exact whole cent in the raw response and survived conversion to six-decimal cents. Rounding the final discount to two displayed decimals changed zero threshold decisions. Fee rounding increased a charge by at most 0.0088¢ and also changed zero threshold decisions. Direct player-book size, simultaneous point-in-time depth, queue changes and executable arrival prices for a qualifying pair remain unobserved. [Raw quote precision and request IDs](quotes.csv) · [Intermediates](summary.json)

## Controls and decision

The original rule selected zero candidates, so its conditional control match rate has a zero denominator. As a geometry diagnostic, the best middle in three of 33 games had another comparable middle in the same game and minute within the original 5¢ ask and 2¢ spread tolerances. Twenty-two games had just one comparable middle. Neither positive-discount game had a match. Arrival-size or settlement scoring would require an actual qualifying decision. **Continue direct quote collection under the original rule.** This historical decomposition supplies no basis for a parameter change or a paper test. [Per-game control geometry and original tie-breaks](games.csv)

The replay uses only prior studied fixtures dated November 21 through December 7, 2026. Inputs include the historical decision-minute market terms, schedules, exact raw candle closes/ranges/volume, and dated fee rules. They omit settlement outcomes and prospective December 8 data. Run from the repository root with Python 3.12 or later. The verifier compares every published game decision and every comparable-strike estimate, fee, and discount to the original functions. [Frozen diagnostic protocol](../../../edge_forward/nba_margin_audit_protocol.md) · [Portable inputs](decision-inputs.json.gz) · [Checksums](replay.sha256)

```sh
results_dir="$PWD/research/results/edge-forward/nba-margin-audit"
replay_dir=$(mktemp -d)
python -m research.edge_forward.nba_margin_audit --output "$replay_dir"
python -m research.edge_forward.nba_margin_audit_verify --output "$replay_dir"
(cd "$replay_dir" && shasum -a 256 -c "$results_dir/replay.sha256")
```
