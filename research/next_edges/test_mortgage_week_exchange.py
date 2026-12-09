import gzip
import hashlib
import tempfile
import time
import unittest
from email.utils import formatdate
from pathlib import Path
from unittest.mock import patch

import httpx

from research.edge_forward.nba_rules import taker_fee
from research.next_edges import mortgage_week_exchange as ex

TICKER = ex.EVENT + "-T7.21"


def direct(ticker=TICKER, yes=None, no=None):
    return {
        "orderbooks": [
            {
                "ticker": ticker,
                "orderbook_fp": {"yes_dollars": yes or [], "no_dollars": no or []},
            }
        ]
    }


def market(floor="7.21", ticker=None):
    t = ticker or ex.EVENT + "-T" + floor
    return {
        "ticker": t,
        "event_ticker": t.rsplit("-", 1)[0],
        "floor_strike": float(floor),
        "market_type": "binary",
        "strike_type": "greater",
        "status": "active",
        "open_time": "2026-12-04T12:00:00Z",
        "close_time": "2026-12-10T16:59:00Z",
        "rules_primary": "If the Freddie Mac 30-year fixed rate is above " + floor,
        "rules_secondary": "Based on its first published value.",
    }


class ExchangeTests(unittest.TestCase):
    def test_exact_ticker_and_decimal_sizes(self):
        book = ex.decode_book(
            direct(yes=[[".59", "15"], [".6025", ".68"]], no=[[".141", "50.01"]]),
            TICKER,
        )
        self.assertEqual(
            [book[k] for k in ("yes_bid", "yes_ask", "no_bid", "no_ask")],
            ["60.25", "85.9", "14.1", "39.75"],
        )
        self.assertEqual(
            [
                book[k]
                for k in ("yes_bid_size", "yes_ask_size", "no_bid_size", "no_ask_size")
            ],
            ["0.68", "50.01", "50.01", "0.68"],
        )
        for payload in (
            direct(ticker=ex.EVENT + "-T7.22"),
            {"orderbooks": []},
            direct(yes=[[".61", "2"], [".61", "2"]]),
            direct(no=[[".07", "NaN"]]),
        ):
            with self.assertRaises((ValueError, ArithmeticError)):
                ex.decode_book(payload, TICKER)

    def test_observed_absence_and_crossing(self):
        empty = ex.decode_book(direct(), TICKER)
        self.assertEqual(empty["book_status"], "empty")
        self.assertIsNone(empty["yes_ask"])
        self.assertEqual(empty["yes_ask_size"], "0")
        one = ex.decode_book(direct(yes=[[".21", "0.20"]]), TICKER)
        self.assertEqual(
            (one["book_status"], one["valid"], one["no_ask"], one["no_ask_size"]),
            ("only_yes_bid", False, "79", "0.2"),
        )
        self.assertEqual(one["no_bid_size"], "0")
        other = ex.decode_book(direct(no=[[".14", "1"]]), TICKER)
        self.assertEqual(
            (other["book_status"], other["yes_ask"], other["yes_ask_size"]),
            ("only_no_bid", "86", "1"),
        )
        crossed = ex.decode_book(direct(yes=[[".50", "1"]], no=[[".51", "1"]]), TICKER)
        self.assertEqual(
            (crossed["valid"], crossed["book_status"]), (False, "locked_or_crossed")
        )

    def test_cache_age_and_protocol_window(self):
        h = {"Date": formatdate(1700000000, usegmt=True)}
        self.assertIsNone(ex.freshness(h, 1700000000, 1700000007, 7, 10))
        self.assertIsNotNone(
            ex.freshness({**h, "Age": "1"}, 1700000000, 1700000001, 1, 10)
        )
        self.assertIsNotNone(ex.freshness(h, 1700000100, 1700000101, 1, 10))
        self.assertIsNotNone(ex.freshness({}, 1700000000, 1700000001, 1, 10))
        self.assertIsNotNone(ex.freshness(h, 1700000000, 1700000011, 11, 10))

    def test_hashed_receipt_recovery_and_terminal_failures(self):
        client = httpx.Client
        calls = []

        def handler(req):
            calls.append(req)
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.url.path, "/trade-api/v2/markets/orderbooks")
            self.assertEqual(req.url.params["tickers"], TICKER)
            self.assertFalse("Authorization" in req.headers)
            return httpx.Response(
                200,
                json=direct(yes=[[".4", "1"]], no=[[".3", "2"]]),
                headers={"Date": formatdate(time.time(), usegmt=True)},
            )

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(
                ex.httpx,
                "Client",
                side_effect=lambda **kw: client(
                    transport=httpx.MockTransport(handler), **kw
                ),
            ),
        ):
            a = ex.get_book(td, TICKER, "decision")
            self.assertTrue(a["valid"])
            self.assertEqual(a["yes_ask"], "70")
            ref = a["refs"][0]
            root = Path(td) / "exchange-receipts"
            self.assertEqual(
                hashlib.sha256((root / ref["receipt_file"]).read_bytes()).hexdigest(),
                ref["receipt_sha256"],
            )
            raw = gzip.decompress((root / ref["body_file"]).read_bytes())
            self.assertEqual(hashlib.sha256(raw).hexdigest(), ref["body_sha256"])
            (root / a["stage_file"]).unlink()
            self.assertEqual(ex.recover_book(td, TICKER, "decision"), a)
            self.assertEqual(ex.get_book(td, TICKER, "decision"), a)
            self.assertEqual(len(calls), 1)
            with self.assertRaises(ex.ReceiptError):
                ex.get_book(td, ex.EVENT + "-T7.22", "decision")

    def test_only_transport_failure_can_retry(self):
        client = httpx.Client
        for mode, expected in [
            ("transport_error", "two_sided"),
            ("http_error", "http_error"),
            ("stale_http", "stale_http"),
            ("malformed", "malformed"),
        ]:
            calls = []

            def handler(req, mode=mode, calls=calls):
                calls.append(True)
                if len(calls) == 1:
                    if mode == "transport_error":
                        raise httpx.ReadTimeout("timeout", request=req)
                    if mode == "http_error":
                        return httpx.Response(503)
                    if mode == "malformed":
                        return httpx.Response(
                            200,
                            json=direct(ticker="WRONG"),
                            headers={"Date": formatdate(time.time(), usegmt=True)},
                        )
                return httpx.Response(
                    200,
                    json=direct(yes=[[".4", "1"]], no=[[".3", "1"]]),
                    headers={
                        "Age": "3" if mode == "stale_http" else "0",
                        "Date": formatdate(time.time(), usegmt=True),
                    },
                )

            with (
                tempfile.TemporaryDirectory() as tmp,
                patch.object(
                    ex.httpx,
                    "Client",
                    side_effect=lambda **kw: client(
                        transport=httpx.MockTransport(handler), **kw
                    ),
                ),
            ):
                first = ex.get_book(tmp, TICKER, "D")
                second = ex.get_book(tmp, TICKER, "D")
                self.assertEqual(first["book_status"], mode)
                self.assertEqual(second["book_status"], expected)
                self.assertEqual(len(calls), 2 if mode == "transport_error" else 1)
                self.assertEqual(ex.recover_book(tmp, TICKER, "D"), second)
                if not first["valid"]:
                    self.assertIsNone(first["yes_ask_size"])

    def test_selection_pagination_event_override_and_immutable_deadline(self):
        close = ex.DECISION
        calls = []

        def query(raw, stage, path, params):
            calls.append((path, dict(params)))
            rr = {
                "path": path,
                "received": close - 270,
                "sent": close - 271,
                "quality": "ok",
                "error": None,
            }
            if path == "/markets":
                upcoming = market("7.21")
                upcoming["open_time"] = "2026-12-09T15:01:00Z"
                return rr, {
                    "cursor": "p2" if "cursor" not in params else "",
                    "markets": [market("7.22"), upcoming]
                    if "cursor" not in params
                    else [market("7.20")],
                }
            if path == "/series/" + ex.SERIES:
                return rr, {
                    "series": {
                        "ticker": ex.SERIES,
                        "fee_type": "quadratic",
                        "fee_multiplier": 1,
                    }
                }
            if path == "/series/fee_changes":
                return rr, {"series_fee_change_arr": []}
            if path == "/events/fee_changes":
                return rr, {
                    "event_fee_changes": [
                        {
                            "event_ticker": ex.EVENT,
                            "scheduled_ts": "2026-12-01T00:00:00Z",
                            "fee_multiplier_override": 2,
                        },
                        {"event_ticker": ex.SERIES + "-26DEC03"},
                    ]
                }
            raise AssertionError(path)

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(ex, "get", side_effect=query),
            patch.object(ex.time, "time", return_value=close - 270),
        ):
            sel = ex.select_market(td, close, "7.21")
            self.assertEqual((sel["strike"], sel["board_size"]), ("7.2", 3))
            self.assertEqual(len(sel["fee_info"]["overrides"]), 1)
            self.assertEqual(taker_fee(sel["fee_info"], sel["market"], close, 50), 3.5)
            self.assertEqual(calls[1][1]["cursor"], "p2")
            with self.assertRaises(ValueError):
                ex.select_market(td, close, ".0721")
        with (
            patch.object(ex.time, "time", return_value=close),
            patch.object(ex, "get", side_effect=AssertionError("late network access")),
            self.assertRaises(ex.ReceiptError),
        ):
            ex.select_market(td, close, 7.21)

    def test_settlement_tiers_pending_missing_and_fractional(self):
        ticker = "KX30YMORTW-26SEP17-T6.55"
        now = ex.DECISION - 86400

        def response(raw, stage, path):
            ref = {
                "path": path,
                "quality": "ok",
                "received": now,
                "sent": now - 1,
                "error": None,
                "http_status": 200,
            }
            if path == "/historical/cutoff":
                return ref, {"market_settled_ts": "2026-10-09T00:00:00Z"}
            if path == "/historical/markets/" + ticker:
                return {
                    **ref,
                    "http_status": 404,
                    "quality": "http_error",
                    "error": "HTTP 404",
                }, None
            if path == "/markets/" + ticker:
                m = market("6.55", ticker)
                m.update(
                    status="finalized",
                    settlement_ts="2026-10-10T00:00:00Z",
                    settlement_value_dollars=".4625",
                )
                return ref, {"market": m}
            if path == "/markets/" + TICKER:
                return ref, {"market": market()}
            raise AssertionError(path)

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(ex, "get", side_effect=response),
        ):
            m = ex.get_settlement(td, ticker)
            self.assertEqual(m["market"]["settlement_value_dollars"], ".4625")
            self.assertEqual(
                [r["path"] for r in m["refs"]],
                [
                    "/historical/cutoff",
                    "/historical/markets/" + ticker,
                    "/markets/" + ticker,
                ],
            )
            self.assertIsNone(ex.get_settlement(td, TICKER))
            self.assertEqual(
                len(
                    list(
                        (Path(td) / "exchange-receipts/stages/settlement").glob(
                            "*.json"
                        )
                    )
                ),
                2,
            )


if __name__ == "__main__":
    unittest.main()
