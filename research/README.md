# Trading research

## December 7–8 edge studies

The [original comparison](results/edge-discovery-2026-12-07/report.md) covers the NBA points ladder and non-sports mentions. The [eight-rule ranking](results/edge-search-120/report.md) and [forward tracker](results/edge-forward/progress.md) record the subsequent studies. The [rule inventory](../outputs/01a252f2-5235-7bc3-8f2b-4cdeebf81167/kalshi-rules-2026-12-08.xlsx) gives the December 8 live settings and fee-inclusive P&L percentages.

From the repository root, replay the eight-rule study offline using its archived code and data. Its source manifest pins the versions of `paper/earnings.py` and `paper/mentions.py` in use when the study closed.

```sh
study_dir=$(mktemp -d)
study_python="$PWD/.venv/bin/python"
tar -xzf research/results/kalshi-edge-study-2026-12-08.tar.gz -C "$study_dir"
(cd "$study_dir/kalshi-edge-study" && "$study_python" -m research.edge_search_120.replay --verify)
```

The [December 5 paper enrollment and audit](2026-12-05-paper-and-rules.md) records the NBA injury and Central Park paper workers. The three active college trials had 11, 252 and zero settled live fills for the women's 15¢ dip, men's 35–50¢ underdog and men's 60¢ dip, respectively.

The experiment reports are versioned alongside the code. Raw recordings, API response caches, fitted models, and generated ledgers are local files. Replay examples with dated capture IDs require those local inputs.

The [December 2 NBA and NHL study](2026-12-02-game-edges.md) advanced zero new paper rules. The NBA halftime rest rule lost 3.81¢ per eligible holdout game and trailed the favorite by 6.69¢. The NHL overtime-loss rule lost 6.00¢ per eligible game and beat the favorite by 0.34¢. Its dated game ledger is included for offline replay.

The [NHL follow-up](2026-12-02-nhl-revisit.md) added 79 previously untested games. They earned 68¢ across 32 trade-supported fills. Across all 157 games the rule lost $7.44, or 4.74¢ per eligible game. It remains outside the paper schedule.

The [December 2 web search](2026-12-02-web-ideas.md) found one lead for data collection. A teammate's NBA points ask stayed at 56¢ after an injury announcement, with zero trades during the order window. A Central Park forecast rule earned 2¢ on four October fills and lost 2¢ at 1¢ worse execution. Neither earned a paper slot.

## Rules worth tracking

Snapshot from November 21, 2026, around 7:35 p.m. Central. Live dollars below are exchange-reconciled P&L after fees on settled fills. Paper and historical figures use the sizing and fee assumptions stated for each rule. Several sports rules can trigger on the same game.

| Rule | Evidence so far | What would strengthen it |
| --- | --- | --- |
| Men's college basketball underdog, 35–50¢, cheaper team book in the last ten minutes before tip | **Live trial. +$8.46 on 54 settled filled orders**, with five filled games still open. The delayed-entry variation gained only 0.46¢ per eligible game against early entry across the historical tape check. | Positive settled returns across additional game weeks at the existing trial size. [Timing study](november-rule-trials.md) |
| Women's college basketball favorite dip | **Live.** The 80¢ bid on a 90¢+ pregame favorite earned **+$4.60 on eight settled filled orders**. The separate 15¢ dip on an 80–90¢ favorite earned **+$1.77 on two**. | More settled games per rule. The paper-only 75¢ bid also merits watching, with six wins in seven fills and +9.40¢ per contract under the full taker-fee assumption. |
| First-round qualifying tennis favorite, buy the dip at 80¢ | **Live-enabled, zero settled real fills** at the snapshot. A broader, all-tour historical holdout had 279 fills and +5.6¢ per filled contract under the study's resting-order assumptions. The current qualifying-only live sample is narrower. | Measure actual qualifying fills, queue depth, and realized profit separately by tour. The 10¢ and 20¢ dips on 80–90¢ favorites are separate small-size trial variants. [Tennis study](parallel-round4.md) |
| NBA late favorite, leading by 6+ in the fourth quarter or overtime, ask 97–99¢ | **Paper.** All 16 qualifying forward taker entries won, averaging +1.86¢ per contract in the paper report. A single losing contract near 98¢ can erase dozens of wins. | Compare holding all entries with skipping 99¢ asks on new games. The entry cap added $0.56 historically and gave up $0.32 in the latest period. A 90¢ stop cost $10.59 across both periods. [NBA study](parallel-round4.md) · [Exit threshold replay](nba-thresholds.md) |
| Earnings vocabulary NO when the market expects at least 1.5 more phrases than last call | **Paper.** Seven historical signals, four corroborated one-contract fills, **+$1.56**. Forward worker at **0/30 qualifying calls**. The directional split came from inspecting the first panel. | Score all 30 calls including misses. Require a positive net and positive lower bound against the same-call control before a sizing review. [Vocabulary study](november-rule-trials.md) |
| Earnings phrase repeat, follow the last call's outcome on the same issuer and phrase | **Paper.** Fifteen eligible words entered across two calls, with no completed comparison in the report yet. Five S&P 500 closes below their 200-session averages suspend entries. | Review 30 completed calls against always-YES and always-NO on the same terms. |
| Non-sports mention YES, price band 20–80¢ | **Paper control.** The YES side averaged +10.03¢ per simulated fill on 35 fills from eight events under the report's resting-order fee assumption. The mirrored NO side averaged −7.11¢ on 36 fills. | Replicate over more independent events and charge realistic maker fees. Many words can win or lose together on one call. |
| U.S. gasoline 30-minute momentum | **Paper, one contract.** Historical +$1.08 on 41 fills, +$0.26 after an extra 2¢ per fill, and −$0.68 in the November holdout. | First review after 30 settled forward fills. Compare stressed net and the same-strike favorite on all selected days, including misses. [Gasoline study](fuel-offer-discovery.md) |
| Men's college road underdog, 25–34¢ | **Paper, one contract.** The prior season returned +$10.18 on 113 trade-supported buys. November had zero such buys on 16 signals. | Measure how often either team book offers one contract, how often a subsequent buy supports the selected quote, and both after-fee returns. [Road-underdog study](cbb-home-underdogs.md) |

