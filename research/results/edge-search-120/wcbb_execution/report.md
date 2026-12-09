# Women's college 15¢ resting-order execution calibration

A qualifying trade strictly through the resting price by market close correctly classified all **19 orders with timestamped submission acknowledgements**. Ten filled at the exchange and nine were canceled empty. For four of the ten fills, the first through-print came after the trader had already observed the fill. The proxy identified which long-lived orders eventually traded. Its time of first evidence could be more than an hour late.

| Clock and proxy | Eligible orders | Actual fill, proxy fill | Actual empty, proxy fill | Actual fill, proxy miss | Actual empty, proxy miss |
|---|---:|---:|---:|---:|---:|
| Acknowledgement + latency, strict through | 19 | 10 | 0 | 0 | 9 |
| Acknowledgement + latency, through or at-price touch | 19 | 10 | 0 | 0 | 9 |
| Five missing acknowledgements, scan-loop sensitivity, strict through | 5 | 2 | 0 | 0 | 3 |
| All accepted orders, scan-loop sensitivity, strict through | 24 | 12 | 0 | 0 | 12 |

The timed comparison covers 11 fixture dates. All 11 had zero by-close classification errors. Even assuming independent, comparable dates, the exact one-sided 95% upper bound on the chance of at least one error on a date is 23.84%, using `1 − 0.05^(1/11)`. Using the known clocks, modeled arrival occurred 6.88–13.31 seconds after the scan-loop start, median 8.25. The five missing clocks were on November 19–20 and were retained separately. Fourteen insufficient-balance rejections remain in the 38-signal ledger and original benchmark denominator. None entered the exchange-order calibration.

As a supplemental clock check, all 24 exchange-generated order IDs used UUIDv7. Their UTC generation times were encoded at whole-second precision. Each of the 19 timestamps with retained local logs lay within the bracket from local submission to acknowledged response. Eighteen matched the acknowledgement second and one preceded it by one second. For the other five, ID generation occurred 2.73–3.39 seconds after loop start. Starting at the end of the ID-generation second plus two seconds again yielded 12 true positives and 12 true negatives. The encoded value dates generation of the identifier. The five local receipt times remain missing. The extract carries an anonymous reference and decoded timestamp. [RFC 9562 §5.7](https://www.rfc-editor.org/rfc/rfc9562.html#section-5.7) · [ID-clock cross-check](id_creation_ledger.csv)

## When did a through-print appear?

The first through-print followed modeled arrival by 5.08–94.17 minutes among the ten timed fills, median 71.81 minutes. None came in the first minute. Six already had strict evidence when the trader first logged their exchange fills. For the other four, each first through-print followed the first logged fill-poll second by the amount below.

| Actual three-contract fill | Through-print delay after first logged fill poll | Initially observed contracts ahead |
|---|---:|---:|
| Nov 27, St. John’s–Richmond | 4.54 s | 0 |
| Dec 2, Saint Mary’s–New Mexico State | 610.91 s | 1 |
| Nov 23, Gonzaga–California | 1,350.76 s | 0 |
| Dec 5, Maryland–Connecticut | 3,680.13 s | 0 |

All ten timed fills had a qualifying exact-price, exact-three-contract print before the first actual fill-poll response. Nine had one such print in that interval; one had two. Some likely include the account's own fills. The anonymous public tape carries no order ID. The exchange-filled quantity was three for each of the twelve positive orders, and all twelve printed strictly through for at least three contracts by the closing bound. Counting at-price touches changed none of the terminal labels. Other cohorts with touch-only trades can behave differently.

All 24 orders had an initial queue estimate. Six of ten with a positive first queue estimate filled, and six of 14 initially showing zero ahead filled. The first queue estimate ranged from zero to 3,619 contracts and was sampled after submission. At-price volume and a sampled queue cannot establish exact queue position at an execution.

## Cost and coverage

The 12 filled orders bought 36 contracts for **$25.38**, with **$0.00** exchange fees and **+$4.62** realized net. Every normalized entry equaled its resting limit. On a one-contract-per-fill basis the total was +154¢ on 846¢ spent (+4.05¢ per original signal), reproducing the December 6 fee-inclusive return of **+18.20%**, with its original date-clustered 95% interval of **−22.98% to +43.04%** across all 38 completed signals. These are the historical benchmark outcomes. The dated series schedule specified quadratic taker fees and zero maker fees, consistent with all 12 observed charges.

The prediction was frozen before opening public tapes. Every accepted NO order was acknowledged with zero immediately filled and used the broker's GTC resting limit. The broker did not set an explicit post-only flag for this rule. The primary start is the end of the timestamped acknowledgement second plus 2 seconds. The secondary start is the original loop timestamp plus 2 seconds. Public print timestamps had to lie strictly between start and expiry, with a YES aggressor and at least one non-block contract. Strict evidence requires NO price below the resting NO bid. An equal price counts only in the separate touch diagnostic.

There was no affirmative early-cancel record or replacement flag for any of the 24. The authoritative market close therefore supplies an upper bound for those GTC exposures. All 12 canceled-empty orders had no qualifying through or touch even by that later upper bound. For filled orders, the later prints measure window-level classification. The independently logged fill polls show when an order had already exited the book.

The original 23,141-file cache had no exact market-detail GET for this fixed set. The read-only backfill used 79 public request identities, paginated when needed and deduplicated 60,495 trade IDs across 24 completed windows. The October 8 settlement and trade partition cutoffs placed these markets and trades on the recent endpoints. All qualifying-direction print fields were present, and no queried trades were flagged as blocks. Actual disposition, price, side, fee, queue, partial-clock status, market close and first supporting timestamps appear in the ledger. [38-signal ledger](event_ledger.csv) · [Frozen specification](../../../edge_search_120/wcbb_execution_protocol.md) · [Coverage](inventory.json) · [Checksums](manifest.json.gz)

## Reproduce offline

```sh
python -m research.edge_search_120.wcbb_execution_score
python -m research.edge_search_120.wcbb_execution_idtime
python -m research.edge_search_120.wcbb_execution_verify
python -m pytest -q research/edge_search_120/wcbb_execution_test.py
```

With the original cache present, `wcbb_execution_verify --raw` reloads each response and independently checks every trade ID inside the frozen windows. To rebuild the public extract, run `python -m research.edge_search_120.wcbb_execution_market`. The order inventory stage, `wcbb_execution_inventory`, additionally requires the pinned review files and the retained local trader logs. The portable extract includes the matched log lines and per-line hashes, with account order identifiers hashed.
