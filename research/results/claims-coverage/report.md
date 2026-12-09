# Initial jobless claims historical quote coverage

The selected strike had two-sided closing quotes at both fixed minutes on **10 of 67 releases**. The forecasts chose opposite sides on 50 selected strikes. Among those, 8 had both prices and 5 also showed trade volume or a quote change in both minutes.

| Release group | Events | Selected | Decision quote | Arrival quote | Both | Both with minute activity |
|---|---:|---:|---:|---:|---:|---:|
| All listed releases | 67 | 67 | 16 | 16 | 10 | 7 |
| Forecasts disagree on selected strike | 50 | 50 | 13 | 14 | 8 | 5 |
| Forecasts agree on selected strike | 17 | 17 | 3 | 2 | 2 | 2 |
| Earlier four-board screen | 4 | 4 | 1 | 1 | 1 | 1 |
| Other release dates | 63 | 63 | 15 | 15 | 9 | 6 |

Each event has one contract selected before examining its quotes. The candidate uses the prior release’s published four-week average. The control uses its weekly initial claims figure. The selected threshold is nearest the midpoint of those forecasts, with ties going to the lower threshold. A forecast equal to an inclusive threshold selects YES. The clocks are 10:00 and 10:01 a.m. Eastern on the calendar day before the dated release.

The point-in-time data provided both forecasts on 67 dates. Event dates run from June 12, 2025 through December 3, 2026. For June 12, 2025, four of five markets specify the week ending Saturday June 7. The 100,000 strike and the event header say Thursday June 12. Only the four Saturday contracts were eligible. The October 2, 2025 release was suspended during the funding lapse. Both scheduled event dates remain in the denominator. The December 24 and 31, 2025 and November 25, 2026 releases used Tuesday decision clocks.

## Missing evidence

| Observed coverage state | Events |
|---|---:|
| absent minute / absent minute | 45 |
| absent minute / active two-sided | 4 |
| absent minute / two-sided without observed activity | 2 |
| active two-sided / absent minute | 4 |
| both two-sided minutes with observed activity | 7 |
| both two-sided, some activity unverified | 3 |
| two-sided without observed activity / absent minute | 2 |

A valid candle supplies both YES bid and ask at the recorded minute close. The stricter count also requires a positive printed quantity or a change in the bid or ask during each minute. Across the ten releases with both quotes, all twenty candles reported zero volume. The seven active pairs qualified through quote changes. No KXJOBLESSCLAIMS responses were found in the 23,141-file cost cache. Four exact-window board responses were reused from the earlier claims inventory. The archived candles do not identify the displayed size or prove a fill. Net cents per eligible event remain unknown. The separately registered [quoted-entry diagnostic](quote-estimate.md) uses the priced subset.

[Registered design](protocol.md) · [Event-level ledger](event-ledger.json) · [Quote inputs and request hashes](candles.json.gz) · [Forecasts and source receipts](forecasts.json) · [Market rules and timestamps](markets.json) · [Coverage totals](summary.json)

From the main checkout, replay the pinned inputs offline with `.venv/bin/python -m research.next_edges.claims_coverage replay`.
