# Prospective non-sports mentions monitoring

A separate macOS LaunchAgent reads the existing mentions ledger every 15 minutes. Its only exchange operation is anonymous public GET. The canonical status and completed review live under the main checkout even if the research worktree is removed. [Published status](../published/mentions-forward/status.json) · [Event coverage](../published/mentions-forward/coverage-events.csv) · [Term coverage](../published/mentions-forward/coverage-terms.csv) · [Frozen protocol](protocol.md)

The freeze excludes 76 entire events with placements by **December 8, 2026 at 18:46:36 UTC**. This covers all 1,282 pre-boundary recorder entries and all 31 events in the original first-five study, including pre-existing events with future call dates. Additional pre-boundary placements found in subsequent reads exclude their entire event. The compact provenance file contains only the identity and time of the original placements. [Boundary manifest](freeze.json) · [Original placement keys](baseline-placement-keys.json.gz)

Each newly eligible event is registered regardless of flow or eventual outcome. The first five 20–80¢ terms use their recorded NO and YES bids and separate arrival clocks. A missing mirror, unproven one-contract execution, missing fee, unclosed opportunity set, or incomplete settlement remains separately identifiable. An observed full-window miss contributes zero. Each filter skip also stays in the candidate denominator at zero. Final trade windows are reacquired in full after settlement, with runtime market/trade cutoffs and paginated, deduplicated public prints. Direct exchange acknowledgments from the existing recorder are compared only through each poll’s time. The monitor never submits an order. [Original research rules](original-frozen-rules.md) · [Kalshi historical routing](https://docs.kalshi.com/getting_started/historical_data)

**The milestone is the 30th observed completed event.** Coverage retains both first-placement and first-completion ordinals. If several events first complete in one poll, the last market/eligibility closure, first placement and ticker determine their order. The immutable checkpoint preserves the first 30 complete pairs, all other known placements, all same-poll completions and every pending event. Capped events that remain pending continue to be monitored after the trigger. The all-placement result retains a missing denominator while any enrolled candidate outcome is unknown.

At the trigger, the service writes `milestone-30.json`, `review-30.md`, `review-30.json`, `checkpoint-events.csv` and `checkpoint-terms.csv` beside the status file, and archives the exact inputs with a checksum. The review computes date-clustered 97.5% intervals, supported fills by month, fee-inclusive returns, paired improvement, +1¢ per-fill stress and best-event removal. Outcomes cannot promote the candidate at 30 events because the original 1¢ development power calculation requires 102,530 paired events. The original pace suggested roughly 24 calendar days for 30 events and 32 days for 16 candidate fills. Those planning figures precede the prospective start.

## Status and replay

Run from the research checkout with the existing Python environment.

```sh
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_forward.mentions_forward status
/Users/hyperionpett/code/kalshi-bot/.venv/bin/python -m research.edge_forward.mentions_forward replay
launchctl print gui/$(id -u)/com.kalshibot.research-mentions-forward
```

The status command reads the current JSON. Replay works offline before the milestone, and independently recalculates the frozen metrics and event IDs once the checkpoint exists. The normal launch interval is 900 seconds. Between polls the loaded job shows `state = not running` and its previous exit code. Stable raw inputs, immutable response bodies, request manifests and logs are in the main checkout’s `data/raw/edge-forward-mentions/`. The installed runtime is in `data/raw/edge-forward-mentions-runtime/`. Its only strategy dependencies are exact copies of the original pure scoring functions. [Installed job and source hashes](deployment.json) · [Verification](verification.json)

For a fresh installation from this worktree, run `python -m research.edge_forward.mentions_forward_install` in the project environment. It installs only the named research LaunchAgent. Monitoring resumes after macOS login. Monitor health and input freshness are published beside the coverage counts.
