# Did the published ERCOT forecast already anticipate the fixed strikes?

**Yes on all six dates with recoverable forecasts. On the other 26, the required vintage is missing.** For December 1–6, ERCOT published an official hourly forecast 50 minutes before each fixed proxy clock. Its maximum for the remaining complete hours of that operating day exceeded the fixed strike by **1,416.77–4,793.99 MW**, with a median of **3,279.41 MW**. All six cleared the additional 500 MW cushion. The clock proxies themselves use next-morning actual loads. [Paired forecast ledger](forecast-ledger.json) · [Frozen clock selection](vintage-selection.json)

| Central operating date | Issue → proxy, CT | Strike, MW | Forecast peak, MW | Forecast minus strike, MW | Peak hour ending, CT |
|---|---|---:|---:|---:|---:|
| 2026-12-01 | 06:30 → 07:20 | 54,500 | 55,916.77 | +1,416.77 | 08:00 |
| 2026-12-02 | 12:30 → 13:20 | 51,000 | 54,307.02 | +3,307.02 | 19:00 |
| 2026-12-03 | 11:30 → 12:20 | 53,000 | 56,210.50 | +3,210.50 | 19:00 |
| 2026-12-04 | 11:30 → 12:20 | 53,000 | 57,430.64 | +4,430.64 | 16:00 |
| 2026-12-05 | 10:30 → 11:20 | 53,000 | 57,793.99 | +4,793.99 | 19:00 |
| 2026-12-06 | 00:30 → 01:20 | 50,500 | 53,751.79 | +3,251.79 | 19:00 |

Every selected forecast came after its market opened and after the hour that generated the reconstructed crossing had begun. Each forecast nonetheless projected a later complete hourly load above the threshold. The data support advance public knowledge of the expected *daily* level on these six dates. An assessment of advance prediction for the particular crossing hour would require an earlier edition. Four of the six strikes traded before their proxy. On December 2 and 3, ten prints totaling 606 contracts occurred even before the selected forecast. On December 1 and 4, five prints totaling 152 contracts occurred between the selected forecast and proxy. All were at 99¢. Price attribution would require more evidence. [Previously pinned tape clocks](already-pinned-trade-context.json) · [Underlying public trades](../ercot-tape/trade-ledger.csv)

ERCOT’s NP3-560-CD report supplies hourly SystemTotal forecasts and explicit delivery dates and hours. The anonymous MIS catalogue contained 182 hourly CSV editions, from December 1 at 00:30 through December 8 at 13:30 CT. The previous local ERCOT cache contained 32 actual-load CSVs. For November 5–30 we could identify no contemporaneously published original forecast in these sources. ERCOT documents a seven-day display window and separate authenticated access for expired reports. This audit downloaded one official catalogue and six original ZIPs. All six were chosen from issuer publication metadata before reading any forecast values. Each original source URL, publication time, delivery interval and hash appears in the ledger. [Official product description](https://www.ercot.com/mp/data-products/data-product-details?id=NP3-560-CD) · [Official archive access](https://developer.ercot.com/applications/pubapi/user-guide/using-api/) · [Coverage inventory](source-inventory.json)

The forecast-specific clock rule was frozen at 19:56:41 UTC on December 8. This comparison changes neither the forward collector nor its trading rule. Reproduce the result offline from the main checkout. [Frozen protocol](../../../edge_forward/ercot_forecast_protocol.md)

```sh
cd /Users/hyperionpett/code/kalshi-bot
.venv/bin/python -m research.edge_forward.ercot_forecast replay
.venv/bin/python -m pytest -q research/edge_forward/ercot_forecast_test.py
```
