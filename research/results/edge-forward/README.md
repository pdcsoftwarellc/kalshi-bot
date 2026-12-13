# Forward study checkpoints

Each status file below gives the time of its last published observation. On the collection machine, remove `published/` from a path to read the current data. For example, `mentions-forward/status.json` updates on each mentions poll. The combined local report is `progress.md`.

| Study | Published status | Event and term coverage |
| --- | --- | --- |
| Non-sports mention order flow | [Status](published/mentions-forward/status.json) | [Events](published/mentions-forward/coverage-events.csv), [terms](published/mentions-forward/coverage-terms.csv) |
| Two-sided mention depth | [Status](published/mention-depth/status.json) | [Events](published/mention-depth/coverage-events.csv), [terms](published/mention-depth/coverage-terms.csv) |
| Earlier accepted NO orders | [Status](published/mention-accepted-followthrough/status.json) | [Events](published/mention-accepted-followthrough/events.csv), [terms](published/mention-accepted-followthrough/terms.csv) |
| Texas grid demand | [Status](published/ercot/status.json) | [Operating days](published/ercot/event_ledger.csv) |
| December 10 mortgage release | [Status](published/mortgage-dec10/status.json) | [Observation report](mortgage-dec10/report.md) |

The [NBA ladder collector](nba/README.md) records its live counts under `data/raw/edge-forward-nba-v1/`. Frozen protocols, final reviews, and milestone receipts stay in their respective study directories.

The [NHL equalizer study](../../edge_forward/nhl_equalizers.md) uses the running sports recorder. Its [local report](../../edge_forward/nhl_equalizers.py) reads the two-goal comeback and first-equalizer observations from the recorded scores and quotes.

To refresh the published copies from the collection machine, run the following from the repository root. Review the changes under `published/` before committing. The file list names only rolling reports and ledgers.

```sh
cd research/results/edge-forward
rsync -rt --files-from=.gitignore ./ published/
```
