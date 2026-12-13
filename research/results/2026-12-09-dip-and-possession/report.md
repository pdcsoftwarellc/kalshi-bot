# Men’s college dip priority and trailing-football possession

December 9, 2026. Keep the one-contract college trial at its current priority and keep the original trailing-football rule on paper. The college comparison is almost even after checking exchange fills. Possession raises the football return on deployed cost, but whether it adds cash depends on how a fill is inferred.

## College basketball

The two bids were recorded at the same instant on the same market and side in 144 completed games across 18 Central dates, November 19 through December 8. Eleven earlier games had only the 65¢ order. They fall outside this paired comparison. Each strategy gets at most one contract per game. A missed entry earns zero. [Paper and exchange order evidence](dip-orders.json) · [Paired games](dip-pairs.json)

| Evidence | 65¢ fills | 65¢ net | 65¢ ROI | 60¢ fills | 60¢ net | 60¢ ROI | 65¢ minus 60¢ |
|---|---:|---:|---:|---:|---:|---:|---:|
| Original paper ledger, 144 games | 15 | $1.2500 | 12.82% | 12 | $0.8000 | 11.11% | +45.00¢ |
| Exchange fills where available, fees on modeled fills, same 144 | 15 | $1.1900 | 12.13% | 13 | $1.1454 | 14.58% | +4.46¢ |
| Prior-season candle replay, 725 games | 98 | $13.30 | 20.88% | 83 | $12.20 | 24.50% | +$1.10 |

Of 48 accepted live orders at 60¢, three filled. The paper ledger missed the December 7 Incarnate Word–McNeese fill. The tape showed 769.08 contracts traded exactly at 60¢ and zero through the price. The exchange recorded one winning contract with a 0.42¢ fee, earning 39.58¢. Both accepted 65¢ live orders canceled empty. For each bid, the reconciled comparison uses the recorded exchange result wherever that bid was actually submitted. Elsewhere it uses the paper fill model with the dated maker fee. The fee was 0.40¢ at 65¢ and 0.42¢ at 60¢. Both market settlement and fee-waiver status were checked on the modeled fills. [Exchange fee and market checks](execution-inputs.json)

After that correction there were 13 common fills, two additional 65¢ winners and 129 games where both bids missed. The 65¢ bid earned 0.031¢ more per eligible game. Its descriptive 95% interval from resampling game dates is −0.58¢ to +0.82¢ per game. Removing the best game for 65¢ puts 60¢ ahead by 30.14¢. Much of the comparison still uses simulated fills. The live trader can commit to only one order per game.

The earlier season gives the same trade-off. The 65¢ bid earned more total cash, and 60¢ earned a higher return on the capital deployed. The 65¢ advantage was 0.15¢ per eligible game, with a date interval of −0.22¢ to +0.57¢. The archive uses estimated game starts, strict-through minute prices and the original zero-maker-fee assumption. It has no exchange queue evidence. [Archive game ledger](dip-archive.json)

## Trailing football

The original signal occurred in 58 games across 12 dates. For each game I read the possession-team ID from the original timestamped game state, joined it to the venue’s home and away identifiers, and checked the team against the winner market’s structured strike. The team markets existed before the signal. Identity metadata was retrieved after the games. One unquoted Utah–Texas Tech game had the home and away teams reversed in ticker order relative to the official milestone. The quote arrived late. All 22 priced games agreed on the team. An independent check of the trailer’s own book found 22 usable quotes, 28 late quotes and eight unusable books. [Signal rows and team identities](football-identities.json) · [Original signal and quote ledger](../2026-12-08-pre-entry-fact-coverage.jsonl)

| Entry model | Buy the trailer | Fills | Net | ROI | Possession filter minus all trailers |
|---|---|---:|---:|---:|---:|
| First sized ask within 30 seconds | Every eligible game | 22 | $1.8906 | 46.01% | |
| First sized ask within 30 seconds | Only with possession | 10 | $1.3183 | 49.16% | −57.23¢ |
| Same ask, with a confirming trade | Every eligible game | 17 | $0.9773 | 32.33% | |
| Same ask, with a confirming trade | Only with possession | 7 | $1.2136 | 67.94% | +23.63¢ |

Possession was with the trailer in 16 of 58 signals. Ten had usable asks over five dates, and four won. Of the 12 quoted games without possession, two won. Each modeled buy uses the first subsequent sized ask on the trailer and the taker fee, then holds to official settlement. The secondary check requires at least one cumulative contract of non-block YES-initiated trades in the same market at or below the ask within 15 seconds after the quote and before close. A public trade confirms activity at that price. An individual order could still miss it. [Trade counts, sizes and first confirming trade IDs](execution-inputs.json) · [Game-level cash flows](football-pairs.json)

Across all 58 opportunities, the filter changed net by −0.99¢ per game at displayed asks and +0.41¢ with trade confirmation. The respective date-resampled 95% intervals are −8.33¢ to +2.15¢ and −3.85¢ to +2.48¢. Removing the best game for the filter erases the positive trade-confirmed difference. [Summary statistics](metrics.json)

## Forward comparison

Enrollment starts December 9 at 12:25 p.m. Central. The existing workers record both paper bids and each football signal, including the original raw state and quote time. Run the read-only scorer with `.venv/bin/python -m research.edge_forward.dip_possession_review`. It reads the current ledgers, checks public exchange data as needed and prints the enrolled games and the paired differences to date. At the first check both cohorts had zero new games.

For college, compare 65¢ and 60¢ across jointly placed bids at the same instant. For submitted orders use recorded exchange fills and fees. For simulated orders use the paper fill and the applicable maker fee. Keep unresolved or unmatched orders visible. For football, compare the existing trailing-team entry with the same entry restricted to possession at the first signal, preserving the 30-second quote deadline. Report the displayed-ask and trade-confirmed variants separately. An unresolved team mapping stays out of a scored pair. For both studies use cents per eligible game as the primary decision measure, then report return on cost and the number of games that actually change the decision. The historical intervals use 20,000 whole-date bootstrap draws, seeded at 1209. They describe these exploratory recordings.

I would review dip priority after 30 new games with a fill at either bid, and review possession after 30 new games with a usable trailer quote. Keep all intervening misses and pending games in the coverage counts. At review, compare paired dollars after fees, the effect of removing the best game, and whether each execution model favors the same choice. These are proposed review points. A change in order priority or live status requires a separate decision.

[Forward scorer](../../edge_forward/dip_possession_review.py) · [Kalshi market and trade data](https://docs.kalshi.com/api-reference/market/get-trades)
