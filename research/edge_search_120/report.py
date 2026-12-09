"""Publish the registered results and the separately labeled execution diagnostics."""

import csv
from statistics import median

from research.edge_search_120.c_public import load
from research.edge_search_120.ranking import OUT, rank_rows


def num(x, places=2):
    if x is None:
        return "—"
    return f"{x:+.{places}f}" if x else f"{0:.{places}f}"


def interval(pair):
    if pair is None:
        return "—"
    return "[" + ", ".join(num(v) for v in pair) + "]"


def table():
    lines = [
        "| Rank and rule | Net ¢/eligible event | Change ¢/known pair | 99.375% date interval on pairs, net / change | Eligible / complete pairs | Fills / 30-day pace | Return | 1¢ worse / remove best, ¢/eligible |",
        "|---|---:|---:|---|---:|---:|---:|---:|",
    ]
    for i, r in enumerate(rank_rows(), 1):
        label = r["name"] + (" (retrospective)" if not r["source_valid"] else "")
        values = [
            f"{i}. {label}",
            num(r["net_per_eligible"]),
            num(r["paired_improvement"]),
            interval(r["net_ci"]) + " / " + interval(r["paired_ci"]),
            f"{r['events']} / {r['paired_events']}",
            f"{r['fills']} / {r['monthly_rate']:.2f}",
            num(r["return_pct"]) + "%" if r["return_pct"] is not None else "—",
            num(r.get("worse_net_per_eligible"))
            + " / "
            + num(r.get("removed_best_net_per_eligible")),
        ]
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def main():
    index = load(OUT / "coverage.json")
    depth = load(OUT / "depth_calibration/metrics.json")
    dc = depth["at_top"]
    soccer = load(OUT / "a_calibration/read_only_calibration.json")
    nba = load(OUT / "f_live_points/metrics.json")
    nba_cost = nba["selected_games"]
    a_lag = [r["arrival_lag_s"] for r in soccer]
    with (OUT / "live_depth/observations.csv").open() as f:
        later_crypto = list(csv.DictReader(f))
    with (OUT / "original_extension/all_mention_events.csv").open(newline="") as f:
        mentions = list(csv.DictReader(f))
    assert all(r["candidate_net"] != "" for r in mentions)
    mention_average = sum(float(r["candidate_net"]) for r in mentions) / len(mentions)
    closeout_path = OUT / "original_closeout/closing-summary.json"
    if not closeout_path.is_file():
        closeout_path = OUT / "original_closeout/summary.json"
    closeout_note = ""
    if closeout_path.exists():
        end = load(closeout_path)
        closeout_note = (
            f" At {end['observed_at_utc'][11:16]} UTC a further check found "
            f"{end['additional_timed_nba_decisions']} additional pregame NBA decisions, "
            f"{end['regular_mention_placements_since_0112']} new regular mention placements since 01:12 UTC, "
            f"and {end['public_grade_observed_by_cutoff']} newly observed grades among {end['target_terms']} pending terms."
        )
    md = f"""# Two-hour Kalshi edge search

**None of the eight registered rules earned a one-contract paper test.** The largest observed paired gain was +2.75¢ per event for the ETH response to BTC. Its only supported purchase lost 32.50¢. The execution audit found a systematic timing error in the college sample. Among 235 actual college IOC fills, the same-price public tape covered the filled quantity in every case at submission, while the later 15-second filter recognized only 32.

## Ranked decisions

The eight additional tests used two-sided 99.375% date-clustered intervals, allocating a 5% familywise error rate across eight. A paper test required positive lower bounds for both net and paired improvement, 30 paired events on at least ten dates, 16 supported fills, the development-planned sample for a 1¢ effect, and positive results under the registered stresses. The original two-test study used its own 97.5% intervals. The later feasibility diagnostics are exploratory.

The net column uses every decision-eligible event when candidate P&L is identified for the full denominator. The paired column uses events with known comparison returns. Intervals use complete pairs. The stress column uses the full eligible candidate denominator when identified. Empty entries mean the result is unidentifiable or no cost was deployed. The fill pace uses 30.44 days and includes partial calendar months. Each frozen rule receives a **drop** decision. Ranking uses paired improvement within the source-verified group, followed by entries missing a comparison. The closing-bookmaker rule appears last because the predecision publication timestamp is missing.

{table()}

The EPL candidate and control held the same contract on all 40 later eligible games. Its single common fill earned 7.48¢. The BTC threshold candidate skipped all 274 eligible opportunities and gained relative to a losing control on 247 known pairs. In D1, both eligible candidate skips have known zero net and neither control can be priced. For D2 the only candidate purchase lost 21.12¢. Its average across all 50 eligible fixtures is −0.42¢ and its average across 44 complete pairs is −0.48¢. The weather rules had zero supported fills with no matched controls. [Table with calendar counts, missing-outcome bounds and power](ranked.csv) · [Event ledger](events.csv) · [Coverage by series, date and split](coverage.json)

## Evidence behind the decisions

- **Cross-product soccer.** The default route and alternative had to agree on the event and settlement language, and the alternative had to save at least 1¢ in the same fresh minute. Neither routing rule switched on any of 290 eligible development and later fixtures. One historical interrupted La Liga match actually paid 71¢ versus 72¢ on the two synthetically equivalent positions. Thirty later-style EPL or La Liga fixtures would take roughly 14 or 18 days at the observed rates. Neither cohort provides a rate for collecting switched fills or dispersion for a 1¢ routing benefit. [Soccer routing study](a_inventory/report.md)
- **Observed high and low temperatures.** The later cohort had 80 verified high-temperature opportunities over 14 dates and six low-temperature opportunities over five dates. None had a fresh, two-sided quote at both the decision and arrival. In a separate development check the relevant boundary was already public a median 158 minutes earlier in 142 cases. Across all 142 earlier windows the 19 observed post-arrival trades were YES purchases at 1¢. At the observed later rate, 30 new source-backed opportunities would take about six days for afternoon highs or 70 days for dawn lows. The paper gate also requires ten distinct dates. The missing evidence is a direct purchasable NO offer and a matched control after the first authenticated observation. The observed fill count provides no finite collection-time estimate. [Weather study](b_weather/report.md) · [Earlier receipts](b_early_development/method.md)
- **Crypto.** The BTC upper and lower settlement bounds held in all 376 later settlement triads. Its best fee-inclusive decision discount was −0.66¢ against a required +3¢. Across development and later cohorts, there were no selections in 637 eligible comparisons. The BTC-to-ETH rule had three later signals. Two moved outside the entry cap during the minute of latency and the third lost its full cost. On all eleven development and later signals, the one-minute move in the direction of the position averaged +0.77¢. An immediate purchase and sale at the quoted prices one minute apart would have lost 3.48¢ on average after both fees, before checking displayed size. [BTC results](c1/summary.json) · [ETH results](c2/summary.json) · [Signal-by-signal price changes](c_markout/report.md)
- **Soccer draws.** Against the development pace, reaching 80% power for a 1¢ paired improvement would require roughly 545 schedule-verified pregame events (2,006 days) or 6,457 bookmaker events (3,283 days), before league breaks. The corresponding estimates for the two crypto rules were 6,943 hourly opportunities (469 days) and 14,271 (2,111 days). These are estimates from sparse development returns. At the observed later rate, the ETH rule would need about 240 more days just to add the other 15 candidate fills. The missing observations are executable, dated pairs at the frozen clocks. An independently archived, predecision closing-odds feed and actual kickoff receipt are also required for the bookmaker rule. [Soccer draw study](d_soccer/report.md) · [Pregame and bookmaker plan](d_soccer/development_power.json) · [BTC plan](c1/dev_power_plan.json) · [ETH plan](c2/dev_power_plan.json)

Holding the observed decision and arrival prices fixed, even giving the market any displayed quantity from zero to one contract cannot produce a positive later candidate return for either crypto rule or either draw rule. The only in-cap selected ETH and closing-bookmaker contracts both settled at zero. The two routing rules submitted the same contract as their controls, so better information about displayed size cannot change their paired result. Missing decision prices, including weather prices, remain unidentified. [Displayed-size sensitivity](depth_sensitivity.json)

## What the orders and books establish

The 235 accepted, settled college IOC orders cover 14 dates and 700 contracts. For 231, exactly one public print during the submission window matched both paid price and filled quantity. Each remaining order had multiple same-price prints whose quantities summed to the actual fill. Public trade messages omit the account order ID. The later cap-and-volume check recognized 32 and missed 203. In actual one-contract equivalents the full sample earned +0.65¢ per submitted order and +1.43% on deployed cost. Keeping only late-confirmed fills gives +0.35¢ per submitted order and +5.75% on the selected cost. The exploratory 95% date interval for the difference per submitted order was −4.59¢ to +3.83¢. Conditioning on the later print changed both the deployed capital and the apparent return. This accepted-fill sample cannot establish how often unfilled IOC attempts generate false positives. [Submission matches](execution_audit/submission_matches.csv) · [Economic attribution](execution_audit/economic_effect.json)

The women's 15¢ good-till-canceled benchmark provides a different execution check with actual unfilled orders. Its 38 signals included 24 accepted and 14 rejected. Across 19 with recoverable acknowledgment times, a strict opposite-aggressor print through the resting limit before market close correctly classified all ten fills and nine unfilled orders. A loop-clock sensitivity correctly classified the other two fills and three unfilled orders. In four of the ten timed fills the first through-print occurred **after the bot had already observed its fill**, by up to 61 minutes. Thus the by-close classification was accurate while the estimated fill time could be materially late. [Resting-order audit](wcbb_execution/report.md)

Direct books measured substantially different regimes. In {depth["status"].get("comparable", 0)} comparable one-minute ETH observations across {depth["quarter_hours"]} quarter-hour markets, the archive proxy and displayed one-lot agreed available {dc["direct_1_proxy_1"]} times and agreed unavailable {dc["direct_0_proxy_0"]} times. It missed {dc["direct_1_proxy_0"]} displayed lots and indicated availability {dc["direct_0_proxy_1"]} times when the direct ask failed the cap or size check. A hypothetical post-only NO bid would already have crossed the direct ask in {depth["postonly_crossed_total"]} comparable ETH minutes. A later strict through-print appeared in {depth["would_cross_on_submit_and_later_printed_through"]} of those windows. A later print cannot establish that a post-only submission was accepted. Across {len({r["ticker"] for r in soccer})} additional soccer fixtures sampled repeatedly, direct books showed a capped one-lot on {sum(r["direct_supported"] for r in soccer)}/{len(soccer)} quotes. The historical joint proxy supported {sum(r["archive_joint_proxy"] for r in soccer)}. Median soccer arrival receipt was +{median(a_lag):.2f}s after its reference minute (range +{min(a_lag):.2f} to +{max(a_lag):.2f}s). Samples from one evening share markets. Displayed size is distinct from an order acknowledgment. [ETH minute ledger](depth_calibration/matched_minutes.csv) · [Soccer book receipts](a_calibration/read_only_calibration.json) · [Independent October crypto books](c_calibration/crosscheck.json)

On {len(later_crypto)} later scheduled crypto decisions, using the directly received bid and ask with the frozen freshness requirement produced {sum(r.get("direct_trigger") == "True" for r in later_crypto)} candidate selections. Applying the same signals to the corresponding archive candles produced {sum(r.get("archive_trigger") == "True" for r in later_crypto)}. The receipt ledger distinguishes a price-based filter rejection from an unavailable minute. [Later scheduled crypto decisions](live_depth/observations.csv)

## Where the mention spread went

Across the 122 terms in the original 27 completed events, 108 terms had supported fills on both sides. Those pairs captured 409¢. Seven NO-only positions lost 260¢ and seven YES-only positions lost 286¢, giving −137¢ net on 10,937¢ of gross entry cost. The combined result was −5.07¢ per completed event and −1.25% on entry cost. Its descriptive 95% interval across eight event dates was −16.29¢ to +5.26¢ per event. The median time between the two supporting fills was 12.78 hours. Eight pairs locked zero gross spread. Their complementary prices would require verifying self-trade prevention and acceptance if both orders were sent from one account. [Full spread and inventory attribution](mention_spread_audit/report.md) · [Allocated trade IDs](mention_spread_audit/supporting-print-allocations.csv)

The paper ledger credited one full 23¢ Ulta “RARE” NO contract with a 77¢ gain. Two through-prints totaled only 0.62 contracts by close. Correcting this one term explains the entire difference between +411¢ on legacy NO and +334¢ under the strict replay. A screen of all 810 pinned regular non-sports NO and mirror orders found a second completed credit outside the cap, Urban Outfitters “BACK” YES (+42¢), with no qualifying opposite-aggressor through volume. Those two settled credits totaled 119¢. The screen examined orders whose recorded cumulative through-volume was under one contract. The simulator records a fill at the first through-print and credits one contract at settlement. Exchange-acknowledged fills use a separate quantity ledger. [Mention order accounting](../../../paper/mentions.py) · [Public-print helper](../../../paper/rules.py)

Independently, 50 of 122 terms had a fresh two-sided quote at the first complete minute at least 60 seconds after the first public fill indicator. An immediate exit at the acquired side’s bid averaged −6.89¢ after fees on those quotes, and all 122 subsequent 15-second tapes were empty. Actual one-sided inventory duration and exit liquidity require contemporaneous depth and both order acknowledgments. [Quantity audit](mention_spread_audit/quantity-flags.csv) · [Fixed exit checkpoints](mention_spread_audit/exit-checkpoints.csv)

A separate extract captured 32 acknowledged one-contract NO orders across seven pending events. In the 02:08:34 UTC state extract, 14 were fully executed, one was partially filled for 0.35 contracts and 17 were unfilled. The strict proxy recognized ten of the 14 full orders by the public tape cutoff and eight by the latest logged full-fill detection. Allowing a touch identified 13 by the tape cutoff. The recorded cost of 14.35 contracts was 759.55¢ with zero fees. All 32 failed the original pre-placement flow filter. These are execution checks on the unfiltered control. [Current order validation](mention_live_execution/report.md)

## Additional leads

- **California gasoline.** Independently timestamped AAA state prices picked the winning change category on all 24 source-backed dates out of 27. The market was already closed at decision or arrival on 23. The remaining case, November 26, had no fresh quote or subsequent eligible trade. Fourteen dates had enough retrospective volume for a cheap winning one-lot at some time after the nominal update. On all 12 with a verified publication clock, the final such window had already passed before the source receipt. A read-only preflight on December 7 local time found zero open daily-change markets, and all three AAA source pages returned HTTP 403 to the collector. The observation needed is a refreshed official state-price vector with evidence of the prior day's first price, paired with one-contract displayed size at decision and arrival. Thirty daily listings require at least 30 days once listings and source access are available. A date without a listing is not an observation. [Receipt study](e_gas/receipt_evidence.md) · [Economic replay](e_gas/metrics.json) · [Timing limits](e_gas/timing_bound.json) · [Listing and source preflight](e_gas_forward/preflight.md)
- **NBA player scoring during games.** The first listed crossing in each of 101 historical games selected a contract that eventually paid 100¢. Sixty-two contracts closed by modeled arrival, 20 open games had complete quotes outside the cap, and 19 lacked a required quote. No arrival window had a corroborating print. An official play-by-play check found one falsely attributed scorer, despite the selected contract ultimately winning. In the 100 corroborated cases, the player had reached the actual contract strike a median 20 minutes before the play that cleared the rule’s extra three-point buffer. In the separate four-game live run, {nba["eligible_crossings"]} observed threshold crossings yielded {nba_cost} selections and {nba["displayable_at_arrival"]} displayed arrivals. A usable observation requires a timestamped correct scorer and a one-lot two-sided offer still below the 97¢ all-in cap one minute later. The zero historical fill count does not give an expected wait. [Historical ledger and source audit](f_history/report.md) · [Prospective observations](f_live_points/metrics.json)
- **Texas power demand.** The first complete official CSV arrived 355 minutes after market close on each of 32 operating days. A preliminary source was available in time on December 7. Its published peak reached 54,731.93 MW, clearing the selected 54,000 MW strike by 731.93 MW. The direct YES book showed a 99¢ bid and no offer on both observations 62 seconds apart, while 13 of the event's 19 strikes had a displayed one-lot offer. The next preliminary edition left all 19 earlier hourly totals unchanged and added 55,100.87 MW for hour 20. The same strike still had no YES offer. A prospective record needs the timestamped preliminary peak, qualifying depth, and the next morning's first official CSV. Thirty daily operating events need at least 30 days. The single observation supplies no estimate of the correction risk or fill rate. [ERCOT market clocks](c_inventory/ercot_release_clock.json) · [Selected market, direct books and subsequent source edition](c_ercot/report.md)

## Original two hypotheses and accounting check

The December 6 women's benchmark reproduced **12 fills on 38 completed signals**, +18.20% fee-inclusive return and a date-clustered 95% interval of −22.98% to +43.04%. The original non-sports NO filter earned +198¢ against +334¢ on the same 27 completed events, a paired −5.04¢ per event. Its recorded YES mirror lost 471¢. The late extension added 17 eligible terms on four pending events with zero filter passes. Including every placed event, the candidate earned {mention_average:+.2f}¢ per event across {len(mentions)}. Eight events had a known candidate skip and unresolved control P&L. Two newly priceable NBA ladders brought the total to **zero selections in 33 priceable games**. The pregame ladder and mention-flow filter remain collection-only. At the earlier observed pace, 30 additional priceable NBA games would take about 16 in-season days and 30 new paired mention events about 24 days. The initial women’s benchmark used the archived review's own inputs.{closeout_note} [Original decision and command](../edge-discovery-2026-12-07/report.md) · [Extension game decisions](original_extension/new_decisions.json) · [All placed mention events](original_extension/all_mention_events.csv) · [Extension mention terms](original_extension/new_mention_terms.csv)

## Reproduce

Run from the root of the worktree in the repository's Python environment.

```sh
python -m research.edge_search_120.replay --verify
```

The replay verifies the artifact hashes before and after rebuilding the benchmark, score files, ledgers, ranking and coverage from local extracts. The portable extract includes the price windows, deduplicated tapes and request digests used for scoring. Rechecking every original API response byte also requires the local request caches. The historical snapshot is **169e1c8d**, with data through December 7 at 23:46:17 UTC. December 7 was partial. The direct-book observations on December 8 UTC are a separately timed supplement. The combined index has {index["records"]:,} event/rule records across four families. A fixture or hour can occur under multiple rules. Historical backfills used public GET requests, read the runtime October 8 market-settlement and trade-time cutoffs, paginated and cached requests, and deduplicated trades by ID. Ledger blanks retain missing observations. Direct books carry receipt clocks and size. Archive quotes and prints support explicitly modeled fills. The NBA injury and sealed weather outcome cohorts were excluded. [Frozen registry and promotion criteria](../../edge_search_120/registry.md) · [Artifact checksums](SHA256SUMS) · [Historical routing](https://docs.kalshi.com/getting_started/historical_data) · [Order books](https://docs.kalshi.com/getting_started/orderbook_responses) · [Fee rounding](https://docs.kalshi.com/getting_started/fee_rounding) · [Fee schedule](https://kalshi.com/fee-schedule)
"""
    (OUT / "report.md").write_text(md)


if __name__ == "__main__":
    main()
