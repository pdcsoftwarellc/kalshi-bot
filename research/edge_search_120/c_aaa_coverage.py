"""Inventory only: count live-market activity near AAA's stated daily update hour."""

from collections import defaultdict
from datetime import datetime, time
from zoneinfo import ZoneInfo

from research.edge_search_120.c1_backfill import START, markets
from research.edge_search_120.c_inventory import OUT
from research.edge_search_120.c_public import ASOF, Public, dump, timestamp

EASTERN = ZoneInfo("America/New_York")


def run():
    api = Public()
    series = "KXAAAGASCDCA"
    found = list(markets(api, series, START, int(ASOF)))
    events = defaultdict(list)
    for m in found:
        events[m["event_ticker"]].append(m)
    rows = []
    for event, group in sorted(events.items()):
        day = datetime.strptime(event.split("-")[-1], "%y%b%d").date()
        at = int(datetime.combine(day, time(3), tzinfo=EASTERN).timestamp())
        end = at + 3600
        listed = [
            m
            for m in group
            if timestamp(m["open_time"]) <= at < timestamp(m["close_time"])
        ]
        row = {
            "event": event,
            "as_of_date": str(day),
            "listed_at_0300": len(listed),
            "last_market_close": max(m["close_time"] for m in group),
        }
        if listed:
            sig = {"start_ts": at, "end_ts": end, "period_interval": 60}
            volume = 0
            symbols = 0
            reported = 0
            # All markets here settled after runtime market cutoff, asserted for partition routing.
            assert min(timestamp(m["settlement_ts"]) for m in listed) >= timestamp(
                api.cut["market_settled_ts"]
            )
            for parts in api.get(
                "/markets/candlesticks",
                market_tickers=",".join(sorted(m["ticker"] for m in listed)),
                **sig,
            )["markets"]:
                for bar in parts["candlesticks"]:
                    if bar["end_period_ts"] != end:
                        continue
                    reported += 1
                    size = float(bar.get("volume_fp") or 0)
                    volume += size
                    symbols += bool(size)
            row.update(
                reported_bars=reported,
                positive_volume_strikes=symbols,
                volume_0300_0400=volume,
            )
        rows.append(row)
    dump(
        OUT / "aaa_release_coverage.json",
        {
            "series": series,
            "scope": "Outcomes-blind California listing and volume coverage only",
            "rows": rows,
            "requests": api.refs,
            "cutoffs": api.cut,
            "scheduled_events": len(rows),
            "events_open_at_0300": sum(bool(x["listed_at_0300"]) for x in rows),
            "events_with_volume_0300_0400": sum(
                bool(x.get("positive_volume_strikes")) for x in rows
            ),
            "notes": [
                "The hour is AAA’s stated approximate update time; these are not first-publication receipts.",
                "Volume is all public candle volume across categories and does not establish a tradable residual price or a supported fill.",
            ],
        },
    )


if __name__ == "__main__":
    run()
