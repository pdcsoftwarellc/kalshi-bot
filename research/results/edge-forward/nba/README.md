# NBA points-ladder prospective collection

The read-only collector began December 8, 2026 at 18:59:43 UTC. It enrolled 20 currently scheduled games. Its first decision is Boston–Atlanta at 23:30 UTC that day (5:30 p.m. Central). The next scheduled decision is San Antonio–Memphis at 02:00 UTC on December 9. Times can change when Kalshi issues a schedule revision.

The retirement clarification was recorded before the first decision-minute window. The updated service preserved the cohort start, the original probe, and every captured public receipt. [Amendment and deployment evidence](retirement-clarification.json)

At 18:59:46 UTC, the Boston–Atlanta plumbing check retrieved all 59 listed player strikes. Each had a two-sided direct book and at least one contract displayed at the best YES ask. This sample is outside the signal minute and does not count toward the 30-game checkpoint. The initial six public response hashes, one reconstructed full board and SQLite integrity passed independent verification. Restarting the service preserved the cohort start, probe, six receipts and all 20 scheduled games. [Timestamped launch evidence](launch-evidence.json)

## Scope and timing

The collector polls the Kalshi winner-event calendar and attached game milestones every five minutes, every 24 seconds in the three minutes before a decision when quote capture permits, and emits a local heartbeat at most every 15 seconds outside request processing. It captures two complete listings and their batch direct books in the decision minute, targeting 55 and 14 seconds before tip-minus-30-minutes. For any selection it requests a fresh candidate and control book at least 60 seconds after the decision, with a 15-second receipt deadline. Each HTTP request, raw response, book level, local clock and available server clock is retained.

The original freshness gate requires observed quote movement or volume growth for all three strikes during the completed minute. Priceable games with no ≥3¢ discount contribute zero to both arms. Stationary direct-book coverage, genuine sub-one-lot or empty asks, missing data, and unmatched candidates appear separately. Fees use as-issued series schedules, event overrides and any market fee waiver. Open selected legs are checked for settlement starting two hours after scheduled tip and then every 30 minutes. The exchange’s runtime cutoff and actual dollar payout handle archival partition changes and fractional values. [Frozen protocol](../../../edge_forward/nba_protocol.md)

The ordered checkpoint requires 30 priceable games across at least ten Eastern fixture dates and includes ties at the final decision timestamp. The prior study’s pace suggested approximately 16 calendar days. The first qualified selection and a sample of 16 displayed candidate one-lots have no reliable historical time estimate. This first new sample estimates feasibility and development variance. Retire at the checkpoint if zero qualifying discounts have an executable one-lot arrival and all selected arrivals have known depth. This includes no signals, an explicitly empty ask side, and sub-one-lot best asks. When zero are executable and any selected candidate lacks arrival evidence, mark feasibility unidentifiable and collect more data. An observed one-lot can establish feasibility even if the control or settlement is missing. Any independent paper-test decision still requires the December 7 adjusted intervals, minimum sample, fills, date count and execution stresses.

## Monitoring and replay

Run in the main checkout, or in any checkout carrying these source files.

```sh
cd /Users/hyperionpett/code/kalshi-bot
/opt/homebrew/opt/python@3.12/bin/python3.12 -m research.edge_forward.nba_recorder status
/opt/homebrew/opt/python@3.12/bin/python3.12 -m research.edge_forward.nba_recorder verify
launchctl print gui/501/com.kalshibot.edge-forward-nba
.venv/bin/python -m pytest -q research/edge_forward/nba_test.py
```

The verification command reads local evidence without issuing requests. It hashes the response archive, reconstructs full ladders, replays recorded decisions, validates dedicated fee receipts and checks arrival books and settlement amounts. Twelve tests cover empty, sub-one-lot, executable and unknown arrivals, ledger parity and the guarded predecision registration amendment. They also exercise a selected pair and fractional settlement, rescheduling, partial-batch recovery, late observations, retirement and exact NumPy bootstrap draw parity.

The durable output directory is `/Users/hyperionpett/code/kalshi-bot/data/raw/edge-forward-nba-v1/`.

| File | Use |
|---|---|
| `status.json` | Current counts, schedule, heartbeat, pending arms and completion. |
| `event_ledger.csv` | All enrolled games, decision reasons, recorded controls, arrival size, fees, payouts and net. |
| `observations.sqlite` and `responses/` | Write-ahead event database and content-addressed compressed public responses. |
| `startup_probe.json.gz` | First full direct book, recorded outside the signal minute. |
| `checkpoint.json` | Immutable cohort membership once the pilot reaches both thresholds. |
| `review.md`, `review.json` | Final decision, event denominators, dates, qualified/matched one-lots, monthly counts, penalties, adjusted intervals and power. Generated before `collection_complete` becomes true. |

The dedicated LaunchAgent is `~/Library/LaunchAgents/com.kalshibot.edge-forward-nba.plist`. It loads at user login after reboot and restarts its isolated research process after an abnormal exit. Collection requires the Mac to be awake, logged into this account, and online. The collector marks gaps when those conditions fail. Install or restore only this service with the following command.

```sh
/opt/homebrew/opt/python@3.12/bin/python3.12 -m research.edge_forward.nba_service install
```
