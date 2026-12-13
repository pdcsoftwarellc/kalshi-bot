# December 10 mortgage observation

The prior Freddie Mac rate was 7.21%. The comparison uses the December 9 MBA survey and the unchanged prior rate on the same strike.

December 10 mortgage review • KX30YMORTW-26DEC10-T7.21

Freddie first print 7.23%. Actual YES payout 100¢.

Candidate forecast 7.28%, YES. Decision displayed one-lot, arrival displayed one-lot. Arrival ask 75¢, required funding 76.32¢. Modeled net 23.68¢, one cent worse 22.72¢.

Control forecast 7.21%, NO. Decision displayed one-lot, arrival displayed one-lot. Arrival ask 43¢, required funding 44.72¢. Modeled net -44.72¢, one cent worse -45.73¢.

Paired improvement 68.4¢.

[December 8 rehearsal, excluded from scoring](preflight.json)

In the historical replay, 14 weeks had both forecasts and only three had entry-price estimates. Those three averaged −3.20¢ per week for the MBA rule and +9.65¢ for the unchanged rate. [Historical evidence](../../mortgage-survey-history/report.md)

[Registered rule](protocol.md) · [Observation receipts](observation.json) · [Machine-readable review](review.json)

Replay offline from the main checkout with `.venv/bin/python -m research.next_edges.mortgage_week replay`.