**Rules with weak or adverse evidence.** The men's 80¢ favorite dip and its just-in-time version lost $18.21 on seven and $22.90 on three settled real fills, respectively. The gasoline neighbor discount lost $6.19 across the three historical periods. TSA trend adjustment lost $1.48 on four November fills. Earnings-letter highlights lost $0.90 on four corroborated entries. CPI crossings produced zero five-minute fills in 46 signals. [Fuel and TSA](daily-fuel-tsa.md) · [Letters and CPI](public-signal-replay.md)

Refresh the forward figures with `.venv/bin/python -m paper.trader report`, `.venv/bin/python -m paper.mentions report`, `.venv/bin/python -m paper.vocabulary report`, and `.venv/bin/python -m paper.gasoline report`.

The November 23 test of 25–34¢ men's college home underdogs lost $3.97 across 53 simulated fills. Road underdogs at the same prices earned $10.18 on 113 prior-season simulated fills, with zero trade-confirmed buys on 16 November signals. [Home-underdog replay](cbb-home-underdogs.md)

## Testing the monthly API cost

Run the historical ATP experiment from the repository root. Results and individual order and fill records are saved under `data/processed/api-cost-research/`. The source requests are cached in `data/raw/cost-research-v1/`. The current cache reproduces the November 17, 2026 snapshot offline. A new download after archival will require routing requests to Kalshi's historical endpoints.

```sh
.venv/bin/python research/api_cost.py --monthly-api-cost 80
.venv/bin/python research/forward_odds.py
```

The historical study estimates an overall Elo rating from ATP singles fixtures starting July 1, 2026. Both players need five eligible matches. Each UTC day's estimates use results dated at least seven days earlier. A trade decision occurs one hour after both markets in a pair have opened, rounded up to the minute. The player identity must match uniquely and both providers' start times must be later than the five-minute order window. The study uses settled events and final fixture metadata, so schedule revisions and missing coverage can affect the sample.

