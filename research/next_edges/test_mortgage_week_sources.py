import gzip
import hashlib
import io
import json
from datetime import date
from pathlib import Path
from typing import ClassVar

from research.next_edges import mortgage_week_sources as m

WED = date(2026, 12, 2)
THU = date(2026, 12, 3)


def _mba_row(actual="7.28%", previous="7.38%", day="2026-12-02", ref="Nov/27"):
    return f"""<tr data-category="Mortgage Rate"><td>{day}</td><td>MBA 30-Year Mortgage Rate</td>
    <td id="reference">{ref}</td><td id="actual">{actual}</td><td id="previous">{previous}</td>
    <td>7.51%</td></tr>"""


def test_mba_calendar_only_reads_actual_on_matching_release_and_reference():
    b = _mba_row()
    assert m._calendar(b, WED)["current"] == "7.28"
    assert m._calendar(b, WED)["previous"] == "7.38"
    for invalid in [
        _mba_row(actual=""),
        _mba_row(actual="7.3%"),
        _mba_row(day="2026-12-09"),
        _mba_row(ref="Oct/27"),
        b + _mba_row(actual="7.50%"),
    ]:
        assert m._calendar(invalid, WED) is None


def test_issuer_conforming_not_jumbo_and_dates():
    text = """WASHINGTON, D.C. (December 2, 2026) — Weekly Mortgage Applications Survey for the week ending November 27, 2026.
    The average contract interest rate for 30-year fixed-rate mortgages with jumbo loan balances (greater than $832,750) decreased to 7.30 percent from 7.44 percent.
    The average contract interest rate for 30-year fixed-rate mortgages with conforming loan balances ($832,750 or less) decreased to 7.28 percent from 7.38 percent."""
    assert m._mba_issuer(text, WED)["current"] == "7.28"
    assert (
        m._mba_issuer(text.replace("decreased to 7.28", "increased to 7.28"), WED)
        is None
    )
    assert m._mba_issuer(text.replace("November 27", "November 20"), WED) is None
    assert m._mba_issuer(text, date(2026, 12, 9)) is None


def test_freddie_wording_and_dated_vintage_do_not_import_other_weeks():
    text = """The 15-year fixed-rate mortgage averaged 6.50% as of December 3, 2026.
    The <strong>30-year fixed-rate mortgage</strong>&nbsp;averaged 7.21% as of December 3, 2026."""
    assert m._freddie_current(text, THU)["rate"] == "7.21"
    assert m._freddie_current(text, date(2026, 12, 10)) is None
    assert m._freddie_current(text + text.replace("7.21%", "7.22%"), THU) is None
    csv = "observation_date,MORTGAGE30US_20261203\n2026-12-03,7.21\n"
    assert m._alfred(csv, THU)["rate"] == "7.21"
    assert m._alfred(csv.replace("_20261203", "_20261204"), THU) is None
    archive = """<strong>December 03, 2026</strong></p><table><thead><tr><th></th><th>30-Yr FRM</th><th>15-Yr FRM</th></tr></thead><tbody><tr><th>Average Rates</th><td>7.21%</td><td>6.50%</td></tr></tbody></table>"""
    assert m._freddie_table(archive, THU)["rate"] == "7.21"
    assert m._freddie_table(archive.replace("30-Yr", "15-Yr"), THU) is None


def test_excludes_holiday_and_outside_pilot_without_network(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "_request", lambda *args: 1 / 0)
    for d in [date(2026, 11, 25), date(2026, 11, 26), date(2026, 12, 17)]:
        assert m.observe_freddie(tmp_path, d) is None
        assert m.observe_mba(tmp_path, d) is None
    assert m.observe_freddie(tmp_path, WED) is None
    assert not m._allowed("https://www.freddiemac.com.evil.example/pmms")
    assert not m._allowed("https://user@www.freddiemac.com/pmms")
    assert not m._allowed("http://www.freddiemac.com/pmms")
    assert not m._allowed("https://www.freddiemac.com/login")


def test_pins_first_local_completed_get_and_content_hash(tmp_path, monkeypatch):
    payload = _mba_row().encode()

    class Reply(io.BytesIO):
        status = 200
        headers: ClassVar[dict] = {"Date": "Tue, 08 Dec 2026 20:00:00 GMT"}

        def geturl(self):
            return m.CALENDAR

    class Opener:
        def open(self, req, timeout):
            assert req.get_method() == "GET" and not req.has_header("Authorization")
            return Reply(payload)

    monkeypatch.setattr(m, "build_opener", lambda *a: Opener())
    row = m.observe_mba(tmp_path, THU)
    assert row["current"] == "7.28" and row["previous"] == "7.38"
    assert row["received"] >= row["sent"]

    rec = json.loads(Path(row["receipt_path"]).read_bytes())
    assert rec["status"] == 200 and rec["received"] == row["received"]
    assert (
        hashlib.sha256(gzip.decompress(Path(row["body_path"]).read_bytes())).hexdigest()
        == row["sha256"]
    )
    monkeypatch.setattr(m, "_request", lambda *args: 1 / 0)
    assert m.observe_mba(tmp_path, WED) == row
