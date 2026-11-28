"""Sector Watch: the public data feed and the checks that stop wrong or advice-like AI commentary."""
import json

import pandas as pd
import pytest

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


# ---------------- regressions: bypasses found in QA (28 Nov 2026) ----------------
EXTERNAL = {"rows": [{"values": [{"value": 44.4}, {"value": 49.47}]}, {"values": [{"value": -6.7}, {"value": 1.7}]}]}
CORE = {"rows": [{"values": [{"value": v} for v in (3.2, 6.0, 5.0, 5.9, 8.2, 10.9)]},
                 {"values": [{"value": v} for v in (7.6, -3.8, 10.7, 23.1)]}]}


@pytest.mark.parametrize("text", [
    "Exports reached $9 bn.", "Imports were US$ 12 billion.", "Exports rose by 9 per cent.", "Exports rose 9 percent.",
    "Growth was 3 percentage points higher.", "Yields moved 10 bps.", "Growth is seen at 6–7% next year.",
    "Exports were Rs 1,23,456 crore.", "Growth was .5% lower."])
def test_invented_figures_with_units_are_rejected(text):
    assert sw.check_commentary(text, EXTERNAL), text


def test_near_miss_decimal_is_rejected():
    assert sw.check_commentary("Core output grew 10.94% in October.", CORE)  # 10.9 is published, 10.94 is not


def test_only_latest_periods_may_be_quoted():
    assert sw.check_commentary("Core output grew 10.9% in October.", CORE) == []
    assert sw.check_commentary("Core output grew 3.2% in October.", CORE)  # an older period's figure


def test_explicit_sign_must_match_published_sign():
    assert sw.check_commentary("Coal output rose 23.1% (+23.1%).", CORE) == []
    assert sw.check_commentary("Coal output was −23.1% lower.", CORE)


def test_policy_numbers_only_next_to_rbi_target_or_band():
    prices = {"rows": [{"values": [{"value": 6.09}]}]}
    assert sw.check_commentary("CPI inflation is 4% in Oct 2026.", prices, context_numbers=[2, 4, 6])
    assert sw.check_commentary("CPI inflation of 6.09% is above RBI's 4% target.", prices, context_numbers=[2, 4, 6]) == []


@pytest.mark.parametrize("text", [
    "Cement looks worth accumulating.", "Buying cement makes sense.", "Selling pressure on stocks rose.",
    "Investors may add exposure to metals.", "Steel looks attractive; favour cement.", "Go long steel.",
    "There is upside for banks.", "Banks should benefit.", "Nifty may rally.", "Equities could re-rate."])
def test_disguised_advice_is_rejected(text):
    assert any("advice" in p for p in sw.check_commentary(text, CORE)), text


def test_own_row_labels_and_economic_terms_are_allowed():
    assert sw.check_commentary("Foreign portfolio investment saw net outflows of $6.7 bn, and FPI flows turned "
                               "positive at $1.7 bn; investment demand looks firm.", EXTERNAL) == []
    assert sw.check_commentary("Capital goods output suggests firm investment.", CORE) == []
    assert sw.check_commentary("An FPI sell-off eased.", EXTERNAL) == []


@pytest.mark.parametrize("text", ["**Core output** grew 10.9%.", "- Core output grew 10.9%.", "Core output `10.9%`."])
def test_markdown_is_rejected(text):
    assert any("formatting" in p for p in sw.check_commentary(text, CORE))


def test_counts_and_years_are_allowed():
    assert sw.check_commentary("6 of 9 industries grew in 2026, the 3rd rise in a row.", CORE) == []


def test_latest_label_lists_each_latest_period_once():
    oct_, sep = pd.Timestamp(2026, 10, 1), pd.Timestamp(2026, 9, 1)
    assert sw.latest_label([(oct_, "monthly"), (oct_, "monthly")]) == "Oct 2026"
    assert sw.latest_label([(oct_, "monthly"), (sep, "monthly")]) == "Oct 2026 / Sep 2026"
    assert sw.latest_label([(pd.Timestamp(2026, 4, 1), "quarterly")]) == "Apr–Jun 2026"


def test_parse_commentary_handles_bom_and_crlf():
    parsed = sw.parse_commentary("﻿## Prices\r\nData month: Oct 2026\r\nInflation rose to 6.09%.\r\n")
    assert parsed["Prices"] == {"data_month": "Oct 2026", "text": "Inflation rose to 6.09%."}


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
