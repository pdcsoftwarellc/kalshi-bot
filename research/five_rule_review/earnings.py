"""Compare mirrored paper orders after a dated management-change screen."""

import json
from collections import defaultdict
from datetime import UTC, datetime

from .common import RAW, ROOT, write

CUTOFF = datetime(2026, 12, 9, tzinfo=UTC).timestamp()


def replay():
    orders = json.loads((ROOT / "data/paper/mentions.json").read_text())["orders"]
    pairs = defaultdict(dict)
    for order in orders:
        if order["rule"] in ("mention_no", "mention_mirror"):
            pairs[order["ticker"]][order["side"]] = order

    rows = []
    for ticker, pair in pairs.items():
        signal = pair["no"].get("earnings_repeat", {})
        if (
            signal.get("status") != "paper entry"
            or signal.get("side") != "yes"
            or len(pair) != 2
        ):
            continue
        if not all(
            o["status"] in ("expired", "settled")
            and o.get("checked", float("inf")) <= CUTOFF
            for o in pair.values()
        ):
            continue
        order = pair["no"]
        issuer = order["event"].split("-")[0].removeprefix("KXEARNINGSMENTION")
        recent = json.loads((RAW / f"sec-{issuer}.json").read_text())["filings"][
            "recent"
        ]
        prior_markets = json.loads(
            (RAW / ("earnings-" + signal["prior"] + ".json")).read_text()
        )["markets"]
        assert all(m["event_ticker"] == signal["prior"] for m in prior_markets)
        prior = min(m["open_time"][:10] for m in prior_markets)
        end = datetime.fromtimestamp(order["placed"], UTC).isoformat()
        filings = [
            a
            for a, k, d, t in zip(
                recent["accessionNumber"],
                recent["items"],
                recent["filingDate"],
                recent["acceptanceDateTime"],
            )
            if "5.02" in k
            and d >= prior
            and datetime.fromisoformat(t) <= datetime.fromisoformat(end)
        ]
        rows.append(
            {
                "ticker": ticker,
                "issuer": issuer,
                "previous": signal["prior"],
                "word": signal["phrase"],
                "entry_utc": end,
                "filings": filings,
                "prior_yes": True,
                "prior_market_open": prior,
                "prior_settlement": max(m["settlement_ts"] for m in prior_markets),
            }
        )
    write("earnings-terms.json", rows)
    print(
        len(rows),
        len({r["issuer"] for r in rows}),
        sorted({a for r in rows for a in r["filings"]}),
    )


if __name__ == "__main__":
    replay()