For each pair the alphabetically first ticker represents both possible sides. Entry requires ten cents of estimated edge after fees and a two-sided quote from the preceding five minutes. One contract is simulated at the quoted limit only when an ordinary same-side taker trade of at least one contract prints at or through the limit between two seconds and five minutes later. Public trades and minute quotes cannot establish order-book queue position. The study assumes the general quadratic taker fee at multiplier one, rounded up to the cent. No account-specific fees or rebates are used. [Kalshi market history](https://docs.kalshi.com/getting_started/historical_data) · [Fee schedule](https://kalshi.com/fee-schedule)

Each evaluation period starts with $25 of simulated cash. Orders reserve their full cost until expiry or settlement. Profit is attributed to the entry period using the exchange payout. The second period spans half of November and receives half the monthly subscription cost. The all-win ceiling assumes every signal fills at its limit and pays $1. It measures maximum earnings at the specified size and prices.

The forward command takes one observation of each matched upcoming event. For each bookmaker with prices on both players, it normalizes the implied probabilities and takes the median across at least three books. Only scheduled, non-live fixtures with more than 30 minutes remaining by both sources can qualify. A five-cent estimated net edge triggers a second depth check at least two seconds later. Snapshots include receipt times, source odds, status, both start times and the book. Odds freshness before receipt, common pricing sources, and retirement settlement differences remain potential sources of error. Repeated snapshots of one match are observations of the same event. Run results are local paper records.

## First service break

This study uses the fixtures with a verified identity, settlement and prematch
quote from the ATP cost experiment. Coverage therefore depends on the earlier
study's filters. An early break is the first service break in the first six
ordinary games of set one. A strong favorite has a prematch midpoint of at
least 0.60. The broken player receives in the next game. The adjustment adds a
regularized intercept, game number and game deficit to the log odds of the
prematch midpoint. October fixtures settled before November train the model.
November 1–15 fixtures check prediction error. The historical input lacks
post-break receipt times, so these results measure outcome prediction.

```sh
.venv/bin/python research/break_study.py
.venv/bin/python research/record_break.py --seconds 240
.venv/bin/python research/score_break.py data/raw/first-break/<capture-id>.jsonl
```

The initial reference price is the latest fresh two-sided minute quote one
hour after listing. Sparse books in the first live trial motivated a second
reference time, 30 minutes before the earlier provider or exchange start. A
separate fit uses that reference on historical fixtures from the original
sample. The same November matches can appear in both checks.

The recorder stamps Kalshi snapshots and incremental depth changes, tennis
updates and REST score polls with local UTC and monotonic receipt times. It
tracks the open ATP markets discovered at launch and ends after the specified
duration. Each new recording starts a new baseline. The scorer requires an
observed transition from an unfinished game to a confirmed break on the same
feed, consistent set totals, and a new game at love-all. Historical catch-up
messages cannot trigger a purchase. A sequence gap invalidates the local
order books until replacement snapshots arrive.

Two seconds after receiving the break, the scorer reads the book as it stood
at that instant. It requires a two-sided book updated within five seconds,
one contract of displayed depth at the ask, and at least five cents of modeled
edge after a conservative entry fee. A fill is simulated. The scorer saves a
paper report under `data/processed/first-break/`. Re-running the scorer on
the same tape updates any paper fill with the published Kalshi settlement
when available. Count at most one entry per fixture across recordings. The
capture has no order-submission path.

## Parallel strategy experiments

The [first round](parallel-experiments.md) includes the Rocha cash-out replay. The [second round](parallel-round2.md) covers favorites under break-point pressure, WTA favorite pricing, one-sided aggressive trades, displayed depth, and passive spread capture. Each report identifies its observation window, order assumptions, costs, and supporting ledgers.

## Native trading frequency at confirmed set results

`research/set_frequency.py` replays the frozen native ATP model at the first
minute close on or after both players' set-winner contracts publish complementary
binary settlements. The primary checkpoint is set one. A secondary checkpoint
uses the same settings at a confirmed one-set tie. The market must still be
open. The score prefix must agree with the completed set results. The study
assumes those points have reached the score feed by decision time. A late
exchange settlement can leave this forecast behind play in the following set.

For the October and November 1–15 windows, the replay buys at the whole-cent
limit only when a non-block same-side taker print of at least one contract
appears at that price or better between two and five seconds after the decision.
Public minute quotes and prints cannot establish private queue position or the
exact time a historical score update was received. Cash and open cost share
the $25 budget, with one contract per signal and a hold through match settlement.
At these checkpoints a best-of-three match permits at most two signals. Between-set
opportunities and point-by-point opportunities have different frequencies.

```sh
.venv/bin/python scripts/download_data.py --source api-tennis --start 2026-10-16 --end 2026-11-16 --fixtures-dir data/raw/set-frequency-atp
.venv/bin/python research/set_frequency.py
```

This uses the native-atp fitted artifacts, their original July–October fixture
cache, and recorded trading settings. Per-period ledgers, exclusion counts,
fees, net trading profit, API overhead and the all-signals-win ceiling are in
`data/processed/native-atp/set-frequency/`. [Kalshi candlesticks](https://docs.kalshi.com/api-reference/market/get-market-candlesticks) · [Kalshi fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf)

## Market-informed forecast and point-feed timing check

`research/market_anchor.py` uses the prematch midpoint as the starting YES odds
and multiplies those odds by the ratio of the native model's current odds to
its opening odds. The opening model averages both possible starting servers.
The midpoint must come from a two-sided quote with a spread of four cents or
less, no more than five minutes old, at the reference time 30 minutes before the
earlier recorded provider or exchange start. Historical schedules may have been
revised. Both arms use identical matches, native confidence, set confirmation
times, trading thresholds and cash simulation. September 22–30 adds an earlier
post-training slice. October and November have appeared in previous studies.
The output includes each arm's ledger and the time from the close of the set
market to the decision. This interval measures the research checkpoint's delay.
It does not reveal the timestamp of the point that ended the set.

`research/score_feed_markout.py` asks how much executable price movement
remains after a point receipt on the recorded Challenger feeds. It includes
only single, actionable point updates. Record the point winner's sized ask two
seconds after receipt and their sized bid 30 seconds after receipt, with two
cent-rounded taker fees. Quotes must be two-sided, show at least one whole
contract per side, and be at most five seconds old. These are displayed-price
estimates. Windows can overlap and the report gives per-window and
match-weighted averages. The fresh three-minute capture is reported separately.

```sh
.venv/bin/python research/market_anchor.py
.venv/bin/python research/score_feed_markout.py data/raw/first-break-challenger/1794948159745656000.jsonl data/raw/first-break-challenger/1794952034312915000.jsonl --fresh data/raw/first-break-challenger/1794954154690820000.jsonl
```

Outputs live under `data/processed/native-atp/market-anchor/` and
`data/processed/native-atp/score-feed-markout/`.

The [third batch](parallel-round3.md) tests bookmaker revisions, deciding-set prices, first-set point dominance, routing between player contracts, and a separately recorded point-confirmed odds-revision rule.

The [fourth round](parallel-round4.md) moves to Kalshi-only data across sports and other categories. It covers late-game favourites, resting bids on heavy favourites that dip in play, and about thirty hypotheses that failed, with the evidence for each.

## Full-match forward pilot

`full_match.py` records the point-confirmed bookmaker revision rule across a prospective Challenger singles cohort. The default run ends when all 30 enrolled fixtures have a terminal record. While the Mac is awake, it discovers listings every minute and enrolls uniquely linked, scheduled fixtures within 20 minutes of the provider's start time, before any evidence of play. Earlier starts have priority when the cohort is nearly full. The roster is keyed by fixture and exchange event, and includes cancellations and zero-signal matches.

From the repository root, with the project environment active:

```sh
python research/full_match.py record --directory data/processed/challenger-pilot
python research/full_match.py report --directory data/processed/challenger-pilot
```

For this linked worktree, reuse the original environment and preregistration:

```sh
../../.venv/bin/python research/full_match.py record \
  --directory data/processed/challenger-pilot \
  --env-file ../../.env \
  --protocol ../../data/processed/forward-pilot/1374b01/protocol-v1.json
```

Keep the Mac awake and connected for continuous coverage. Ctrl-C ends the monitored window. Run the same command and directory to resume. An optional `--window-minutes N` sets a wall-time budget for a session. Each trial directory has one writer, an immutable protocol and append-only JSONL sessions. Credentials stay outside the recordings. The recorder polls paired odds and scores once per five seconds while fixtures are active, and maintains a separate authenticated read-only order-book connection per enrolled fixture.

Each session records UTC and monotonic receipt times. After a disconnect or a sequence gap the recorder reconnects with backoff and requires a new snapshot. Replay invalidates the affected book from the last trusted frame. A restart invalidates all active books and breaks odds comparisons. An order whose entry or exit cannot be priced remains explicitly uncertain, and its cost stays reserved. A missing listing or disappearance from live scores alone never ends a match. The supervisor uses an explicit fixture status; after 48 hours past scheduled start an unconfirmed terminal is retained as incomplete.

The capture command writes `report.json` at shutdown; `report` can also read the active journal and write a point-in-time `status.json`. Inspect the per-fixture coverage, live poll count, fraction with verifiable odds and fresh sized quotes, revisions, orders, fills, closed results and unresolved attempts. Full coverage requires a book before a verified opening at love-all, a confirmed terminal, continuous capture and verified sized pricing on every observed live poll. Partial pricing and interrupted, pending or unconfirmed fixtures remain in the denominator. Window durations include internal gaps; restart downtime is visible between windows. The economics section compares closed simulated profit after entry and exit fees with the $80 one-month cost. It does not project a monthly trading rate from partial recordings.
