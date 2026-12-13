# Kalshi Tennis Trading Bot

A live tennis trading bot that predicts match win probabilities in real time using a point-by-point Bayesian model and trades (or paper trades) on Kalshi prediction markets.

The research workflow can download ATP singles history from API-Tennis, train a
point model, and score held-out matches. Trading replay additionally requires
timestamped predictions, Kalshi quotes with depth, and exchange settlements.
The [research guide](research/README.md) links the experiments, results, and replay commands.
The [rule watchlist](research/README.md#rules-worth-tracking) gives settled live results, paper evidence, and review criteria.

---

## How it works

### Prediction pipeline

Each live point from the API-Tennis feed triggers the following chain:

```
API-Tennis WebSocket
    → TennisFeed          parse point event
    → MatchTracker        GBDT + BayesianUpdater → win probability
    → MarketFinder        fetch real Kalshi bid/ask prices
    → evaluate_signal     edge + quarter-Kelly sizing
    → RiskManager         exposure cap
    → TradingGuard        stop-loss / pause
    → TradingBot         simulate paper fill, log to DB
    → BroadcastHub        push update to web portal
```

### Model

The model is a three-layer stack:

| Layer | What it does | File |
|-------|-------------|------|
| **GBDT (XGBoost)** | Predicts P(server wins point) from pre-match + in-play features | `tennis/model.py` |
| **BayesianUpdater** | Beta-Binomial conjugate update of p_serve after each observed point | `tennis/updater.py` |
| **Markov chain** | Propagates p_serve analytically through game → set → match (Newton & Keller 2005) | `tennis/markov.py` |
| **Calibrator** | Symmetric odds calibration fitted on validation match states | `tennis/calibration.py` |

At match start the GBDT estimates a separate service prior for each player. Each observed point updates only the player who served it. Paired posterior draws propagate uncertainty through the actual score and service order.

### Features

Pre-match features (computed once per match):
- Surface-specific Elo with an all-surface fallback when history is missing
- Rolling serve/return win % (last 52 weeks)
- Head-to-head record
- Tournament level, surface, ranking difference

In-play features (updated each point):
- Running serve points won %
- Return points won %
- Momentum over last 5 and 10 points
- Set/game score, tiebreak flag, final-set flag

### Signal evaluation

`integration/edge.py` — four sequential gates before a trade is placed:

1. **Confidence** — Bayesian CI width narrow enough (`MIN_CONFIDENCE`, default 0.60)
2. **Points observed** — at least `MIN_POINTS_OBSERVED` (default 10) played
3. **Edge** — `model_prob − market_ask > MIN_EDGE_PCT` (default 0.05) on YES, or equivalent on NO
4. **Net dollar edge** — edge in dollars after the bot’s assumed $0.07/contract entry fee > `NET_EDGE_MIN_DOLLARS` (default $0.10)

Position sizing: **quarter-Kelly**
```
cost_per_contract = price_in_dollars + entry_fee
kelly = (edge - entry_fee) / (1 - cost_per_contract)
contracts = floor(kelly / 4 × bankroll / cost_per_contract)
```
Capped at `MAX_CONTRACTS_PER_SIGNAL` (default 20).

---

## Paper trading

By default (`python bot.py`) the bot simulates fills in `TradingBot._execute_signal`:

- **Prices** are fetched from the **production Kalshi API** with no authentication — `/markets` is publicly readable, giving real live bid/ask spreads.
- **Orders** are never sent. The bot updates in-memory risk/position tracking directly.
- **All simulated fills are persisted** to `DB_PATH` with `mode="paper"` and are visible in the web portal.
- Restarts reset in-memory exposure and positions while preserving DB history.
- Paper fills assume execution at the listed price; they do not model queue priority,
  available liquidity, slippage, or settlement. They are not evidence of realized profit.

### Rule-based paper trader

The NBA injury and NYC forecast trials run in separate one-contract paper workers. Read their forward ledgers with `.venv/bin/python -m paper.candidate_trials injury report` and `.venv/bin/python -m paper.candidate_trials forecast report`. Each worker uses `run` to start or resume. [December 5 enrollment, review dates and existing-rule audit](research/2026-12-05-paper-and-rules.md)

`paper/` runs the rules that came out of the [fourth research round](research/parallel-round4.md)
and the follow-up studies in `research/dip_*.py`, `research/favourite_gap.py` and
`research/edge_reality.py`. Without `--live` it uses public Kalshi reads only and cannot
place an order.

| Rule | What it does | Real orders with `--live` |
| --- | --- | --- |
| Tennis dip | Favourite at 90¢+ before play; an 80¢ bid from the first live pass, resting on the underdog's market | First-round qualifying only, on every tour |
| Tennis dip variants | The same with the bid 10¢ below the pre-match price, at 65¢, and at 85¢ in first-round qualifying | No |
| Tennis dip, 85–90¢ | First-round qualifying favourite at 85–90¢ before play: the 80¢ bid | No |
| Tennis dip, 80–90¢ | First-round qualifying favourite at 80–90¢ before play: bids 10¢ and 20¢ below the pre-match price | Yes, trial budget |
| Women's college dip, 80–90¢ | Women's college favourite at 80–90¢ before play: a bid 15¢ below the pre-match price | Yes, trial budget |
| Tennis pre-match | Buy a qualifying-round favourite at 90¢+ at the ask before play | No |
| Tennis set-two favorite | At 0–0 in set two, buy the market favorite when the first-set loser had more break-point opportunities than the winner. The control buys the favorite when the loser had equal or fewer. | Paper only, one match-winner YES per match |
| NBA late favourite | With a fourth-quarter or overtime lead of 6+ and an ask of 97–99¢, buy at the ask or rest a paper bid 1¢ below for three minutes | Only the taker order can go live with `nba_take` |
| NBA timeout leader | Buy the team ahead by 1–3 points at the first qualifying fourth-quarter timeout. The control buys the leader at the first qualifying ordinary play. | Paper only, one YES contract per rule per game |
| NHL two-goal comeback | After a team erases a two-goal deficit to tie in regulation, buy its YES contract at the first subsequent sized ask within 30 seconds | One immediate-or-cancel contract per game with `nhl_two_goal_comeback`, under the shared trial cap. [Recording and comparison](research/edge_forward/nhl_equalizers.md) |
| NFL and college football trailing team | In the fourth quarter, buy the team down 1–8 points once it has zero timeouts and the leader has 1–3 | Paper only, one YES contract per game |
| College basketball dip | The three tennis dip bids on men's college games | The 80¢ bid and the opt-in 65¢ and 60¢ trials. |
| Women's college basketball dip | The same three bids on women's college games | The 80¢ bid only |
| NBA and college volleyball dips | The same three bids on NBA pre-game favourites and women's college volleyball | No |
| Men's college basketball underdog | In the ten minutes before tip, buy the 35–50¢ underdog at the cheaper available ask across the two team books | Paper only in the running trader. Live entry requires explicit selection of `cbb_underdog`. |
| Men's college road underdog | Ten minutes before tip on a non-neutral court, check both team books for a 25–34¢ road underdog and confirm one minute later | Paper only, one contract |
| Ladder and just-in-time rows | For every dip family: bids at 75¢, 70¢ and 60¢, and the 80¢ bid placed only once the ask falls to 88¢. `report` also shows the 80¢ bid's return at 300 contracts with fills limited to the first 20 minutes | Men's college `cbb_dip_deep` (65¢) and `cbb_dip_60` share the trial cap. With both selected, the trader tries 65¢ first. A game can fill one of these bids. Just-in-time bids are eligible in men's college basketball and first-round qualifying tennis. |
| Nightly basket | Buy every 90¢+ basketball favourite at the ask within ten minutes of the start | No |

Main-draw matches, ATP main tour, WTA Challenger and NBA leads under 6 are simulated and
reported as separate rows.

With `--live`, real orders go to the production account through `paper/broker.py`. New
live orders stop when unsettled exposure would pass `--max-exposure`, when settled losses
reach `--max-loss`, or while a file named `STOP` exists in `data/paper/`. Resting orders
already on the exchange stay there until the match ends or they are cancelled by hand.

```sh
.venv/bin/python -m paper.trader run --hours 24    # simulated; one pass every 20 seconds
.venv/bin/python -m paper.trader run --hours 336 --live --contracts 3 --max-exposure 60 --max-loss 30
.venv/bin/python -m paper.trader report
```

- A resting bid counts as filled only when a trade prints below it; a taker buy is limited
  to the size displayed at the ask. Positions are held to the exchange settlement value.
- State and a journal are kept in `data/paper/`, so a restart resumes. A match that starts
  while the trader is not running is skipped, because its pre-match price was not observed.
- Each runner locks its own ledger at startup. The sports and mentions runners can share the
  state folder, and reports can read their snapshots while trading continues.
- With Kalshi credentials in `.env`, the trader also follows the markets waiting on a
  just-in-time bid over Kalshi's WebSocket price stream (`paper/stream.py`) and acts within
  about a second. If the stream drops, the pass-by-pass polling does the same job more
  slowly; `--no-stream` turns the stream off. `report` shows which of the two fired.
- `paper/mentions.py` is a separate program for "mention" markets (will the speaker say X?).
  It rests a simulated NO bid one cent inside the spread on markets whose event is dated
  today or tomorrow, with the same bid on the YES side as a control, and reports both:
  `.venv/bin/python -m paper.mentions run --hours 336` and `... report`. With `--live` the
  NO bid is also a real post-only order when the market is not a sports broadcast and YES is
  priced 20–80¢, for at most five words per event (`--contracts 3 --max-exposure 25
  --max-loss 15` by default). The `STOP` file stops it too.
  It places the same pair on Netflix chart and reality TV markets (`wide_no`,
  `wide_mirror`); the NO bid is real under the same limits, the mirror never is.
  The December 6 service selects `--live-rules mention_no --contracts 1` for
  regular non-sports mentions. Sports-tagged and unclassified series stay on paper.
- The paper earnings trial tracks the side that won on the same phrase at the issuer's previous call.
  Five consecutive S&P 500 closes below their respective 200-session averages pause new entries.
  Five above resume them. Missing or stale index data skips the entry. The report tracks the
  skipped signals separately and deducts 1¢ per simulated fill from the trial and its controls.
  Review after 30 completed calls. Compare net profit per eligible word with always bidding YES
  and always bidding NO on those same words, counting an unfilled bid as zero. Check the result
  by call so that one issuer with many words cannot obscure a loss elsewhere.
- The earnings vocabulary worker runs a separate one-contract paper trial. At 20:00 UTC on the
  day before a call, it compares the market-implied count for at least four matched phrases with
  the number said last call. A gap of at least +1.5 and a clear S&P 500 guard select NO on the
  highest-priced previously absent phrase. At 21:00 UTC it checks the fixed bid and a randomly
  selected same-call repeat control against fresh books, allowing five minutes for receipt.
  Both expire at midnight UTC or earlier market close. The trial scores the first 30 qualifying
  calls including misses, charges 1¢ per fill, and stops after settlement. Run
  `.venv/bin/python -m paper.vocabulary run` to start or resume and
  `.venv/bin/python -m paper.vocabulary report` to read the results.
- The gasoline momentum worker scans tomorrow's national gas-price strikes every 15 minutes from
  1 to 3 p.m. Eastern. Its first qualifying 5¢ move over 30 minutes uses the day's one paper
  contract. It checks live depth and credits a fill only when a subsequent ordinary buy trades
  at or below the limit. The ledger tracks misses, coverage gaps, fees, a 2¢ cost stress and a
  favorite control. Review after 30 settled momentum fills. Start or resume with
  `.venv/bin/python -m paper.gasoline run`. Read the ledger with `.venv/bin/python -m paper.gasoline report`.
- Start or resume the road-underdog worker with `.venv/bin/python -m paper.road_underdog run`.
  It records both sized books at each check, freezes the cheapest eligible route before observing trades,
  and credits a paper fill only when a subsequent one-contract buyer on that route supports the price.
  The report compares realized paper P&L after fees with buying every confirmed displayed ask.
  Read it with `.venv/bin/python -m paper.road_underdog report` or the main trader report.
- The tennis set-two paper trial enrolls newly starting matches. At the first recorded set transition it
  uses the next quote within 30 seconds and takes the higher midpoint of two usable player books.
  Its primary fill estimate requires one contract of public YES buys at the ask or cheaper in the next
  15 seconds. It holds to settlement, deducts the dated taker fee, and reports the two groups separately.
  Start or resume with `.venv/bin/python -m paper.tennis_set_two run` and inspect forward results with
  `.venv/bin/python -m paper.tennis_set_two report`. [Backtest](research/results/2026-12-09-tennis-fact-backtest/report.md)
- The NBA timeout worker enrolls newly starting games. Both arms use the first subsequent quote within
  30 seconds. A paper fill requires a sized ask and at least one contract of public YES buys at that
  price or cheaper in the next 15 seconds. Each arm holds to official settlement and deducts the
  applicable taker fee. Start or resume with `.venv/bin/python -m paper.nba_timeout run` and inspect
  signals, misses, fills and paired results with `.venv/bin/python -m paper.nba_timeout report`.
  [Backtest and ordinary-play comparison](research/results/2026-12-09-three-signal-backtest/report.md)
- The trailing-football paper worker enrolls games scheduled to start after activation. It records the
  first qualifying score and timeout count, then checks the first quote received after that signal.
  A simulated entry requires a quote within 30 seconds, a positive bid below the ask, an ask below
  $1 and displayed size for one contract. The worker records misses and tracks the leader's YES
  contract independently for a same-game comparison. It holds entries to exchange settlement and
  deducts an estimated standard taker fee. Start or resume with `.venv/bin/python -m paper.trailing_football run`
  and read the forward ledger with `.venv/bin/python -m paper.trailing_football report`.
- Trial rules are unproven rules trading real money at the smallest size. They have their own
  cap (`--max-trial-exposure 20`), so they cannot use the cash of the proven rules. If the men's
  college underdog is explicitly selected for live trading, its separate cap is `--max-underdog-exposure`.
- The first real fill, including a partial fill, takes the game's entire slot across sports rules.
  A higher-priority bid can replace an unfilled order once the exchange confirms it closed empty.
  An unconfirmed submission reserves its stake while the trader looks it up. The optional
  `--max-game-exposure DOLLARS` caps entry principal before fees and rounds the size down to whole contracts.
- `--contracts` sets the base live order size. `--size cbb=30 --size wcbb=10 --size tennis=60`
  sets the size for each proven family. The men's college 65¢ and 60¢ dips and the NHL comeback are each capped at one contract per game.
  An exact rule override such as `--size wcbb_low_rel15=4` applies to that rule alone.
- `report` also shows the weekly pre-game gap of every 90¢+ favourite the trader priced (the
  mispricing the dip rules depend on) and how many contracts sat ahead of each real bid.
- `research/live_games.py --every 15 --hours 336` records Kalshi's live scores beside both
  markets' quotes, from 45 minutes before each start, for later score-aware analysis.

---

## Setup

### Requirements

- Python 3.12+
- On macOS, XGBoost and LightGBM require `brew install libomp`.
- `requirements.lock` pins the dependencies verified on Python 3.12 / Apple Silicon.

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.lock
uv pip install --python .venv/bin/python --no-deps -e .
source .venv/bin/activate
```

Without `uv`, use `python3.12 -m venv .venv`, activate it, then run
`python -m pip install -r requirements.lock` and `python -m pip install --no-deps -e .`.

### Environment variables

For a new checkout, copy `.env.example` to `.env` (preserve an existing `.env`)
and run `chmod 600 .env`. Fill in the values locally; do not paste secrets in chat.
Store the private key under the Git-ignored `secrets/` directory and restrict the
key's permissions with `chmod 600 secrets/kalshi-private.pem`.

```bash
# Required for live score feed
API_TENNIS_KEY=your_api_tennis_key

# Required only for live trading (--live --prod)
# Not used in paper mode
KALSHI_API_KEY=your_kalshi_uuid
KALSHI_PRIVATE_KEY_PATH=secrets/kalshi-private.pem

# Evaluation limits from .env.example (code defaults are larger)
MIN_EDGE_PCT=0.05
MIN_CONFIDENCE=0.60
MIN_POINTS_OBSERVED=10
MAX_CONTRACTS_PER_MATCH=5
MAX_TOTAL_EXPOSURE=25
MAX_CONTRACTS_PER_SIGNAL=1
WEB_PORT=8765
```

RSA and Ed25519 PEM keys are supported. API key IDs and private keys must belong
to the same environment; demo execution uses `DEMO_KALSHI_API_KEY` and
`DEMO_KALSHI_PRIVATE_KEY_PATH`. See [Kalshi's key documentation](https://docs.kalshi.com/getting_started/api_keys).

The project-root `.env` loads regardless of the working directory. Existing shell
environment variables take precedence. Relative data/key paths resolve from the
project root. The bot creates its SQLite database on first run. The example
uses `data/paper-trading.db` for paper trades. Local databases are ignored by Git.
The portal can persist threshold overrides in its database, which take precedence
on restart.

Run the read-only checks before starting:

```bash
python scripts/check_env.py
python scripts/check_env.py --online
# Optional: verify production credentials with a GET balance request; no orders
python scripts/check_env.py --online --kalshi-env prod
python -m pytest -q
```

The checker hides key values and balances, returns a nonzero exit code for missing
requirements, and checks installed model libraries. `--online` tests Kalshi public
market data and API-Tennis REST access; WebSocket subscription coverage must still
be verified during paper evaluation.

### Historical research data

The bare `python scripts/download_data.py` command uses the legacy GitHub
repositories, which returned 404. To reproduce the small research run in this
checkout, use the configured API-Tennis subscription from the project root.
The downloader caches each UTC day and resumes from existing files. Use
`--update` to refresh a date range. [API-Tennis fixture documentation](https://api-tennis.com/documentation)

```bash
source .venv/bin/activate
python scripts/download_data.py --source api-tennis --start 2025-06-30 --end 2025-07-05
python scripts/build_features.py --fixtures-dir data/raw/api_tennis --train-before 2025-07-02 --test-from 2025-07-04 --out-dir data/processed/wimbledon-smoke --artifacts-dir data/artifacts/wimbledon-smoke
python scripts/train.py --processed-dir data/processed/wimbledon-smoke --artifacts-dir data/artifacts/wimbledon-smoke
python scripts/backtest.py --test-data data/processed/wimbledon-smoke/features_test.parquet --artifacts-dir data/artifacts/wimbledon-smoke --plots-dir data/processed/wimbledon-smoke/evaluation --latency-samples 8
```

The importer includes finished ATP singles matches with consistent point, game,
set and match scores. It reports exclusions. Missing player history falls back
to tour averages. For unfamiliar tournaments without surface information the
surface features remain unknown. API-Tennis player IDs belong to a different
namespace from ATP IDs. Newly trained artifacts identify their source so the tracker can use provider keys directly. Older artifacts use the ATP name resolver.
Use a longer history and a new, untouched test period for strategy selection.

### Native model research run

The November 2026 native-model experiment uses complete ATP singles fixtures from
July 1 to October 15. Training ends August 31, validation ends September 20,
and the chronological test starts September 22. Set `ARTIFACTS_DIR=data/artifacts/native-atp`
in the shell to select this model for a local paper run or an environment check.

```sh
python scripts/download_data.py --source api-tennis --start 2026-07-01 --end 2026-10-15 --fixtures-dir data/raw/native-atp
python scripts/build_features.py --fixtures-dir data/raw/native-atp --train-before 2026-09-01 --test-from 2026-09-22 --out-dir data/processed/native-atp --artifacts-dir data/artifacts/native-atp
python scripts/train.py --processed-dir data/processed/native-atp --artifacts-dir data/artifacts/native-atp
python scripts/backtest.py --test-data data/processed/native-atp/features_test.parquet --artifacts-dir data/artifacts/native-atp --plots-dir data/processed/native-atp/evaluation --latency-samples 40
python research/model_market_audit.py --artifacts-dir data/artifacts/native-atp --out-dir data/processed/native-atp/market-audit
python research/native_replay.py data/raw/first-break-challenger/*.jsonl
```

The market audit uses the previously cached ATP cohort. The tape replay runs
the native feed, tracker and prediction engine in receipt order and passes their
YES-oriented predictions and sized quotes into the fee-and-fill replay. Each
recording starts a separate cash ledger. `--settle` retrieves published payouts
for forecasted markets. Full native payloads are present in new recordings.
Older enriched Challenger tapes support first-set snapshots with complete point
logs. An empty or unpriced book, a recording gap or an incomplete score history
limits coverage.

### Trading replay

```bash
python scripts/replay_trades.py tests/fixtures/replay.jsonl --fee 0.02
```

The example is a deterministic accounting fixture. Supply JSON Lines sorted by
local receipt time (`ts_ms` in milliseconds). Each event has a Kalshi `ticker`.

| Event kind | Fields |
| --- | --- |
| `quote` | `yes_bid`, `yes_ask` in whole cents, with executable `bid_size`, `ask_size` in whole contracts. A size of zero marks an unavailable side. |
| `prediction` | `model_prob` for YES on this ticker, `confidence`, `points_observed`, computed using only information received by this timestamp. |
| `settlement` | `yes_cents`, the published YES payout per contract. NO pays its complement. |

A prediction reads the last fresh quote. The first eligible later quote after
`--latency-ms` supplies the simulated execution price and size. Orders expire
after `--max-age-ms`. Each ticker can have one pending order. Fills use the
available cash, visible depth, and limit price. This approximation omits queue
position and liquidity changes between observations. The report shows settled
profit, fees, return on settled cost, drawdown at settlements and open cost.

Use `--fee` for a flat cost scenario or `--taker-multiplier` for general quadratic
taker pricing. Choose `--fee-precision 0.0001` or `0.01` for the applicable period
and account. The multiplier and precision must apply throughout the replay.
The signal uses a single-contract fee estimate and the ledger rounds the fee
once per simulated fill. [Kalshi fee schedule](https://kalshi.com/fee-schedule)

### Training

```bash
python scripts/build_features.py   # build parquet feature files
python scripts/train.py            # train GBDT + calibrator
python scripts/audit_model.py      # check for leakage / overfitting
python scripts/backtest.py         # evaluate on held-out test set
python scripts/tune_updater.py     # grid search BayesianUpdater params
```

Artifacts are saved to `data/artifacts/`: `gbdt_model.pkl`, `calibrator.pkl`, `player_elo.parquet`, `player_stats.parquet`, `h2h.parquet`.

---

## Running the bot

```bash
# Paper trading (default) — real prices, simulated fills
python bot.py

```

Web portal starts automatically at **http://127.0.0.1:8765**.

### Live trading readiness

The existing `--live` / `--prod` flags remain available, but this version is not
ready for unattended real-money execution:

- `KalshiClient.place_order()` still uses the removed `/portfolio/orders` write
  endpoint. Migrate to [Create Order V2](https://docs.kalshi.com/api-reference/orders/create-order-v2)
  and validate its request/response handling in demo.
- The execution path counts an accepted order as a complete fill. It must track
  actual fills, partial fills, outstanding orders, and reconciliation after restarts.
- Stop-loss and force-exit controls currently block new entries; they do not
  liquidate existing positions. The configured stop-loss is not a guaranteed loss cap.
- The six-day research sample covers one tournament. Evaluate with realistic
  fees, fresh executable quotes, and settlement accounting before choosing a live budget.

---

## Project structure

```
bot.py                      Main entry point
config.py                   All env-var configuration

tennis/
    model.py                XGBoost point-win GBDT
    updater.py              Beta-Binomial Bayesian updater
    markov.py               Point→game→set→match Markov chain
    calibration.py          Isotonic regression calibrator
    engine.py               PredictionEngine (ties it all together)
    features.py             Feature engineering
    elo.py                  Surface-specific ELO tracker
    types.py                MatchState, PredictionResult dataclasses

integration/
    kalshi_client.py        KalshiClient, HybridKalshiClient
    preflight.py            Local startup validation
    market_finder.py        Resolves live matches to Kalshi market tickers
    tennis_feed.py          API-Tennis WebSocket + REST fallback
    match_tracker.py        Per-match session management
    edge.py                 Edge computation + quarter-Kelly sizing
    risk.py                 Exposure tracking and caps
    player_resolver.py      Player name → ATP ID resolution

web/
    app.py                  FastAPI portal + WebSocket hub
    db.py                   SQLite persistence (trades, signals, match state)
    guard.py                Stop-loss, profit target, force-exit logic
    state.py                Runtime-adjustable thresholds

scripts/
    check_env.py            Read-only dependency, artifact, and connection checks
    build_features.py       Feature dataset construction
    train.py                Model training
    backtest.py             Held-out test evaluation
    audit_model.py          Leakage and overfitting audit
    tune_updater.py         BayesianUpdater hyperparameter search
```

---

## Kalshi SSD backups and backtests

The Mac keeps recording locally. A user LaunchAgent snapshots the data and research to the
paired external SSD at 3:15 a.m. local time, at login, and on volume mounts. It checks the
volume UUID before writing. Disconnecting the SSD skips scheduled backups until it returns.
Restic compresses the data and reuses matching chunks across snapshots, including matching
chunks in growing recordings. Each snapshot remains individually readable.

From the project root, list snapshots or run an extra backup with:

```sh
python3 scripts/ssd_backup.py snapshots --compact
python3 scripts/ssd_backup.py backup
```

Stream the archived game ledger into the existing offline NBA/NHL replay. This reads one file
from the SSD and needs no working copy. Substitute a snapshot ID for `latest` to pin a run.

```sh
set -o pipefail
python3 scripts/ssd_backup.py dump latest /research/results/2026-12-01-game-edges.jsonl |
  .venv/bin/python research/game_edges.py report --ledger /dev/stdin
```

For a backtest that opens several files, restore just its inputs to a scratch directory.
This example extracts the archived research code, ledgers and imports, then runs the report
with the project's installed dependencies.

```sh
work=$(mktemp -d)
python3 scripts/ssd_backup.py restore latest --target "$work" --verify \
  --include /research --include /paper --include /config.py
.venv/bin/python "$work/research/game_edges.py" report
```

The snapshots cover raw and processed data, paper and live ledgers, model artifacts,
research results, source code and dependency lists. Root-level SQLite databases in `data/`
use SQLite's backup API and appear under `/data/.backup-sqlite/` in the archive.
Use closed recording days for complete sessions. The current day includes data written by
the time the backup read each file. Credentials, the virtual environment and runtime logs
are excluded.

Anyone with the SSD can read the backups using Restic. On another Mac, install Restic
with `brew install restic`, connect the drive, and list the snapshots without a password:

```sh
restic --repo "/Volumes/Extreme Pro/KalshiBackup" --insecure-no-password snapshots --compact
```

To reinstall the scheduled job, run `python3 scripts/ssd_backup.py install "/Volumes/Extreme Pro"`.
Backup logs are under `~/Library/Logs/KalshiBackup/`.

## Key design decisions

**Production prices for paper mode.** `KalshiClient` reads public production prices
without credentials while `TradingBot` simulates fills locally. Separate demo
credentials are needed for demo execution.

**No GBDT/updater blending.** An earlier design blended the GBDT estimate and the Bayesian posterior at 20 points. This was removed — the updater already handles the prior-to-data transition cleanly through its Beta-Binomial parameterisation.

**In-play calibration.** The first validation dates select the GBDT stopping point. The later dates fit an odds slope to opening and every tenth pre-point match state. Each match has the same total weight. Player-swap symmetry and a weak penalty towards identity preserve sensible behavior between observed scores. The backtest reports raw, calibrated and score-only errors on later matches.

**Server identity.** Main-tour point histories encode game, set, and tiebreak service boundaries. The feature builder preserves those boundaries and computes each row from the score before its target point.

---

## Academic references

| Paper | Relevance |
|-------|-----------|
| Newton & Keller (2005) — *Probability of winning at tennis I* | Foundation of the Markov chain in `markov.py` |
| Klaassen & Magnus (2001) — *On the Independence and Identical Distribution of Points in Tennis* | Points are not iid; server advantage varies with score pressure |
| Ingram (2019) — *A point-based Bayesian hierarchical model to predict the outcome of tennis matches* | Validates the Beta-Binomial conjugate approach in `updater.py` |
| Sipko & Knottenbelt (2015) — *Machine Learning for Prediction of Professional Tennis Matches* | GBDT approach and feature selection |
