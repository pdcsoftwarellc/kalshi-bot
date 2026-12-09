from datetime import date

import pytest

from research.next_edges import claims_outcomes as c


def test_picks_advance_headline_and_checks_week_and_header():
    text = """TRANSMISSION OF MATERIALS IN THIS RELEASE IS EMBARGOED UNTIL 8:30 A.M. (Eastern) Thursday, June 12, 2025.
    SEASONALLY ADJUSTED DATA In the week ending June 7, the advance figure for seasonally adjusted initial claims was 230,000, an increase of 4,000 from the previous week's revised level. The 4-week moving average was 231,500.
    The advance number of actual initial claims under state programs was 194,000."""
    d, w = date(2025, 6, 12), date(2025, 6, 7)
    r = c.extract_dol(text, d, w)
    assert r["advance_claims"] == 230000 and r["embargo_et"].endswith("08:30:00-04:00")
    assert not c.extract_dol(text, d, date(2025, 5, 31))["matched"]
    assert not c.extract_dol(text.replace("Thursday", "Friday"), d, w)["matched"]
    assert not c.extract_dol(
        text.replace("seasonally adjusted initial claims", "unadjusted initial claims"),
        d,
        w,
    )["matched"]


def test_vintage_uses_only_exact_reference_date_and_exact_vintage():
    d, w = date(2025, 10, 2), date(2025, 9, 27)
    headers = b"observation_date,ICSA_20251002\n"
    assert c.extract_alfred(headers + b"2025-09-20,200000\n", d, w) is None
    assert c.extract_alfred(headers + b"2025-09-27,.\n", d, w) is None
    assert c.extract_alfred(headers + b"2025-09-27,200000\n", d, w) == 200000
    with pytest.raises(ValueError, match="header"):
        c.extract_alfred(headers.replace(b"20251002", b"20251120"), d, w)
    with pytest.raises(ValueError, match="future"):
        c.extract_alfred(headers + b"2025-10-04,201000\n", d, w)
