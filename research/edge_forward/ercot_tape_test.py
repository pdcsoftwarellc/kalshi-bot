from datetime import datetime, timezone
from research.edge_forward.ercot_tape import metrics, windows, pages


def test_clock_and_close_are_strict_boundaries():
    def dt(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat()

    r = {"open": dt(1), "clock": dt(3601), "close": dt(9000)}
    assert windows(1, r) == ["lifetime", "prior", "prior_60m"]
    assert windows(3601, r) == ["lifetime", "latency"]
    assert windows(3661, r) == ["lifetime", "latency"]
    assert "post_10s" in windows(3671, r)
    assert "post_10s" not in windows(3671.001, r)
    assert "post_5m" in windows(3961, r)
    assert "post_60m" in windows(7261, r)
    assert windows(9000, r) == ["lifetime", "outside_session"]


def test_block_fraction_and_aggressor_accounting():
    def trade(size, who, block=False, inside=True):
        return {
            "contracts": size,
            "aggressor": who,
            "block": block,
            "within_cap": inside,
        }

    m = metrics(
        [
            trade(".6", "yes"),
            trade(".5", "no"),
            trade("3", "yes", True),
            trade("4", "no", inside=False),
            trade("9", "no", None),
        ]
    )
    assert m["all_qty"] == "17.1" and m["lit_qty"] == "5.1" and m["cap_qty"] == "1.1"
    assert (
        m["cap_whole_prints"] == 0
        and m["cap_yes_qty"] == "0.6"
        and m["cap_no_qty"] == "0.5"
    )
    assert m["block_qty"] == "3" and m["unclassified_block"] == 1


def test_paginate_empty_final():
    class A:
        def get(self, path, params):
            if "cursor" not in params:
                return {"trades": [1], "cursor": "next"}
            return {"trades": [], "cursor": ""}

    rows, refs = pages(A(), "/markets/trades", {"ticker": "fixed"}, "trades")
    assert rows == [1] and len(refs) == 2


def test_snapshotted_receipts_reconcile_independently():
    from pathlib import Path
    import gzip, json, base64
    from decimal import Decimal

    p = Path(__file__).resolve().parents[1] / "results/edge-forward/ercot-tape"
    captured = json.loads(gzip.decompress((p / "public-tape.json.gz").read_bytes()))
    cohort = json.loads((p / "fixed-cohort.json").read_bytes())["rows"]
    snap = {}
    for receipt in captured["requests"].values():
        if receipt["path"] != "/markets/trades":
            continue
        payload = json.loads(base64.b64decode(receipt["raw"]))
        assert receipt["http"] == 200 and not payload["cursor"]
        snap[receipt["params"]["ticker"]] = payload["trades"]
    assert len(snap) == len(cohort) == 32
    post = 0
    for r in cohort:
        trades = snap[r["ticker"]]
        assert sum((Decimal(t["count_fp"]) for t in trades), Decimal(0)) == Decimal(
            r["market_volume_fp"]
        )
        for t in trades:
            assert (
                t["yes_price_dollars"],
                t["taker_outcome_side"],
                t["is_block_trade"],
            ) == ("0.9900", "yes", False)
            since = datetime.fromisoformat(t["created_time"]) - datetime.fromisoformat(
                r["clock"]
            )
            post += since.total_seconds() > 60 and datetime.fromisoformat(
                t["created_time"]
            ) < datetime.fromisoformat(r["close"])
    assert sum(map(len, snap.values())) == 47 and post == 7
