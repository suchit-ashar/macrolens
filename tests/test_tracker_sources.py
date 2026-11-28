"""Offline tests for the Macro Tracker fetchers: published figures are read as they are, nothing is calculated."""
from io import BytesIO

import pandas as pd
import pytest

from ingest import mospi, oea, rbi_credit


# ---------------- RBI sectoral credit: reading the published growth from release text ----------------
def test_current_growth_current_first():
    s = "Non-food bank credit grew by 19.1 per cent y-o-y as compared with 11.2 per cent a year ago."
    assert rbi_credit.current_growth(s) == 19.1


def test_current_growth_year_ago_first():
    s = "Credit to services decelerated from 20.5 per cent a year ago to 14.2 per cent."
    assert rbi_credit.current_growth(s) == 14.2


def test_current_growth_negative():
    assert rbi_credit.current_growth("Credit to industry contracted by (-) 1.3 per cent.") == -1.3


def test_parse_release_picks_each_sector():
    html = """<p>Date : Oct 30, 2026</p>
    <p>Non-food bank credit registered a y-o-y growth of 19.1 per cent as compared with 11.2 per cent a year ago.</p>
    <p>Credit to agriculture and allied activities grew by 19.5 per cent (y-o-y), compared with 8.9 per cent.</p>
    <p>Credit to industry grew by 19.5 per cent y-o-y, against 7.7 per cent a year ago.</p>
    <p>Credit to services sector grew by 28.3 per cent, compared with 9.9 per cent a year ago.</p>
    <p>Personal loans growth stood at 17.3 per cent y-o-y as against 11.5 per cent a year ago.</p>"""
    assert rbi_credit.parse_release(html) == {"non_food_credit": 19.1, "agriculture": 19.5, "industry": 19.5,
                                              "services": 28.3, "personal_loans": 17.3}


def test_parse_index_reads_month_and_prid():
    html = '<a href="BS_PressReleaseDisplay.aspx?prid=63891">Sectoral Deployment of Bank Credit – September 2026</a>'
    assert rbi_credit.parse_index(html) == [(63891, pd.Timestamp(2026, 9, 1).date())]


def test_release_missing_a_sector_stops_the_fetch(monkeypatch):
    """If RBI changes its wording (or serves a challenge page), fail loudly instead of skipping the month."""
    class FakeClient:
        def __init__(self, session=None):
            pass

        def index(self, year=None):
            return '<a href="x.aspx?prid=1">Sectoral Deployment of Bank Credit – September 2026</a>'

        def go(self, method, url, **kw):
            return "<p>Non-food bank credit registered a y-o-y growth of 19.1 per cent.</p>"

    monkeypatch.setattr(rbi_credit, "_Client", FakeClient)
    monkeypatch.setattr(rbi_credit, "_CACHE", {})
    with pytest.raises(rbi_credit.RbiCreditError, match="could not read"):
        rbi_credit.fetch("credit:services")


def test_retry_after_handles_null():
    from ingest import http

    class R:
        headers = {}

        def json(self):
            return {"retryAfter": None}
    assert http._retry_after(R()) == 60


def test_unknown_credit_series_rejected():
    with pytest.raises(rbi_credit.RbiCreditError):
        rbi_credit.fetch("credit:housing")


# ---------------- OEA core industries: published Growth (%) sheet ----------------
def _growth_workbook(base="2022-23") -> bytes:
    rows = [[f"Index of Eight Core Industries - Growth Rates (%) (Base Year {base}=100)", None, None],
            [None, None, None],
            ["Months", "Overall Index", "Steel"],
            ["Sep-26", 8.1, 5.6],
            ["Oct-26", 10.9, 7.3],
            ["Apr-Oct 2026-27", 6.0, 4.2]]
    buf = BytesIO()
    pd.DataFrame(rows).to_excel(buf, sheet_name="Growth (%)", header=False, index=False)
    return buf.getvalue()


def test_growth_sheet_keeps_months_only_and_values_as_published():
    wide = oea.parse_growth_sheet(_growth_workbook())
    assert list(wide["date"]) == [pd.Timestamp(2026, 9, 1), pd.Timestamp(2026, 10, 1)]
    assert list(wide["Steel"]) == [5.6, 7.3]


def test_growth_sheet_rejects_other_base():
    with pytest.raises(oea.OeaError):
        oea.parse_growth_sheet(_growth_workbook("2011-12"))


# ---------------- MoSPI IIP: names that contain "/" ----------------
def test_iip_name_with_slash_is_a_category(monkeypatch):
    monkeypatch.setattr(mospi, "_IIP_CACHE", {"filter": {"category": [
        {"category_name": "Infrastructure/ Construction Goods", "category_code": 7},
        {"category_name": "Electricity & Gas Supply", "category_code": 3}]}})
    rows = {7: [{"year": "2026", "month": "September", "growth_rate": "9.9", "sub_category": "", "base_year": "2022-23"}],
            3: [{"year": "2026", "month": "September", "growth_rate": "1.0", "sub_category": "", "base_year": "2022-23"},
                {"year": "2026", "month": "September", "growth_rate": "12.6", "sub_category": "Electricity",
                 "base_year": "2022-23"}]}
    monkeypatch.setattr(mospi, "_iip_category_rows", lambda code, session=None: rows[code])
    infra, _ = mospi.fetch("iip:Infrastructure/ Construction Goods", save_raw=False)
    elec, _ = mospi.fetch("iip:Electricity & Gas Supply/Electricity", save_raw=False)
    assert infra["value"].tolist() == [9.9] and elec["value"].tolist() == [12.6]


def test_iip_first_base_year_left_out(monkeypatch):
    monkeypatch.setattr(mospi, "_IIP_CACHE", {"filter": {"category": [{"category_name": "General", "category_code": 1}]}})
    rows = [{"year": "2023", "month": "April", "growth_rate": "2.1", "sub_category": "", "base_year": "2022-23"},
            {"year": "2024", "month": "April", "growth_rate": "5.0", "sub_category": "", "base_year": "2022-23"}]
    monkeypatch.setattr(mospi, "_iip_category_rows", lambda code, session=None: rows)
    df, _ = mospi.fetch("iip:General", save_raw=False)
    assert df["date"].tolist() == [pd.Timestamp(2024, 4, 1)]
