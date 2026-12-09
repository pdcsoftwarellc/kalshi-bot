# Weekly initial claims first prints

Of 67 frozen releases, 66 have a dated Department of Labor original PDF reporting the advance figure for seasonally adjusted national initial claims. All 66 figures independently match the ALFRED release-day vintage for the same Saturday. The October 2, 2025 release was suspended and has a null outcome. A later retrospective estimate for that period does not enter the first-print denominator. The source code makes no exchange requests.

| Exploratory stratum | Verified releases | Four-week average MAE | Unchanged weekly claims MAE | Improvement in absolute error |
|---|---:|---:|---:|---:|
| All | 66 | 9,326 claimants | 7,803 claimants | −1,523 |
| Other historical | 62 | 9,335 | 7,726 | −1,609 |
| Four previously inspected | 4 | 9,188 | 9,000 | −188 |

The four-week average had lower error on 22 releases, higher error on 43, and tied once. The 97.5% descriptive interval for the paired improvement was −3,030 to +140 claimants, using 10,000 release-date draws with replacement and seed 1208. The sample contains one release per date. The measure concerns the numerical first print, separate from any strike payout.

Each dated original PDF identifies the 8:30 a.m. Eastern embargo, the scheduled release date, the target week, and the advance seasonally adjusted number. The prior week's revised value and continuing claims are separate fields. The Thanksgiving, Christmas and New Year Wednesday releases match their own release-day vintages. The June 12, 2025 PDF expressly reports the week ending Saturday, June 7, confirming the primary contract rule despite the heading. [June 12 official release](https://oui.doleta.gov/press/2025/061225.pdf) · [Thanksgiving release](https://oui.doleta.gov/press/2026/112526.pdf) · [DOL notice documenting the October suspension](https://oui.doleta.gov/press/2025/112025.pdf)

`outcomes.json` is keyed by event ticker. Its `initial_claims` value is measured in persons. Each row includes its original PDF URL, content hash, retrieval time, embargo, survey reference date and release-day ALFRED URL. The compact extracted fields are in `outcome-inputs/dol/`, with raw PDF responses in `data/raw/claims-first-prints-20261208/dol/` in the main checkout. The full as-of CSV responses are in `outcome-inputs/alfred/`. The October 2 ALFRED request returned older observations that ended on September 20. Its exact September 27 target is absent.

Run the compact offline replay from the main checkout with:

```sh
.venv/bin/python -m research.next_edges.claims_outcomes replay
.venv/bin/python -m pytest -q research/next_edges/test_claims_outcomes.py
```

To repeat the PDF extraction from the archived response bytes, use the pinned parser:

```sh
uv run --no-project --with pypdf==7.1.1 python -m research.next_edges.claims_outcomes verify-pdfs
```

`outcome-manifest.json` pins this diagnostic independently from the frozen forecast manifest.
