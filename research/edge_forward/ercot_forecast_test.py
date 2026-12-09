from datetime import date, datetime
from pathlib import Path
import json
from research.edge_forward.ercot_forecast import CT, evaluate_vintage, score, plan


def test_exclude_begun_hours_and_strict_threshold():
    day = date(2026, 12, 1)
    issued = datetime(2026, 12, 1, 6, 30, tzinfo=CT)
    proxy = datetime(2026, 12, 1, 7, 20, tzinfo=CT)
    rows = [
        {
            "DeliveryDate": "12/01/2026",
            "HourEnding": f"{h}:00",
            "DSTFlag": "N",
            "SystemTotal": "90000" if h <= 7 else "50500",
        }
        for h in range(1, 25)
    ]
    r = evaluate_vintage(rows, day, issued, proxy, 50000)
    assert r["first_included_hour_ending"] == 8 and r["forecast_peak_mw"] == "50500"
    assert not r["above_strike_plus_500"] and r["proxy_hour_forecast_mw"] is None
    assert (
        evaluate_vintage(rows[:-1], day, issued, proxy, 50000)["why"]
        == "missing projected remaining delivery hours"
    )


def test_pinned_forecast_selection_and_observations():
    out = Path(__file__).resolve().parents[1] / "results/edge-forward/ercot-forecast"
    a = plan(out)
    assert a == json.loads((out / "vintage-selection.json").read_bytes())
    x = [r for r in a["rows"] if r["doc"]]
    assert len(x) == 6 and len({r["doc"] for r in x}) == 6
    assert all(
        r["publication_lead_minutes"] == 50 and not r["before_market_open"] for r in x
    )
    summary, rows = score(out, a)
    assert summary["fixed_days"] == 32 and summary["exceeds_strike_plus_500"] == 6
    assert summary["forecast_for_entire_proxy_crossing_hour_identified"] == 0
