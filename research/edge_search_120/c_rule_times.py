"""Read published contract clock times independently of the archived close field."""

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from research.edge_search_120.c_public import CACHE, ROOT, dump, load, timestamp

CLOCK = re.compile(
    r"(\d{1,2}(?::\d{2})?) (AM|PM) (EST|EDT) on ([A-Za-z]+ \d{1,2}, \d{4})"
)
ZONES = {"EST": timezone(timedelta(hours=-5)), "EDT": timezone(timedelta(hours=-4))}


def times(rule):
    values = []
    for clock, ap, zone, date in CLOCK.findall(rule):
        clk = clock if ":" in clock else clock + ":00"
        fmt = "%b" if len(date.split()[0]) == 3 else "%B"
        dt = datetime.strptime(f"{date} {clk} {ap}", fmt + " %d, %Y %I:%M %p")
        values.append(int(dt.replace(tzinfo=ZONES[zone]).timestamp()))
    return values


def run():
    out = ROOT / "research/results/edge-search-120"
    report = {}
    previous = {}
    for key, ref in load(out / "c2/coverage.json")["requests"].items():
        if ref["path"] in ("/markets", "/historical/markets"):
            for r in load(CACHE / (key + ".json.gz"))["markets"]:
                previous[r["ticker"].split("-")[0], int(timestamp(r["close_time"]))] = r
    for name, roles in [("c1", ["quarter", "lower", "higher"]), ("c2", ["btc", "eth"])]:
        seen = Counter()
        mismatch = []
        numeric = []
        for row in load(out / name / "markets.json.gz").values():
            if not row["eligible"]:
                continue
            for role in roles:
                m = row[role]
                ends = times(m["rules_primary"])
                close = int(timestamp(m["close_time"]))
                expected = (
                    [close, close - 900]
                    if role in ("quarter", "btc", "eth")
                    else [close]
                )
                verified_substitution = False
                if name == "c2" and ends == [close] and len(expected) == 2:
                    value = re.search(
                        r"is at least ([0-9,.]+), then", m["rules_primary"]
                    )
                    ref = previous.get((m["ticker"].split("-")[0], close - 900))
                    if (
                        value
                        and ref
                        and ref.get("expiration_value")
                        and ref.get("settlement_ts")
                    ):
                        ref_value = Decimal(
                            str(ref["expiration_value"]).replace(",", "")
                        )
                        rule_value = Decimal(value[1].replace(",", ""))
                        verified_substitution = timestamp(
                            ref["settlement_ts"]
                        ) <= close - 360 and ref_value == rule_value == Decimal(
                            str(m["floor_strike"])
                        )
                        numeric.append(
                            {
                                "ticker": m["ticker"],
                                "published_reference_ticker": ref["ticker"],
                                "reference_settlement": ref["settlement_ts"],
                                "threshold": str(rule_value),
                                "equivalent": verified_substitution,
                            }
                        )
                if ends != expected and not verified_substitution:
                    mismatch.append(
                        {
                            "ticker": m["ticker"],
                            "clock_times": ends,
                            "expected": expected,
                        }
                    )
                seen[role] += 1
        report[name] = {
            "checked": seen,
            "mismatches": mismatch,
            "numeric_opening_references": numeric,
        }
    dump(out / "c_inventory/rule_clock_audit.json", report)
    print({k: (v["checked"], len(v["mismatches"])) for k, v in report.items()})


if __name__ == "__main__":
    run()
