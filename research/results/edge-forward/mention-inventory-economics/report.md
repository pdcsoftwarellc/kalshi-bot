# Can the placement spread identify costly one-sided mention fills?

**Continue collecting paired execution evidence.** In 356 completed historical terms, avoiding four average-sized losing one-sided positions would have covered the 90¢ deficit if all profitable dual fills survived. Giving up 10% of profitable dual-fill earnings raises that hurdle to seven average-sized losses. The recorded spread gave little evidence that it could identify those losses on held-out event dates. In the original first-five universe, a fixed spread model made the result worse by 1.70¢ per eligible event. [Break-even ledger](break-even.csv) · [Historical model results](summary.json)

## The economic hurdle

The 317 terms with both whole-lot fills earned 995¢ in total. Of the 39 terms with a single fill, 38 lost 1,088¢ and one gained 3¢. The historical deficit was therefore 90¢. The 38 losses occurred in 20 of 28 events. Eighteen events made money and ten lost money. Individual event results ranged from Royal Bank of Canada at −135¢ to Dell at +54¢. The worst date, December 3, lost 126¢ across eight events. The other seven dates together gained 36¢. [Event ledger](events.csv) · [Date ledger](dates.csv)

| Profitable dual earnings sacrificed | Cash to recover | Share of 1,088¢ adverse losses | Losing terms to avoid at mean loss | Fewest to most required, depending on which losses |
|---:|---:|---:|---:|---:|
| 0% | 90.00¢ | 8.27% | 4 of 38 | 2–13 |
| 5% | 139.75¢ | 12.84% | 5 of 38 | 2–16 |
| 10% | 189.50¢ | 17.42% | 7 of 38 | 3–19 |
| 20% | 289.00¢ | 26.56% | 11 of 38 | 4–23 |
| 30% | 388.50¢ | 35.71% | 14 of 38 | 5–26 |

These bounds leave the +3¢ single-side win intact. For example, randomly sacrificing 10% of the 267 profitable pairs would forgo 26.7 pairs and 99.5¢ in expectation. A classifier that also removes the occasional winning single must avoid 17.47% of the 1,085¢ net one-sided loss at that trade-off. In the original first-five cohort, 108 dual fills earned 409¢ and all 14 singles lost a combined 546¢. The hurdle there already starts at 137¢, or 25.09% of adverse cash. At 10% sacrificed dual earnings, it rises to 177.9¢, or 32.58% and five average adverse cases. [Break-even scenarios for both universes](break-even.csv)

## Which pairs could rest together?

Improving both bids by one cent leaves the pair a gross margin of the quoted spread minus two cents. A 2¢ market therefore puts the proposed YES bid and reciprocal YES ask at exactly the same price. A second post-only order that crosses the book is rejected. Self-trade prevention can also cancel the incoming or resting order according to the selected mode. The two improved orders cannot stand together at these prices in the same account. [Kalshi order-book conventions](https://docs.kalshi.com/getting_started/orderbook_responses) · [Kalshi post-only and self-trade rules](https://docs.kalshi.com/api-reference/orders/create-order-v2)

Among 53 such terms, the public-tape proxy credited 50 dual fills at zero margin and three single fills totaling −32¢. Removing them at placement changes the whole-book result from −90¢ to −58¢. In the capped universe all eight such terms generated zero cash, leaving −137¢. A wider initial spread permits simultaneous prices, while subsequent changes to the book, queue position and order acknowledgments still determine actual execution. [Spread ledger](spreads.csv)

The execution proxy requires opposite-outcome-aggressor volume strictly through each bid. A YES leg requires a NO-initiated print and a NO leg requires a YES-initiated print. Across 317 two-fill terms, NO reached one qualifying contract first 184 times and YES first 133 times. The median gap was 12.08 hours, ranging from 23.64 seconds to 45.13 hours. These later directions and times cannot enter the original placement decision. No completed paired term in this archive had exchange acknowledgments for both sides. [Term ledger](terms.csv) · [Source execution audit and pinned public tape](../mentions-accounting-169e1c8d.tar.gz)

## Did spread help on other dates?

Each date’s predictions used the other seven dates. The fixed model estimated single-side probability from spread, then kept a term only when the spread margin and training-date average single-side P&L implied a positive expected net. Cash is per original eligible event with skipped terms at zero. The control takes every mechanically noncrossing pair. Brier gain measures improvement over training-date prevalence. [Frozen exploratory protocol](../../../edge_forward/mention_inventory_economics_protocol.md) · [Held-date term predictions](leave-date-out.csv)

| Cohort | Noncrossing terms taken / available | Control / filtered cash | Filter improvement per event, adjusted interval | Brier gain, adjusted interval |
|---|---:|---:|---:|---:|
| Full, 28 events | 137 / 303 | −58¢ / +8¢ | +2.36¢ [−8.76, +14.38] | +0.00029 [−0.00611, +0.00182] |
| First five, 27 events | 23 / 114 | −137¢ / −183¢ | −1.70¢ [−6.28, +11.73] | −0.00274 [−0.04934, +0.01189] |

In the full cohort the filter avoided 367¢ of net one-sided loss and sacrificed 301¢ of dual profit. In the capped cohort it avoided 268¢ and sacrificed 314¢. A simple comparator that assigned every term the same training-date single-fill risk while crediting its own spread margin earned +12¢ across all noncrossing terms and −184¢ in the capped universe. Estimating the risk itself from the spread contributed −4¢ and +1¢ respectively. [Cash by spread](spreads.csv) · [Predictions](leave-date-out.csv)

The central 98.75% intervals account for four predeclared exploratory endpoints. They resample whole dates, refit every held-date prediction, and enumerate all 6,435 eight-date multinomial count combinations with their exact weights. Degenerate fits removed 0.011% of bootstrap mass in the full cohort and 0.227% in the capped cohort. Eight irregular event dates from November 19 through December 3 limit precision. Leave-date-out fits can train on later dates and the archive had already been studied. The independent prospective registration remains separate. [Methods and source SHA-256 hashes](summary.json)

Reproduce offline from the repository root with `python -m research.edge_forward.mention_inventory_economics`. The input is the dated SSD 169e1c8d historical reconciliation. The script checks both source hashes and independently rebuilds the eight fitted folds from their individual observations. [Immutable accounting archive with both source files](../mentions-accounting-169e1c8d.tar.gz) · [Replay checksums](replay.sha256)

To verify in a fresh output directory from the repository root, run the following in the project Python environment. The verified environment used Python 3.12.13 and NumPy 2.5.5.

```sh
results_dir="$PWD/research/results/edge-forward/mention-inventory-economics"
replay_dir=$(mktemp -d)
python -m research.edge_forward.mention_inventory_economics --output "$replay_dir"
(cd "$replay_dir" && shasum -a 256 -c "$results_dir/replay.sha256")
```
