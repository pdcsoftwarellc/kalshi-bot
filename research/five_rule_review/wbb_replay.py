"""Grade the resting-bid counterfactual using the same limit and post-resumption prints."""

import gzip
import json
from datetime import datetime
from decimal import Decimal

from .common import OUT, RAW, write
from .wbb import BASE


def replay():
    parents = json.loads((OUT / "wcbb-orders.json").read_text())
    with gzip.open(BASE / "public_inputs.json.gz") as source:
        data = json.load(source)["data"]
    extra = json.loads((RAW / "wbb-wright-through.json").read_text())["trades"]
    rows = []
    for r in parents:
        row = {
            "event": r["event"],
            "control": r["control_cash"],
            "candidate": r["control_cash"],
            "reason": "same order until fill or close",
        }
        pauses = r.get("windows", [])
        if r.get("missing"):
            row.update(candidate=None, reason=r["missing"])
        elif pauses and not r["filled"]:
            row["reason"] = "original resting order never filled"
        elif r["filled"] and any(s <= r["proxy_fill"] for s, e in pauses):
            if r["ticker"] in data:
                tape = data[r["ticker"]]["tape"]
            else:
                tape = [
                    [
                        t["trade_id"],
                        t["created_time"],
                        t["taker_side"],
                        t["is_block_trade"],
                        t["yes_price_dollars"],
                        t["no_price_dollars"],
                        t["count_fp"],
                    ]
                    for t in extra
                    if t["ticker"] == r["ticker"]
                ]
            resume = max(e for s, e in pauses if s <= r["proxy_fill"])
            through = [
                t
                for t in tape
                if datetime.fromisoformat(t[1]).timestamp() > resume
                and datetime.fromisoformat(t[1]).timestamp() < r["settled"]
                and not any(
                    s <= datetime.fromisoformat(t[1]).timestamp() < e for s, e in pauses
                )
                and t[2] == "yes"
                and not t[3]
                and Decimal(t[5]) * 100 < r["price"]
                and Decimal(t[6]) >= 1
            ]
            if through:
                first = min(through, key=lambda t: t[1])
                row.update(
                    reason="whole opposing print through bid after return",
                    witness=first[:2],
                    size=first[6],
                )
            else:
                row.update(candidate=None, reason="replacement fill unsupported")
        rows.append(row)
    write("wcbb-paired.json", rows)
    return rows


if __name__ == "__main__":
    print(
        [
            (r["event"], r["reason"])
            for r in replay()
            if "return" in r["reason"] or r["candidate"] is None
        ]
    )
