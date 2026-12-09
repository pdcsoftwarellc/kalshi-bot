# Weekly initial claims forecast and quoted-entry diagnostic

**Drop the four-week-average rule at this entry time.** Carrying forward the previous weekly figure gave lower forecast error and more correct contract sides. Neither policy produced a tape-supported entry. The control's positive quoted result provides insufficient evidence to promote it.

**Net per eligible release and paired improvement over all 67 releases remain unknown.** The quoted estimate covers 10 releases. It prices one hypothetical contract at the 10:01 a.m. Eastern ask, using the recorded series fee schedule and actual Kalshi cash settlement. For 3 of those releases, event metadata last updated by entry showed no override. The other estimates assume the series fee applied. The public fee-changes endpoint provides pending changes only. The remaining unpriced releases have unknown P&L.

| Quoted releases | Count | Four-week net | Latest-week net | Paired improvement |
|---|---:|---:|---:|---:|
| Both closing quotes | 10 | -10.37¢ | +2.19¢ | -12.56¢ |
| Event metadata predates entry | 3 | +23.00¢ | -0.82¢ | +23.82¢ |
| Activity in both minutes | 7 | -3.22¢ | -3.44¢ | +0.22¢ |
| Forecasts disagree | 8 | -15.12¢ | +0.59¢ | -15.70¢ |
| Best release removed | 9 | -18.68¢ | +10.05¢ | -28.73¢ |

On the 10 priced releases, the candidate’s descriptive week-bootstrap 97.5% interval for mean net was -43.56¢ to +23.84¢. The interval for its paired improvement was -69.15¢ to +47.25¢. The fee-inclusive aggregate returns on simulated spend were -20.58% and +3.80% for the four-week and latest-week forecasts. The best candidate release was KXJOBLESSCLAIMS-26NOV12.

Moving both purchases one cent against each policy and recalculating fees gave -11.38¢ and +1.21¢ per priced release, with -12.59¢ paired. Moving only the candidate purchase gave -13.57¢ relative to the original control.

The selected contracts had 67 recorded final payouts, including 0 fractional payouts. On the 67 binary settlements the four-week candidate chose the correct side 26 times and the latest-week control 38 times. On 66 available initial claims observations, mean absolute errors were 9,326 claims and 7,803 claims, respectively. The accompanying source records distinguish release-day vintage data from dated issuer evidence. October 2, 2025 is retained as a market event with a suspended publication.

The tape query completed for 10 priced events and found 0 public prints strictly after arrival and within 15 seconds. Candidate entries with qualifying support numbered 0, control entries 0. Prints with ambiguous metadata numbered 0. Historical candles carry no displayed size.

The fee calculation uses whole-cent direct-member cost rounding before the May 28, 2026 precision change and hundredth-cent rounding afterward. [Kalshi API changelog](https://docs.kalshi.com/changelog) · [Fee rounding](https://docs.kalshi.com/getting_started/fee_rounding)

The archive leaves the number of executable one-contract entries per month unestimated. The missing observation is a timestamped one-contract direct offer on the chosen side at both 10:00 and 10:01 a.m. Eastern the day before a listed claims release, followed by its settlement. A weekly release offers at most one new event, and the time to a supported fill is unknown.

[Coverage study](report.md) · [Registered diagnostic](quote-estimate-protocol.md) · [Per-release cash and forecast ledger](quote-estimate-ledger.json) · [Settlement, fee and tape evidence](entry-evidence.json) · [First-release sources](outcomes.json) · [Statistics](quote-estimate-summary.json)

Replay offline from the main checkout with `.venv/bin/python -m research.next_edges.claims_quote_estimate`.
