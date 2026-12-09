"""Validate source coverage and report supplementary comparisons from the portable extract."""

from collections import Counter
from statistics import median

from research.edge_search_120.b_common import OUT, dump, load


def audit():
    observations = load(OUT / "weather-inputs.json.gz")
    quotes = load(OUT / "quote-inputs.json.gz")
    individual = load(OUT / "individual-candles.json.gz")
    earlier = load(OUT / "prior-weather-audit.json.gz")
    source_check = load(OUT / "awc-audit-inputs.json.gz")
    receipt = load(OUT / "receipt-inputs.json.gz")
    seen = {}
    for kind in ("B1", "B2"):
        counts = Counter()
        minutes = []
        old_quotes = {}
        for event, window in individual.items():
            w = observations[event]
            if w["kind"] != kind:
                continue
            at = window["decision"]
            ticker = window["ticker"]
            bat = quotes[event]["decision"].get(ticker)
            select = earlier[event]
            assert (at, ticker) == (w["decision"], quotes[event]["ticker"])
            assert (at, ticker) == (select["decision"], select["ticker"])
            counts["selected_confirmed"] += 1
            for variable, offset in (("decision", 0), ("arrival", 60)):
                item = next(
                    (b for b in window["bars"] if b["end"] == at + offset), None
                )
                if not offset:
                    assert bool(item) == bool(bat)
                    if bat:
                        assert (item["yes_bid"], item["yes_ask"], item["activity"]) == (
                            bat["bid"],
                            bat["ask"],
                            bat["active"],
                        )
                counts[variable + "_bars"] += bool(item)
                counts[variable + "_two_sided"] += bool(item and item["complete"])
                counts[variable + "_fresh_in_cap"] += bool(
                    item
                    and item["complete"]
                    and item["activity"]
                    and item["cost"] is not None
                    and item["cost"] <= 98
                )
            counts["windows_with_bar"] += bool(window["bars"])
            before = [b for b in window["bars"] if b["end"] < at]
            counts["windows_with_prior_bar"] += bool(before)
            counts["windows_with_prior_positive_yes_bid_high"] += any(
                (b["bid_high"] or 0) > 0 for b in before
            )
            counts["windows_with_prior_usable_weather_reports"] += (
                select["prior_usable"] > 0
            )
            first = select["earliest_prior_proof"]
            if first:
                minutes.append((select["primary"] - first["received"]) / 60)
            old = select["last_earlier_qualifying_quote"]
            if old:
                old_quotes[event] = {
                    "quote_minutes_before_decision": (at - old["end"]) / 60,
                    "quote_minutes_before_primary": (select["primary"] - old["end"])
                    / 60,
                    "no_ask": old["no_ask"],
                    "allin": old["cost"],
                    "no_spread": old["yes_ask"] - old["yes_bid"],
                    "prior_report_proof": bool(first),
                }
        seen[kind] = {
            "counts": dict(counts),
            "events_with_prior_weather_proof": len(minutes),
            "median_lead_minutes_if_already_public": median(minutes)
            if minutes
            else None,
            "earlier_fresh_incap_quotes": old_quotes,
        }
    out = {
        "later_individual_hour_archive": seen,
        "afternoon_bot_exact_products": len(receipt),
        "afternoon_bot_public_by_decision": sum(
            v["indexed"] <= observations[e]["decision"] for e, v in receipt.items()
        ),
        "dawn_later_independent_aviation_reception": sum(
            row["proven_available_by_D"] for row in source_check.values()
        ),
    }
    dump(OUT / "diagnostics.json", out)
    return out


if __name__ == "__main__":
    print(audit())
