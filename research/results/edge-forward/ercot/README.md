# ERCOT daily peak and one-contract execution

**December 7 yielded 0¢ versus holding cash.** The 54,000 MW contract settled YES at 100¢, but its direct book had a 99¢ bid and zero displayed YES offers on all three preserved observations. Two books form the original decision/arrival pair, 62.286 seconds apart. The third belongs to the next source edition. No contract or fee was charged. The first official peak was **55,133.08 MW**, at hour ending 21:00 Central. ERCOT’s document 1308006579 was published December 8 at **05:50 CT**, 355 minutes after the 23:55 CT market close. The exchange settled at **14:30:59.011756 UTC** and published the same expiration value. [Official ZIP](https://www.ercot.com/misdownload/servlets/mirDownload?mimic_duns=cdr&doclookupId=1308006579) · [Exchange market](https://external-api.kalshi.com/trade-api/v2/markets/KXTXERCOTPEAKD-26DEC08-T54000) · [Pinned comparison](dec7-pair.json)

| December 7 preliminary edition, CT | Observed peak | First official peak minus preliminary | Revised hours in common |
|---|---:|---:|---:|
| 19:20, through HE19 | 54,731.93 MW | +401.15 MW | 0 of 19 |
| 20:20, through HE20 | 55,100.87 MW | +32.21 MW | 0 of 20 |

Additional hours account for the increases. This one source-to-final pair gives no estimate of down-revision risk on other dates. The first edition’s book receipts occurred at 01:53:16.112 and 01:54:18.398 UTC December 8. The later edition’s receipt was at 02:20:05.515 UTC. Earlier inventory found 32 historical first-complete CSVs, all 355 minutes after market close, with no retained decision-time preliminary version or direct book for those dates. [Source and book input archive](dec7-inputs.json.gz) · [Coverage](inventory.json)

## Prospective collection

The 30 fixed Central operating days run **December 9 through January 7**. The ticker carries the following calendar date. At the first official hourly edition crossing a strike by at least 500 MW, the recorder freezes the highest eligible threshold using the preissued full market listing. It requests the one-contract YES book immediately and at +60 seconds. Both asks must have at least one displayed contract and cost at most 97¢ with dated fees. The arrival ask must also respect the original limit. An earlier missing edition prevents identification of the first crossing. A direct-book gap leaves execution unknown unless another observed mandatory condition already ruled out a purchase.

The first scheduled in-cohort source edition is **07:20 UTC December 9** (01:20 CT). The next partial-day diagnostic edition after installation is 20:20 UTC December 8 (14:20 CT). The watch polls each hourly source window approximately every 15 seconds through five minutes after publication. It begins looking for each first complete official CSV and market settlement at 05:50 CT the following day and rechecks outstanding grades every 15 minutes. New opportunities end January 7. The operational cutoff for unresolved grades is January 15 at 06:00 CT. The first 30-day review can normally be published following the January 8 official CSV and exchange settlements. [Original registration](protocol-1932.md) · [Dated amendments](../../../edge_forward/ercot_amendments.md)

The excluded December 8 production check read the 13:20 CT edition at 19:40:20.039 UTC, 1,220 seconds after the edition clock. It observed 13 hourly totals, a peak of 58,545.29 MW, and 19 listed strikes. The frozen diagnostic selected 58,000 MW. Direct books at 19:40:20.416 and 19:41:20.588 UTC both displayed a 99¢ bid for 5,000 contracts and zero YES offers. The interval was **60.171 seconds**. December 8 was already in progress at registration, and this receipt was outside the five-minute prospective window. [Runtime evidence](launch-evidence.json)

The final review compares the one-contract strategy with holding cash, includes known zero days and identifies missing first crossings and executions. It reports realized fees and fractional exchange payouts, monthly one-lots, a 97.5% interval with 5,000 operating-date resamples, 1¢ worse execution, removal of the best day, and a development-only 80% power estimate for a 1¢ improvement when variation is estimable. A 30-day development sample does not authorize a paper test.

## Operation and offline replay

The user LaunchAgent is `com.kalshibot.edge-forward-ercot`. It loads at user login, restarts after an abnormal exit, and uses unsigned public GETs to allowlisted ERCOT and Kalshi endpoints. Collection requires the machine to be awake, logged in and online during source and book windows. All study code and its dependencies are preserved in an isolated runtime release. The live ledger and status are published to `/Users/hyperionpett/code/kalshi-bot/research/results/edge-forward/ercot/`; [status](../published/ercot/status.json) and [operating-day ledger](../published/ercot/event_ledger.csv) update while the service runs. The final files will be `review.md` and `review.json` in this directory. Timestamped raw responses and the SQLite database are in `/Users/hyperionpett/code/kalshi-bot/data/raw/edge-forward-ercot-v1/`.

```sh
cd /Users/hyperionpett/code/kalshi-bot
.venv/bin/python -m research.edge_forward.ercot_dec7 replay
.venv/bin/python -m research.edge_forward.ercot_recorder status
.venv/bin/python -m research.edge_forward.ercot_recorder verify
.venv/bin/python -m pytest -q research/edge_forward/ercot_test.py
launchctl print gui/501/com.kalshibot.edge-forward-ercot
```

The December 7 replay uses the portable input archive without contacting either source. The forward verifier checks raw hashes and rebuilds eligible editions, chosen instruments, displayed asks, dated fees, first CSVs and settlement values from recorded requests. Install or restore this dedicated service with `/opt/homebrew/opt/python@3.12/bin/python3.12 -m research.edge_forward.ercot_service install`.
