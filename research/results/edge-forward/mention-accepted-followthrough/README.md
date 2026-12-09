# Following the remaining acknowledged mention orders

The hourly research checkpoint tracks 22 original accepted NO orders on Adobe, AeroVironment, Broadcom, Chewy and Vail Resorts. These are the exact remaining five events from the earlier accepted-order audit. The roster was frozen December 8, 2026 at 20:12:19 UTC. The ten settled AutoZone/Toll Brothers terms have their own immutable report. [Registration](registered.json) · [Closed ten-term study](../mention-accepted-pair-terminal/report.md)

**Stop condition.** All 22 terms require terminal public tape, a final settlement, a dated fee schedule and independently recorded terminal NO quantity and cash. Completion publishes [report.md](report.md) and [terminal.json](terminal.json). The same files publish on the first scheduled run at or after **December 23, 2026 at 00:00 UTC**, with missing terms and reasons. Only evidence received before the deadline can enter the score. The checkpoint skips this collector once the terminal marker exists.

| Output | Interpretation |
|---|---|
| [Status](../published/mention-accepted-followthrough/status.json) | Completed terms have verified evidence. Completed events have all registered terms graded. Working terms can include fully executed NO positions awaiting settlement. Account statuses distinguish resting, executed and other authenticated statuses. No completed terms produces null P&L. |
| [Term ledger](../published/mention-accepted-followthrough/terms.csv) | All 22 remain in the ledger. Missing evidence retains a blank result. A complete terminal tape without a qualifying opposite-aggressor print is an observed public mirror miss. Terminal partials contribute their exact cash. The stop-reason column names the last evidence state for any term still missing at the deadline. |
| [Event ledger](../published/mention-accepted-followthrough/events.csv) | Graded terms and mechanically postable terms are subtotaled separately. Whole-event P&L requires all registered terms to have a complete grade. |
| Fixed local evidence | The main checkout’s data/raw/edge-forward-mention-accepted-followthrough/ stores a scoped account projection, cached public responses, terminal public bundles and immutable completed term receipts. Each completion commits hashes of the public bundle and source account state. |

The existing com.kalshibot.research-edge-checkpoints job invokes the collector hourly. It reads the local mentions ledger and retains only the exact registered tickers, original IDs, prices and placements. It hashes each existing NO acknowledgment ID to flag replacements and records actual fractional quantity, cash and fees. The first sample found 11 executed one-lot NO positions and 11 resting with zero fill, with 567¢ of recorded NO cost and zero public requests. A working partial remains pending. A terminal cancellation can retain a fractional fill. A terminal rejection with zero cash is counted as zero only with the matching acknowledgment. The collector has no authenticated exchange client.

A local settlement triggers a public fetch restricted to the registered ticker. Beginning December 10 UTC, up to two unresolved tickers per hour may receive a public settlement check when the local grade is unavailable. Each term gets at most one such fallback probe per UTC day. The collector reads the runtime cutoff, deduplicates paginated tape, checks every trade ID in the old overlapping window, and uses each side’s original placement plus two seconds. A hypothetical full YES requires one cumulative non-block contract in NO-initiated prints strictly below its YES bid before close. Dated series and event terms price the maker fee. The process caps requests at 22 per invocation, paces them, and enforces a 90-second collection budget. A file lock prevents concurrent collectors. Later hourly runs reuse complete pages. The machine must be awake and the user logged in.

Adobe TAIL (NO 39¢, YES 61¢) and AeroVironment ROBO (NO 76¢, YES 24¢) meet at 100¢. Their independent leg estimates are conditional accounting. The mechanically postable subtotal excludes them, leaving 20 terms. Even for those 20 contracts, an unsubmitted YES has no account-level fill proof. A true-YES range is supplied when the complete fee history establishes zero maker fees throughout its possible window.

Run the offline status, replay or fixture from the main repository root.

    .venv/bin/python -m research.edge_forward.mention_accepted_followthrough status
    .venv/bin/python -m research.edge_forward.mention_accepted_followthrough replay
    .venv/bin/python -m unittest research.edge_forward.mention_accepted_followthrough_test

Use the same module with the sample command for one bounded collection pass. The isolated fixture replays all ten already completed D markets, then exercises working partials, terminal cancellations, rejections, deadline handling and a wholly open roster that makes zero public requests.
