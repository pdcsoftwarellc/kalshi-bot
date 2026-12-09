# Noon NBA totals quote and fee inputs

The final selection matches 158 of 170 frozen games. The archive returned all 316 requested tickers. At the ticker level, 150 decision minutes and 172 arrival minutes had valid two-sided quotes. The remaining 166 decision minutes and 144 arrival minutes had no candle. There were no request errors or returned invalid two-sided quotes. A missing minute does not establish an empty book.

The 23 batch candle requests group selected tickers by their fixed decision date. All settlements occurred after the public cutoff of October 9, 2026 at 00:00 UTC. The exchange’s recent-market candle endpoint therefore supplied every response. The full request cache preserves contiguous minute-window responses, including any inclusive boundary bar the server returned. Each selected input retains only the final 12:00 and 12:01 p.m. Eastern closes. No prior value is carried forward. A minute is active if it contains positive reported volume or movement between the low and high reported bid or ask. Historical candles contain no displayed quantity. [Kalshi batch candle endpoint](https://docs.kalshi.com/api-reference/market/batch-get-market-candlesticks)

The 23,141-file cost-research cache had no matching totals ticker. Searches of 50 public idea-inventory responses, 15 earlier idea-screen responses, 277 archived NBA threes responses and 696 earlier routing responses found no totals candle payload. The replay reuses the four original public series and fee-history responses and three event-catalog pages. The 25 additional requests cover 23 dated batches, one historical cutoff and one pending event-fee listing. All are public GETs.

## Historical fee evidence

Both series show a taker multiplier of one and the 7% quadratic formula. The standard series’ history records the fee type with maker fees effective November 15, 2025. The precise series has the ordinary quadratic type and no returned changes. The one-contract direct-member taker charge rounds the resulting position cost to a centicent. The fee file retains the series data, effective changes, market waiver expirations, and evidence for every selected event. [July 7 fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf) · [Direct-member rounding](https://docs.kalshi.com/getting_started/fee_rounding)

The public OpenAPI describes the timestamp of the last event-metadata update. The two event-override properties are optional, nullable and omitted when empty. All 316 event descriptors were found. None carries an override and no selected market had an active waiver. For 247 descriptors, the last metadata update occurred by decision time, supporting application of the documented series fee. These include both arms of 13 of the 25 games with four valid quotes. The other 69 descriptors were updated after the decision. Their historical event-level rate remains uncertain. The fee-changes endpoint lists changes that have yet to take effect and provides no complete history of past overrides. The fee file separately identifies a zero-versus-full series rate sensitivity with a maximum one-contract fee of 1.75¢ under that assumption. [Event schema](https://docs.kalshi.com/openapi.yaml) · [Event fee-change scope](https://docs.kalshi.com/api-reference/events/get-event-fee-changes)

## Reproduce from the main checkout

```sh
.venv/bin/python -m research.next_edges.nba_routing_quotes replay
.venv/bin/python -m pytest -q research/next_edges/test_nba_routing_quotes.py
```

`quote-inputs.json.gz` maps tickers to the two exact raw candle objects, clock states, activity indicators and source receipt hashes. `fees.json` supplies the dated fee evidence and per-event verification basis. `quote-requests.json.gz` contains response bodies and their checksums. `quote-acquisition.json` pins the final selection and records coverage. `quote-manifest.json` supplies independent checksums for the quote replay and its inputs.
