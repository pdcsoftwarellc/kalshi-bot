# Sources available before the weekly claims decision

All 67 past contracts have both forecast inputs on the immediately preceding survey Saturday. The source observations were 11 calendar days old at the decision on 64 standard release weeks and 10 days old on the three Wednesday release weeks. No input needed a stale carry, a reconstructed moving average or an unpublished release value.

The frozen event catalog contains 68 records. December 10, 2026 was future at the snapshot and is excluded. Each retained event has a decision at 10 a.m. New York time on the calendar day before its dated release. Each input uses an ALFRED vintage dated one further calendar day back. This avoids assuming the time of day at which a historical revision first arrived.

The public ALFRED CSV request specifies the vintage **twice**, once for each series. The replay verifies both date-stamped column headings. It reads seasonally adjusted national initial claims (ICSA) and the independently published four-week moving average (IC4WSA), in persons. Both must refer to the same most-recent available Saturday. Each request omits the target observation week by construction. A separate end-of-decision-day check repeats the same restricted query and never contributes a forecast. The previous observations and both numerical inputs were unchanged on all 67 decision days. An update that left these inputs unchanged would not be observable from this check. [Initial claims series](https://fred.stlouisfed.org/series/ICSA) · [Four-week moving average series](https://fred.stlouisfed.org/series/IC4WSA)

The frozen board includes three Wednesday targets, December 24 and 31, 2025 and November 25, 2026. The June 12, 2025 event heading itself says the week ends on that Thursday. Its primary contract rule identifies Saturday, June 7, consistent with the reporting schedule. Its forecast uses the week ending May 31. The October 2, 2025 board had available prior figures for the week ending September 20. DOL later documented that the funding lapse suspended the weekly news releases scheduled October 2 through November 13. The archived catalog then has no events between October 2 and December 18, a longer gap than the stated publication suspension. The input file contains no imputed boards, releases or targets. [DOL administrative publication notice, November 20](https://oui.doleta.gov/press/2025/112025.pdf)

From the main checkout, the offline source replay is:

```sh
.venv/bin/python -m research.next_edges.claims_sources replay
.venv/bin/python -m pytest -q research/next_edges/test_claims_sources.py
```

`forecasts.json` maps each event ticker to its frozen last-claims level and four-week average, both as counts of persons. Each row records the decision clock, vintage date, survey week, age, source URL, raw hash, receipt and dated audit. The December 8 retrieval timestamps indicate when the historical archive was downloaded. The ALFRED vintage dates establish the information cutoff. `source-manifest.json` pins the source inputs, code and output using SHA-256. The CSV receipts and dated archive bytes live under `source-inputs/`.
