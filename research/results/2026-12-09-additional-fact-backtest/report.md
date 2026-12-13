# Can the three additional facts support a profitable rule?

Two of the six fixed directions finished slightly above zero when public trades supported the entry. Both lost money if their single best game was removed. A rule that used November prices and outcomes to choose December entries also failed to produce a gain. I would keep all three signals in research.

## Fixed entry rules

Each row buys one YES contract and holds to settlement. ROI is total net profit divided by total entry cost including fees. The November and December columns show ROI on trade-supported entries in each period. Each candidate and its opposite use their own quoted market and trade evidence.

| Signal and side bought | Eligible games | Displayed-ask entries / ROI | Trade-supported entries | Net | ROI | Nov 21–30 | Dec 1–9 |
|---|---:|---:|---:|---:|---:|---:|---:|
| First-and-goal, offense | 214 | 179 / −1.59% | 116 | −$5.5042 | −7.39% | −5.32% | −14.70% |
| First-and-goal, defense | 214 | 176 / −7.48% | 117 | −$4.1436 | −9.83% | −11.31% | −1.05% |
| Second double fault, opponent | 292 | 162 / −2.39% | 56 | +$0.1836 | +0.60% | +5.51% | −4.79% |
| Second double fault, player who faulted | 292 | 164 / −8.89% | 69 | −$1.7380 | −6.27% | −11.25% | +0.30% |
| Two quick NHL goals, scoring team | 49 | 32 / −0.15% | 24 | +$0.2774 | +1.76% | −9.26% | +27.61% |
| Two quick NHL goals, opponent | 49 | 31 / −6.39% | 26 | −$1.8808 | −21.18% | −25.10% | −15.26% |

**Hockey.** The scoring team won 16 of 24 supported entries. Seven December entries earned $1.2983 after 17 November entries lost $1.0209. One extra cent per entry leaves $0.0374 across the entire study. Removing the best game changes the net to −$0.2051. The whole-date 95% interval for average net per eligible game spans −6.79¢ to +7.26¢.

**Tennis.** Buying the opponent won 31 of 56 supported entries. Adding one cent per entry changes the total to −$0.3764. Removing the best match gives −$0.6260. The whole-date 95% interval for average net per eligible match spans −1.62¢ to +1.45¢.

**Football.** Both the offense and defense lost money in both periods on trade-supported entries. The offense won 69 of 116, but the $69 payout was less than the $74.5042 spent on entries and fees. All six directions had negative returns when every usable displayed ask was assumed to fill. [Event ledger](events.json) · [Stresses, paired comparisons and date-clustered intervals](metrics.json)

## A rule that can pass on an expensive quote

For each sport, the rule estimated one adjustment to the market's implied win probability using both November books and outcomes settled before December 1 Central. In December it bought the side with the larger positive gap between its adjusted probability and fee-inclusive ask. If neither side cleared its price, it passed. The adjustment, execution assumptions and December decisions are reproducible. [Protocol](protocol.md) · [Decisions and results](december-price-test.json)

| December test | November training games | December signals | Selected buys | Trade-supported buys | Net | ROI |
|---|---:|---:|---:|---:|---:|---:|
| Football | 145 | 31 | 27 offense | 21 | −$2.5144 | −17.32% |
| Tennis | 86 | 133 | 50 opponents of the player who faulted | 16 | −$2.2463 | −24.29% |
| Hockey | 21 | 21 | 0 | 0 | $0 | — |

The comparison with zero adjustment chose no buys in any sport. December was held out from parameter fitting. Its games were already in the recording inventory when the study began.

## Sample and execution

The sample contains the original 555 signals through December 9, 2026, at 1:10 p.m. Central. Football requires first-and-goal from the opponent's 1–10 in a regulation game tied or within eight. Tennis requires the first-set transition from one to two double faults while the opponent remains at zero. Hockey requires the same team to score twice consecutively in at most 120 seconds of regulation game clock. Each game enters the inventory once. No eligible priced entry was awaiting settlement at the cutoff. [Original signal evidence and dated definitions](../2026-12-09-additional-fact-coverage.jsonl)

Each side uses the first subsequent same-event listing within 30 seconds, during market hours, with a positive bid below the ask, ask below $1 and displayed size for one contract. The trade-supported estimate requires at least one cumulative non-block YES-aggressor contract at the original ask or cheaper in the next 15 seconds, before market close. A later qualifying print provides evidence for the price. Actual execution would depend on the orders available when the buy arrived. The replay charges the original ask and dated taker fee, applies market waivers, and uses the official settlement value. Unfilled signals contribute zero dollars. [Exchange trade fields](https://docs.kalshi.com/api-reference/market/get-trades) · [Exchange fee rounding](https://docs.kalshi.com/getting_started/fee_rounding) · [Public data request hashes](public-requests.json)

Reproduce the fixed-direction summaries and December price test with `.venv/bin/python -m research.additional_fact_backtest`. Add `--collect` to rebuild the joins from the immutable recording rows and exchange reads. [Replay code](../../additional_fact_backtest.py)
