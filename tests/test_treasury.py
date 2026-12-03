from datetime import date

import pandas as pd
import pytest

from ingest import treasury

NOMINAL = ('Date,"1 Mo","2 Yr","10 Yr","30 Yr"\n'
           "11/20/2026,4.19,4.63,4.92,5.31\n11/19/2026,4.20,4.76,5.04,5.40\n")
REAL = 'Date,"5 YR","10 YR"\n11/20/2026,2.53,2.77\n'


def test_parse_sorted_by_date():
    df = treasury.parse_csv(NOMINAL, "10 Yr")
    assert list(df["date"]) == [pd.Timestamp("2026-11-19"), pd.Timestamp("2026-11-20")]
    assert df["value"].tolist() == [5.04, 4.92]


def test_column_names_case_insensitive():
    assert treasury.parse_csv(REAL, "10 yr")["value"].tolist() == [2.77]


def test_missing_column_raises():
    with pytest.raises(treasury.TreasuryError):
        treasury.parse_csv(NOMINAL, "7 Yr")


def test_two_digit_years_in_older_files():
    df = treasury.parse_csv('Date,"10 Yr"\n01/02/90,7.94\n12/31/99,6.45\n', "10 Yr")
    assert list(df["date"]) == [pd.Timestamp("1990-01-02"), pd.Timestamp("1999-12-31")]


def test_unreadable_dates_raise():
    with pytest.raises(treasury.TreasuryError):
        treasury.parse_csv('Date,"10 Yr"\n2026-12-02,5.07\n', "10 Yr")


def test_incomplete_manifest_raises(monkeypatch):
    monkeypatch.setattr(treasury, "get", lambda url, session=None: Resp(data={"complete": False, "artifacts": []}))
    with pytest.raises(treasury.TreasuryError):
        treasury.fetch("nominal:10 Yr", since=date(2026, 11, 1))


def test_implausible_value_raises():
    with pytest.raises(treasury.TreasuryError):
        treasury.parse_csv('Date,"10 Yr"\n11/20/2026,49.2\n', "10 Yr")


D = treasury.ARCHIVE_DIR
MANIFEST = {"complete": True, "artifacts": [
    {"path": "/api/rates/current.json"},
    {"path": D + "par-yield-curve-rates-1990-1999.csv"},
    {"path": D + "par-yield-curve-rates-2025.csv"},
    {"path": D + "par-yield-curve-rates-2026.xml"},
    {"path": D + "par-yield-curve-rates-2026.csv"},
    {"path": D + "par-real-yield-curve-rates-2003-2009.csv"},
    {"path": D + "par-real-yield-curve-rates-2026.csv"},
]}


class Resp:
    def __init__(self, text="", data=None):
        self.text, self._data = text, data

    def json(self):
        return self._data


def fake_get_factory(calls, body):
    def fake_get(url, session=None):
        calls.append(url)
        if url == treasury.MANIFEST:
            return Resp(data=MANIFEST)
        return Resp(body if "2026" in url else "")
    return fake_get


def test_archive_files_pick_curve_and_years():
    nominal = treasury.archive_files(MANIFEST, "nominal", 2025)
    assert nominal == [D + "par-yield-curve-rates-2025.csv", D + "par-yield-curve-rates-2026.csv"]
    assert treasury.archive_files(MANIFEST, "nominal", 1995)[0].endswith("1990-1999.csv")  # range files count
    assert treasury.archive_files(MANIFEST, "real", 2026) == [D + "par-real-yield-curve-rates-2026.csv"]


def test_archive_files_missing_raises():
    with pytest.raises(treasury.TreasuryError):
        treasury.archive_files(MANIFEST, "real", 2027)
    with pytest.raises(treasury.TreasuryError):
        treasury.archive_files({"artifacts": []}, "nominal", 2026)


def test_new_year_before_new_file_still_works(monkeypatch):
    calls = []
    monkeypatch.setattr(treasury, "get", fake_get_factory(calls, NOMINAL))
    df, _ = treasury.fetch("nominal:2 Yr", since=date(2026, 12, 31), today=date(2027, 1, 2))
    assert calls == [treasury.MANIFEST, treasury.SITE + D + "par-yield-curve-rates-2026.csv"]


def test_fetch_only_years_since_last_date(monkeypatch):
    calls = []
    monkeypatch.setattr(treasury, "get", fake_get_factory(calls, NOMINAL))
    df, meta = treasury.fetch("nominal:2 Yr", since=date(2026, 11, 19), today=date(2026, 11, 23))
    assert calls == [treasury.MANIFEST, treasury.SITE + D + "par-yield-curve-rates-2026.csv"]
    assert df["value"].tolist() == [4.76, 4.63] and meta["last_updated"] == "2026-11-20"


def test_real_curve_url(monkeypatch):
    seen = []
    monkeypatch.setattr(treasury, "get", fake_get_factory(seen, REAL))
    treasury.fetch("real:10 YR", since=date(2026, 1, 2), today=date(2026, 11, 23))
    assert seen[1].endswith("par-real-yield-curve-rates-2026.csv")
