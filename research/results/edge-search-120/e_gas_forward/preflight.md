# California daily gasoline collection preflight

At 01:49:52 UTC on December 8 (December 7 in California), the open California daily-change series returned zero listings. The date-specific December 8 event also returned none. The other daily California-price series likewise had zero open contracts at the inventory check. Annual extrema had open contracts but use a different calendar period and payoff. Three first-party AAA URLs returned HTTP 403 from this collector. These observations establish current collection availability and contain no source price or executable depth.

A collection day requires the prior day's first verified California price, an as-issued change in the dated state vector, and a synchronized book snapshot on the relevant listed outcomes. The observed November 20 page changed its date while the map still showed the prior vector, so a date heading by itself is insufficient. Use the original source precision and retain the HTTP receipt times, original values and any revisions. If the market relists and the price source is accessible, collect 30 consecutive listed releases, polling around 03:00 New York time. Thirty usable operating days are a minimum of 30 calendar days. The fill-rate sample requirement cannot be projected from the historical data.

The public GET sampler performs one bounded run and writes dated snapshots. Run it on a listed event with source access, allowing the collection window to start before the scheduled update. A prior-day baseline must already have been captured.

```sh
python -m research.edge_search_120.e_forward_capture --event-date YYYY-MM-DD --samples 240 --interval 30
```

The November/December research archive and the new preflight are separate extracts. [Historical publication evidence](../e_gas/receipt_evidence.md) · [Public listing inventory](series-inventory.json) · [AAA publication description](https://gasprices.aaa.com/about-aaa/)
