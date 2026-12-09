import pytest

from research.next_edges.claims_sources import decode, identity, query


def cohort(
    ticker="KXJOBLESSCLAIMS-26DEC03", subtitle="For the week ending Nov 28, 2026"
):
    return identity({"event_ticker": ticker, "sub_title": subtitle})


def test_vintage_routing_and_holiday():
    row = cohort("KXJOBLESSCLAIMS-26NOV25", "For the week ending Nov 21, 2026")
    assert row["decision_et"] == "2026-11-24T10:00:00-05:00"
    assert (
        row["asof_date"] == "2026-11-23"
        and row["expected_previous_week_ending"] == "2026-11-14"
    )
    assert "vintage_date=2026-11-23%2C2026-11-23" in query(row)
    assert "coed=2026-11-20" in query(row)
    malformed = cohort("KXJOBLESSCLAIMS-25JUN12", "For the week ending Jun 12, 2025")
    assert not malformed["week_label_matches_release_calendar"]
    assert malformed["expected_previous_week_ending"] == "2025-05-31"


def test_unaligned_observations_remain_missing_and_stale_reported():
    header = "observation_date,ICSA_20261201,IC4WSA_20261201\n"
    older = header + "2026-11-14,200000,195000\n"
    row = decode(cohort(), older, {})
    assert (row["last_claims"], row["four_week"], row["weeks_older_than_expected"]) == (
        200000,
        195000,
        1,
    )
    missing = decode(cohort(), older + "2026-11-21,205000,\n", {})
    assert (
        missing["last_claims"] is None
        and missing["observed_last_claims_date"] == "2026-11-21"
    )


def test_disallows_target_rows_and_mixed_vintages():
    header = "observation_date,ICSA_20261201,IC4WSA_20261201\n"
    with pytest.raises(ValueError, match="different vintage"):
        decode(cohort(), header.replace("IC4WSA_20261201", "IC4WSA_20261208"), {})
    with pytest.raises(ValueError, match="target"):
        decode(cohort(), header + "2026-11-28,190000,195000\n", {})
