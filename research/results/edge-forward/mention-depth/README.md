# Can displayed depth reduce one-sided mention inventory?

**Collect data.** The new test posts one resting YES and one resting NO in the first five eligible 20–80¢ terms per new regular non-sports mention event. The candidate requires **an unrounded spread of at least 4¢ and at least 10 contracts at each best bid**. The control uses the same recorded bids on every mechanically postable pair. Passing requires a fresh independently received book before the original recorder’s placement, even if the subsequent trade would have won. The first 30 events stay fixed by first eligible placement. [Published status](../published/mention-depth/status.json) · [Frozen protocol](protocol.md) · [Event coverage](../published/mention-depth/coverage-events.csv) · [Placement receipts and missing reasons](../published/mention-depth/coverage-terms.csv)

The protocol locked at **December 8, 2026 19:33:05 UTC**, SHA-256 `4154a64e584b7d91c8b7699ef119a0894c76ae716a6c295cea9a624b7370e266`. The 76 events already placed by then are excluded in full. The original snapshot contained 810 regular paper records on 405 tickers in 32 events; the current pre-boundary population had 900 records on 450 tickers in 36 events. None included both best bid quantities at placement. The owned cost cache’s 23,141 files contained zero direct orderbook response fields. The 468 retained mention quote log lines had bid prices and spread, with zero size fields. The separate vocabulary recorder had no qualifying book receipt on the placement timestamps. This leaves **zero historical events** on which to evaluate the rule. [Coverage inventory](inventory.json) · [Placement key extract](placement-inventory-seed.json.gz) · [Exclusions](freeze.json)

## How the book precedes the order

A dedicated login LaunchAgent checks the existing recorder’s queued tickers every half-second. While eligible unplaced terms are about to be quoted, it requests their best bids from the anonymous batch orderbook API in groups of up to 60, refreshing each active ticker about every three seconds. Idle time produces no exchange requests. A separate 15-minute job reconciles immutable receipts to the original recorded NO and YES placement clocks. Both jobs reside in the main checkout and operate independently of the original recorder. [Deployment manifest](deployment.json) · [Kalshi’s batch orderbook endpoint](https://docs.kalshi.com/api-reference/market/get-multiple-market-orderbooks)

The latest completed request must arrive **strictly before both entry clocks and no more than ten seconds earlier**, with a round trip no longer than four seconds, current HTTP origin time, and best prices matching the original provider after its whole-cent rounding. The model uses the unrounded public prices and best displayed quantities for the filter. A newer error, stale response, mismatch, missing side or missed queue is recorded as missing. The coverage ledger distinguishes a ticker never seen in the queue, an in-flight request at placement, an old quote, and other failures. Market data can change between the two observations. Displayed size is the size at the old best bid, not an authenticated acknowledgement or the strategy’s own queue position.

An isolated check ran the installed capture path against 12 already-placed excluded tickers. The worker observed a simulated publication in a separate queue, requested real public books, and received Chewy AUTO’s 71¢ YES bid for 206 contracts and 28¢ NO bid for 159.66 contracts. The direct result preceded the simulated placement by 55 milliseconds. Its 1¢ spread failed the study’s postability and spread conditions. The check exercised acquisition timing with **zero forward enrollments**. No production placement time was manufactured. [Real book and timing evidence](capture-verification.json) · [Job and replay checks](verification.json)

A second isolated check requested one batch of 60 excluded tickers. Twenty-one met the original rounded 20–80¢ midpoint and at least 3¢ spread criteria. The first eligible ticker in lexical order was Adobe 3D. Its direct YES bid was 59¢ for 100 contracts and its NO bid was 34¢ for 13 contracts. A 7¢ spread and 62.5¢ midpoint gave simulated bids of 60¢ YES and 35¢ NO, both postable; the 4¢ plus ten-per-side filter passed. The book arrived 32.6 milliseconds before the isolated placement. Both probes are excluded from study performance. [Postable acquisition proof](capture-verification-postable.json)

## Execution and reporting

The common two-order gate requires both bids to remain passive on the observed book and their sum to be below 100¢. A pair failing this gate is a zero in both arms. On a candidate filter skip the control still posts and the candidate contributes zero. For each resting side the public tape must show one cumulative non-block contract from the opposite aggressor strictly through the recorded bid, after that side’s placement plus two seconds and before close. Fees use the series and any event override effective at that leg’s own full-lot print. NO pays the actual complementary settlement, including fractional values. One supported leg alone leaves directional inventory. The study records contributions from both-filled, NO-only, YES-only and neither-filled terms. Actual NO orders already placed by the separate recorder supply a limited comparison. Its YES mirrors are simulated.

The trigger is **all 30 fixed events having finalized their full public trade windows**, including events permanently missing an entry book. The checkpoint preserves the affected events in coverage. Its primary paired result has a complete-event denominator. Where all recorded unfiltered control outcomes are known, arithmetic bounds over all 30 events allow each missing filter decision to take either possible action. The 95% interval resamples entire event dates, and the report also supplies 97.5% intervals and a separate 80%-power sample estimate for joint follow-up planning with ERCOT. It reports 1¢ worse per filled side, removing the best event, gross deployed cost, month-level supported fills, and inventory attribution. A 30-event result is a variance pilot. [Secondary planning specification](planning.md)

At the old recorder’s historical cadence, 30 eligible events would take roughly **24 calendar days**. The fraction with fresh two-sided pre-entry size and the time needed for another 30 fully depth-observed events are unknown. A burst of more than 60 due tickers may require multiple batches. Missing executions, fee data and unobserved books stay distinct. Both jobs use local storage and anonymous public GETs and submit no orders.

## Reproduce and monitor

For a durable command from the main checkout or any other directory, use the pinned runtime.

```sh
PYTHONPATH=/Users/hyperionpett/code/kalshi-bot/data/raw/edge-forward-mention-depth-runtime /Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_forward.mention_depth_review status
PYTHONPATH=/Users/hyperionpett/code/kalshi-bot/data/raw/edge-forward-mention-depth-runtime /Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_forward.mention_depth_review replay
```

From the research checkout, these additional commands use the same canonical results and raw inputs.

```sh
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_forward.mention_depth_review status
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_forward.mention_depth_review replay
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_forward.mention_depth_inventory
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m pytest -q research/edge_forward/mention_depth_tests.py
launchctl print gui/$(id -u)/com.kalshibot.research-mention-depth-books
launchctl print gui/$(id -u)/com.kalshibot.research-mention-depth-review
```

The canonical results directory is `/Users/hyperionpett/code/kalshi-bot/research/results/edge-forward/mention-depth/`. At maturity it gains `milestone-30.json`, `review-30.json`, `review-30.md` and event/term ledgers. The capture database, gzipped content-addressed public responses and checkpoint replay inputs are under `data/raw/edge-forward-mention-depth/` in the main checkout. The monitoring runtime lives separately under `data/raw/edge-forward-mention-depth-runtime/`. Its jobs resume after macOS login. The installer is `python -m research.edge_forward.mention_depth_install`.
