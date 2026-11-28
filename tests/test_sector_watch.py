"""Sector Watch: the public data feed and the checks that stop wrong or advice-like AI commentary."""
import json

import pandas as pd

from analytics import sector_watch as sw

SECTION = {"rows": [{"values": [{"value": 8.2}, {"value": 10.9}]},
                    {"values": [{"value": -12.2}, {"value": 26.4}]}]}


def test_commentary_with_published_numbers_passes():
    text = ("Core output growth quickened to 10.9% in Oct 2026 from 8.2%, the third rise in a row. "
            "Iron ore (+26.4%) led, while fertilisers (−12.2%) stayed lower than a year earlier; 6 of 9 industries grew.")
    assert sw.check_commentary(text, SECTION) == []


def test_rounded_quote_of_a_published_figure_passes():
    assert sw.check_commentary("Inflation rose to 6.1% in October.", {"rows": [{"values": [{"value": 6.09}]}]}) == []


def test_invented_number_is_rejected():
    problems = sw.check_commentary("Core output grew 11.5% in October.", SECTION)
    assert problems and "11.5" in problems[0]


def test_advice_words_are_rejected():
    assert any("advice" in p for p in sw.check_commentary("A good time to buy cement stocks.", SECTION))
    assert any("advice" in p for p in sw.check_commentary("This creates an opportunity in metals.", SECTION))


def test_context_numbers_allowed_only_where_given():
    text = "CPI inflation of 6.09% is above the top of RBI's 2–6% band and its 4% target."
    prices = {"rows": [{"values": [{"value": 6.09}]}]}
    assert sw.check_commentary(text, prices, context_numbers=[2, 4, 6]) == []
    assert sw.check_commentary(text, prices) != []


def test_parse_commentary_reads_sections_and_data_month():
    md = """# Sector Watch commentary
Feed: 2026-11-28T05:00:00+00:00

## Industry output
Data month: Oct 2026
Core output growth quickened to 10.9%.

## GDP
Data month: Apr-Jun 2026
Growth slowed to 7.8%.
"""
    parsed = sw.parse_commentary(md)
    assert parsed["Industry output"] == {"data_month": "Oct 2026", "text": "Core output growth quickened to 10.9%."}
    assert parsed["GDP"]["data_month"] == "Apr–Jun 2026"  # hyphen normalised to the site's en dash


def test_parse_commentary_skips_sections_without_data_month():
    assert sw.parse_commentary("## Prices\nInflation rose.\n") == {}


def test_feed_contains_only_stored_values(tmp_path):
    clean = tmp_path / "clean"
    clean.mkdir()
    pd.DataFrame({"date": pd.to_datetime(["2026-09-01", "2026-10-01"]), "value": [8.2, 10.9],
                  "fetched_at": ["2026-11-20T00:00:00+00:00"] * 2}).to_parquet(clean / "in_core_overall_yoy.parquet")
    registry = {"in_core_overall_yoy": {"frequency": "monthly", "source": "OEA, DPIIT", "unit": "percent"}}
    out = sw.write_feed(clean, registry, tmp_path / "feed.json")
    feed = json.loads(out.read_text(encoding="utf-8"))
    sec = feed["sections"][0]
    assert sec["title"] == "Industry output" and sec["data_month"] == "Oct 2026"
    assert sec["rows"][0]["values"] == [{"period": "Sep 2026", "value": 8.2}, {"period": "Oct 2026", "value": 10.9}]
