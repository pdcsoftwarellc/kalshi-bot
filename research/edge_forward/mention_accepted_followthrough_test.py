import csv
import shutil
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from research.edge_forward import mention_accepted_followthrough as follow


class BeforeDeadline(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 8, 20, 12, 19, tzinfo=timezone.utc)


class AfterDeadline(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 23, 0, 0, 1, tzinfo=timezone.utc)


class FollowthroughTest(unittest.TestCase):
    def setUp(self):
        self.parent = follow.ROOT / "research/results/edge-forward"
        self.c = follow.read(
            self.parent / "mention-accepted-pair/followthrough.json.gz"
        )["records"]
        self.b = follow.read(self.parent / "mention-accepted-pair/inputs.json.gz")[
            "records"
        ]
        self.d = follow.read(
            self.parent / "mention-accepted-pair-terminal/receipt.json.gz"
        )

    def fixture(self, t):
        rec = self.d["responses"]
        sk = self.d["markets"][t]
        ev = self.c[t]["no"]["event"]
        f = self.d["fees"][ev]
        pair = deepcopy(self.c[t])
        for s, leg in pair.items():
            leg["ack"] = leg["acked"]
        row = dict(
            ticker=t,
            event=ev,
            rank=self.b[t]["rank"],
            crosses=False,
            **{s + "_bid": leg["price"] for s, leg in pair.items()},
            **{s + "_placed": leg["placed"] for s, leg in pair.items()},
        )
        evidence = dict(
            market=rec[sk["market"]],
            trades=[rec[k] for k in sk["trades"]],
            series=rec[f["current"]],
            changes=[rec[f["history"]]],
            overrides=[rec[k] for k in f["overrides"]],
        )
        return row, pair, evidence, self.b[t]["b_tape"]

    def test_completed_fixture(self):
        prior = list(
            csv.DictReader(
                (self.parent / "mention-accepted-pair-terminal/terms.csv")
                .read_text()
                .splitlines()
            )
        )
        for prev in prior:
            result = follow.terminal_grade(*self.fixture(prev["ticker"]))
            self.assertEqual(result["pair_net_cents"], follow.dec(prev["pair_net"]))
            self.assertEqual(result["mirror_fill"], int(prev["yes_fill"]))
            self.assertEqual(result["mirror_fee_cents"], follow.dec(prev["yes_fee"]))

    def test_public_acquisition_on_offline_terminal_receipt(self):
        row, account, fixture, tape = self.fixture("KXEARNINGSMENTIONTOL-26DEC08-CUST")
        fixture["cutoff"] = self.d["responses"][self.d["cutoff"]]
        calls = []

        class Captured:
            def get(inner, route, **params):
                calls.append((route, params))
                if route == "/historical/cutoff":
                    return fixture["cutoff"]
                if route == "/markets/" + row["ticker"]:
                    return fixture["market"]
                if route == "/series/" + row["event"].split("-")[0]:
                    return fixture["series"]
                raise AssertionError(route)

            def pages(inner, route, field, **params):
                calls.append((route, params))
                branch = {
                    "/markets/trades": "trades",
                    "/events/fee_changes": "overrides",
                    "/series/fee_changes": "changes",
                }[route]
                if branch == "trades":
                    self.assertEqual(params["ticker"], row["ticker"])
                    self.assertGreater(
                        params["max_ts"],
                        follow.ts(fixture["market"]["body"]["market"]["close_time"]),
                    )
                    self.assertLess(params["min_ts"], tape["start"])
                parts = fixture[branch]
                return [x for p in parts for x in p["body"][field]], parts

        bundle, result = follow.get_public(
            Captured(), row, account, follow.ts("2026-12-23T00:00:00Z")
        )
        self.assertEqual(result["code"], "public_finalized")
        self.assertEqual(len(calls), 6)
        self.assertEqual(
            follow.terminal_grade(row, account, bundle, tape)["pair_net_cents"], 4
        )
        # Removing a previously confirmed public ID invalidates the evidence.
        amended = deepcopy(bundle)
        drop = tape["trades"][0]["id"]
        trades = amended["trades"][0]["body"]["trades"]
        trades[:] = [r for r in trades if r["trade_id"] != drop]
        with self.assertRaises(AssertionError):
            follow.terminal_grade(row, account, amended, tape)

    def test_terminal_account_status(self):
        row, account, pack, tape = self.fixture("KXEARNINGSMENTIONAZO-26DEC08-TAXR")
        lv = account["no"]["live"]
        lv.update(
            exchange_status="canceled", filled=0.35, cost=0.2555, fees=0.001, pnl=None
        )
        result = follow.terminal_grade(row, account, pack, tape)
        self.assertEqual(result["no_net_cents"], follow.D("9.35"))
        lv["exchange_status"] = "resting"
        with self.assertRaisesRegex(ValueError, "terminal"):
            follow.terminal_grade(row, account, pack, tape)
        lv.update(exchange_status="rejected", filled=0, cost=0, fees=0)
        result = follow.terminal_grade(row, account, pack, tape)
        self.assertEqual(result["no_net_cents"], 0)
        account["no"]["ack"] = False
        with self.assertRaisesRegex(ValueError, "identity"):
            follow.terminal_grade(row, account, pack, tape)

    def test_guard_and_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp)
            for name in [
                "mention-accepted-pair/inputs.json.gz",
                "mention-accepted-pair/followthrough.json.gz",
                "mention-accepted-followthrough/registered.json",
            ]:
                p = main / "research/results/edge-forward" / name
                p.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.parent / name, p)
            rows = follow.read(main / follow.OUTPUT / "registered.json")["rows"]
            orders = []
            for r in rows:
                for s in ("yes", "no"):
                    leg = deepcopy(self.c[r["ticker"]][s])
                    if s == "no":
                        leg["live"]["order_id"] = "fixture-" + r["ticker"]
                    orders.append(leg)
            # An unrelated hypothetical new market is deliberately malformed beyond its name.
            orders.append(dict(ticker="OUTSIDE-UNIVERSE", rule="mention_no"))
            follow.save(main / "data/paper/mentions.json", dict(orders=orders))
            with (
                patch.object(follow, "datetime", BeforeDeadline),
                patch.object(
                    follow.Public, "get", side_effect=AssertionError("no GET permitted")
                ) as public,
            ):
                self.assertEqual(follow.refresh(main), "collecting")
                public.assert_not_called()
            status = follow.read(main / follow.OUTPUT / "status.json")
            self.assertEqual(
                (
                    status["target_terms"],
                    status["working_terms"],
                    status["missing_terms"],
                ),
                (22, 22, 0),
            )
            self.assertEqual(status["crossing_terms"], 2)
            self.assertFalse((main / follow.OUTPUT / "terminal.json").exists())
            with (
                patch.object(follow, "datetime", AfterDeadline),
                patch.object(
                    follow.Public, "get", side_effect=AssertionError("no GET permitted")
                ) as public,
            ):
                self.assertEqual(follow.refresh(main), "deadline_missing")
                public.assert_not_called()
                self.assertEqual(follow.refresh(main), "deadline_missing")
                public.assert_not_called()
            self.assertEqual(
                follow.read(main / follow.OUTPUT / "terminal.json")["missing_terms"], 22
            )
            self.assertNotIn("\\n", (main / follow.OUTPUT / "report.md").read_text())


if __name__ == "__main__":
    unittest.main()
