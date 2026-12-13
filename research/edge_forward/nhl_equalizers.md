# NHL equalizers forward recording

Enrollment opens December 8, 2026 at 7:20 p.m. Central (December 9 at 01:20 UTC). The existing sports recorder saves both winner-market listings and the game state roughly every 15 seconds when the score, state or listed prices change. Use games with a recorded scheduled start at or after enrollment. Exclude games already in progress at registration. For both rules, the first valid live score must be 0–0 in period one so an earlier equalizer cannot enter the comparison unnoticed. Keep games missing that opening observation in the coverage count.

For each game, follow two independent observation rules in regulation. Each gets one decision.

| Rule | First qualifying score change | Market to record |
| --- | --- | --- |
| Two-goal comeback | Three consecutive distinct live scores show the same team two goals behind, one behind and tied. The other team's score stays fixed. | Tying team's YES |
| First equalizer | A team one goal behind scores to tie, with the other team's score unchanged. | Tying team's YES |

Use the local state receipt time. Ignore explicitly delayed states, overtime and shootouts. Clear the score sequence after a downward correction. Freeze the team and ticker as soon as the condition occurs. When both rules trigger on the same play, keep both labels and count one distinct game.

Use the first listing for that game with a quote receipt strictly after the signal. Allow 30 seconds. A usable one-contract quote requires a positive bid below the ask, an ask below $1, positive displayed bid size and at least one contract at the ask. Preserve misses, unresolved teams and source row references. A displayed ask establishes a hypothetical entry price.

Review after 30 distinct new games have triggered the comeback, counting quote misses toward the checkpoint. At review, use official exchange settlements and taker fees to compare one hypothetical contract per usable entry against cash and the first equalizer. Show each rule across all enrolled games and both on common quoted games. Report how many entries actually differed, per-game net, return on deployed cost, missed and pending counts, and uncertainty by game date. This is an observation checkpoint.

The raw record grows automatically in `data/raw/live-games/`. Read the current games, decisions and quote evidence with `.venv/bin/python research/edge_forward/nhl_equalizers.py`.

### December 8 live selection

The sports trader's `nhl_two_goal_comeback` trial buys at most one YES contract on the equalizing team per game. It uses an immediate-or-cancel limit at the recorded ask. Submission requires a signal observed since the current worker started, a subsequent sized quote, and a latest recorded state that still shows the same tie in regulation. The 30-second deadline runs from the signal. The first equalizer continues as the recorded comparison. The trader journal and state track actual order acknowledgments, fills, fees and settlement separately from the displayed-ask replay.
