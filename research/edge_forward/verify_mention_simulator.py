"""Run the corrected paper simulator on every pinned order and check the independent audit."""

import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from paper.mention_execution import timestamp
from paper.mentions import Mentions

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "research/results/edge-forward/mentions-audit"


def read(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt") as f:
            return json.load(f)
    return json.loads(path.read_text())


class RecordedMarkets:
    def __init__(self):
        self.tapes = read(OUT / "tape.json.gz")
        self.fees = read(OUT / "fees.json")
        self.cutoff = read(OUT / "requests.json.gz")["cutoff"]
        self.cut = timestamp(read(OUT / "inventory.json")["asof"])

    def get(self, path, **params):
        if path == "/historical/cutoff":
            return self.cutoff
        if path == "/series/fee_changes":
            return {
                "series_fee_change_arr": self.fees[params["series_ticker"]]["changes"]
            }
        if path == "/events/fee_changes":
            return {
                "event_fee_changes": [
                    r
                    for r in self.fees["overrides"]
                    if r["event_ticker"] == params["event_ticker"]
                ]
            }
        if path.startswith("/series/"):
            return {"series": self.fees[path.rsplit("/", 1)[-1]]}
        if path in ("/markets/trades", "/historical/trades"):
            tape = self.tapes[params["ticker"]]
            assert tape["status"] == "complete"
            offset = int(params.get("cursor", 0))
            rows = tape["trades"]
            end = offset + 1000
            return {
                "trades": rows[offset:end],
                "cursor": str(end) if end < len(rows) else "",
            }
        if path.startswith("/markets/"):
            m = self.tapes[path.rsplit("/", 1)[-1]]["market"]
            graded = m["settlement_ts"] and timestamp(m["settlement_ts"]) <= self.cut
            return {"market": m | {"status": "finalized" if graded else "active"}}
        raise ValueError(path)


def main():
    for rel, expected in read(OUT / "input_sha256.json").items():
        if hashlib.sha256((OUT / rel).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Pinned input changed: {rel}")
    api = RecordedMarkets()
    with (OUT / "order-ledger.csv").open(newline="") as f:
        audit = {int(r["id"]): r for r in csv.DictReader(f)}
    by_ticker = defaultdict(list)
    for row in read(OUT / "orders.json.gz"):
        # The shadow account replays the old paper state. Exchange-account records have their own reconciliation.
        order = {k: v for k, v in row.items() if k != "live" and v is not None}
        order.update(
            family="non-sports",
            market_close=timestamp(api.tapes[row["ticker"]]["market"]["close_time"]),
        )
        order.pop("net", None)
        order.pop("payout", None)
        by_ticker[row["ticker"]].append(order)
    checked, total_net, counts = set(), Decimal(0), Counter()
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        sim = Mentions(api, tmp)
        sim.state["non_sports_series"] = {
            ticker.partition("-")[0] for ticker in by_ticker
        }
        for ticker, group in by_ticker.items():
            sim.fills(ticker, group, api.cut)
            sim.settle(ticker, group, api.cut)
            for order in group:
                uid = order["id"]
                expected = audit[uid]
                comparisons = {
                    "state": (
                        order["status"],
                        {
                            "supported and settled": "settled",
                            "expired unfilled": "expired",
                            "supported awaiting settlement": "filled",
                            "working at cutoff": "open",
                        }[expected["status"]],
                    ),
                    "quantity": (
                        Decimal(str(order["size_through"])),
                        Decimal(expected["strict_lots"]),
                    ),
                    "trade": (order.get("fill_trade_id", ""), expected["support_id"]),
                    "time": (
                        order.get("filled_at"),
                        float(expected["supported_ts"])
                        if expected["supported_ts"]
                        else None,
                    ),
                }
                net = order.get("net", 0 if order["status"] == "expired" else None)
                comparisons["net"] = (
                    round(net, 6) if net is not None else None,
                    float(expected["whole_net"]) if expected["whole_net"] else None,
                )
                for key, (got, want) in comparisons.items():
                    if got != want:
                        raise ValueError(
                            f"Order {uid}, {key}: observed {got}, expected {want}"
                        )
                counts[order["status"]] += 1
                if net is not None:
                    total_net += Decimal(str(round(net, 6)))
                checked.add(uid)
    if checked != audit.keys():
        raise ValueError("Simulation and audit order universes differ")
    verified = {
        "orders": len(checked),
        "tickers": len(by_ticker),
        "status": counts,
        "known_net_cents": float(total_net),
        "compared": [
            "paper status",
            "strict volume",
            "full-lot trade ID",
            "full-lot time",
            "one-contract net cents",
        ],
    }
    (OUT / "simulator-verification.json").write_text(
        json.dumps(verified, indent=2, sort_keys=True) + "\n"
    )
    print(verified)


if __name__ == "__main__":
    main()
