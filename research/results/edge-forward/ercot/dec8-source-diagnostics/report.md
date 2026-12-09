# ERCOT publication and executable quotes on December 8

**The 2:20 p.m. Central decision had a missing source.** December 8 was a startup observation outside the registered December 9–January 7 cohort. The collector had already recorded all 19 listed strikes at 2:16:06 p.m. It received 21 HTTP 200 responses from the official page inside the five-minute source window, spanning 2:20:00.470 to 2:24:56.363. All contained the 1:20 p.m. edition and 13 completed hours. Three extra reads using revalidation, the dated page and a distinct query also returned the earlier edition. There was no eligible entry decision or assigned P&L. [Receipts and content hashes](source-verification.json) · [Frozen checkpoint](../dec8-hour14/event.json)

A read at 2:25:00.095 still returned the previous edition. The first receipt containing the 2:20 edition and all 14 hours arrived at 2:25:30.247. Those observations bracket when this collector could see the new bulletin. Its precise publication time is unknown. [Late edition receipts](late-publication.json.gz)

For a separate late check, a fresh public copy of the bulletin at 2:26:26.514 showed a daily high so far of 58,545.29 MW. Applying the same 500 MW selection margin selected 58,000 MW before inspecting the book. The first direct book arrived at 2:26:26.933 and the second at 2:27:27.006. Each showed 5,000 YES contracts bid at 99¢ and zero YES contracts offered. There was no executable YES ask at either instant. These two observations sit outside the decision window. [Bulletin and strike selection](late-books/selection.json) · [Both direct books](late-books/pair.json)

## Offline reproduction

Run these commands from the main checkout. Each reads saved receipts.

```sh
cd /Users/hyperionpett/code/kalshi-bot
.venv/bin/python -m research.edge_forward.ercot_hour14_checkpoint replay
.venv/bin/python -m research.edge_forward.ercot_publication_check
.venv/bin/python -m research.edge_forward.ercot_late_books replay
```
