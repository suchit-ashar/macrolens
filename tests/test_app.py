"""Smoke test: every page and every country renders without an exception (uses real stored data)."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / "app" / "app.py")
DATA = Path(__file__).resolve().parent.parent / "data" / "clean"
PAGES = [":material/home: Overview", ":material/public: Countries", ":material/bar_chart: Indicators",
         ":material/compare_arrows: Compare", None, ":material/newspaper: Daily briefing"]  # [4]: Data sources, now linked from Compare
COUNTRIES = ["India", "United States", "Euro area", "China", "Japan", "United Kingdom", "France", "Germany"]

pytestmark = pytest.mark.skipif(not any(DATA.glob("*.parquet")), reason="no stored data")


def run(page: str, country: str) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["page"] = page
    at.session_state["country_pick"] = country
    return at.run()


@pytest.mark.parametrize("country", COUNTRIES)
def test_overview_each_country(country):
    at = run(PAGES[0], country)
    assert not at.exception, at.exception


@pytest.mark.parametrize("country", COUNTRIES)
def test_indicators_each_country(country):
    at = run(PAGES[2], country)
    assert not at.exception, at.exception


@pytest.mark.parametrize("page", [PAGES[1], PAGES[3], PAGES[5], ":material/grid_view: Sector Watch"])
def test_other_pages(page):
    at = run(page, "India")
    assert not at.exception, at.exception


MARKETS_PAGE = ":material/show_chart: Markets"


@pytest.mark.parametrize("country, heading", [("India", "India | <span>Markets"), ("United States", "United States | <span>Markets"),
                                              ("Japan", "India | <span>Markets")])
def test_markets_page_follows_the_country_picker_and_falls_back_to_india(country, heading):
    at = run(MARKETS_PAGE, country)
    assert not at.exception, at.exception
    assert any(heading in m.value for m in at.markdown)


MARKET_SECTIONS = {
    "India": [(":material/grid_view: Heatmap", "Market heatmap"), (":material/bar_chart: Sector performance", "Sector performance"),
              (":material/show_chart: Market overview", "Market overview"), (":material/swap_vert: Movers", "Movers"),
              (":material/currency_rupee: Rupee and commodities", "Rupee and commodities"),
              (":material/calendar_month: Calendar", "Economic calendar")],
    "United States": [(":material/grid_view: Heatmap", "Market heatmap"),
                      (":material/bar_chart: Sector performance", "Sector performance"),
                      (":material/show_chart: Market overview", "Market overview"), (":material/swap_vert: Movers", "Movers"),
                      (":material/calendar_month: Calendar", "Economic calendar")],
}


def run_markets(**state) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["page"] = MARKETS_PAGE
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def _headings(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


@pytest.mark.parametrize("country, label, heading",
                         [(c, label, heading) for c, rows in MARKET_SECTIONS.items() for label, heading in rows])
def test_every_markets_section_renders(country, label, heading):
    at = run_markets(mkt_country=country, mkt_section=label)
    assert not at.exception, at.exception
    text = _headings(at)
    assert f"{country} | <span>Markets" in text
    assert f"{heading}</div>" in text
    assert "Data from the official sources linked on each chart" not in " ".join(c.value for c in at.caption)


def test_markets_keeps_the_choice_when_a_selected_button_is_clicked_again():
    """A second click on a selected button clears a segmented control; the page must keep the last choice."""
    movers = ":material/swap_vert: Movers"
    at = run_markets(country_pick="United States", mkt_country="India", mkt_section=movers)
    assert "India | <span>Markets" in _headings(at)
    at.session_state["mkt_country"] = None   # what a second click on "India" does
    at.session_state["mkt_section"] = None   # and on "Movers"
    at.run()
    assert not at.exception, at.exception
    text = _headings(at)
    assert "India | <span>Markets" in text and "Movers</div>" in text
    assert at.session_state["mkt_country"] == "India" and at.session_state["mkt_section"] == movers


def test_markets_section_carries_over_between_countries_and_falls_back():
    movers, rupee = ":material/swap_vert: Movers", ":material/currency_rupee: Rupee and commodities"
    at = run_markets(mkt_country="India", mkt_section=movers)
    at.session_state["mkt_country"] = "United States"
    at.run()
    assert "United States | <span>Markets" in _headings(at) and "Movers</div>" in _headings(at)
    at = run_markets(mkt_country="India", mkt_section=rupee)   # the United States has no rupee section
    at.session_state["mkt_country"] = "United States"
    at.run()
    assert not at.exception, at.exception
    assert "Market heatmap</div>" in _headings(at)


def test_country_and_range_survive_a_visit_to_markets():
    """Markets hides the country and range selectors; the visitor's choices must still be there afterwards."""
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["page"] = PAGES[0]
    at.session_state["country_pick"] = "Japan"
    at.run()
    at.radio[0].set_value(MARKETS_PAGE).run()
    assert not at.exception, at.exception
    assert not at.selectbox, "the country and range selectors should not be drawn on Markets"
    at.radio[0].set_value(PAGES[0]).run()
    assert not at.exception, at.exception
    assert at.session_state["country_pick"] == "Japan"


@pytest.mark.parametrize("text, shown", [
    # Only the first clause (up to ";") is used, so "strength" in the second clause no longer blocks this one.
    ("Indian markets await the RBI's policy decision while US payrolls and Treasury yields set the global rates "
     "backdrop; US equities closed mixed, with selective technology strength and crude below $93.", True),
    ("Indian markets await the RBI's policy decision; US equities closed mixed and crude ended below $93.", True),
    ("Banking stocks lead rally as credit growth picks up", False),
    ("Strong Q2 loan growth is boosting investor sentiment", False),
    ("Good time to buy banks", False),
    ("", False),
    # Forward-looking and cause-and-effect language (Hawkeye, 9 Dec 2026), including the live 8 Dec summary.
    ("Global equities and Asian technology shares extend losses amid AI-sector concerns ahead of the Fed decision; "
     "Indian benchmarks had rebounded on Monday, led by IT, with GIFT Nifty indicating a modestly positive open.", False),
    ("Indian shares are likely to open higher", False),
    ("Markets will rise as the Fed cuts", False),
    ("Banks are set to extend gains", False),
    ("The Sensex fell due to weak IT shares", False),
    ("Analysts expect a rate cut", False),
    ("Bonds may rally", False),
    ("India's CPI for May was released on 12 June.", True),
    # Hawkeye's second list (9 Dec 2026): more cause and forecast words, and "May" as a verb.
    ("The Sensex rose as banks gained", False),
    ("Bond yields fell after the RBI decision", False),
    ("Shares slipped following the data", False),
    ("IT shares were hit by weak guidance", False),
    ("Lower crude helped oil marketers", False),
    ("Markets can recover", False),
    ("Inflation would ease", False),
    ("Economists anticipate a pause", False),
    ("US payrolls are due next week", False),
    ("May see a rate cut", False),
    ("The RBI kept the repo rate at 6.00% on 5 May 2027.", True),
    ("The Sensex closed lower on Tuesday.", True),
])
def test_insight_word_filter(text, shown):
    import importlib.util
    source = Path(APP).read_text(encoding="utf-8")
    block = source[source.index("INSIGHT_BLOCKED = "):source.index("def markets_insight_card")]
    ns = {"re": importlib.import_module("re")}
    exec(block, ns)  # the filter and its helper only, without running the whole app
    assert (ns["insight_summary"](text) is not None) is shown


def test_insight_shows_only_the_first_clause():
    import importlib
    source = Path(APP).read_text(encoding="utf-8")
    block = source[source.index("INSIGHT_BLOCKED = "):source.index("def markets_insight_card")]
    ns = {"re": importlib.import_module("re")}
    exec(block, ns)
    assert ns["insight_summary"]("The RBI raised the repo rate to 6.00%; analysts expect more hikes") == \
        "The RBI raised the repo rate to 6.00%."


@pytest.mark.parametrize("country, home", [("India", "India"), ("United States", "United States")])
def test_calendar_has_home_and_global_views(country, home):
    cal = ":material/calendar_month: Calendar"
    at = run_markets(mkt_country=country, mkt_section=cal)
    assert not at.exception, at.exception
    assert at.session_state["mkt_view"] == home
    at.session_state["mkt_view"] = "Global"
    at.run()
    assert not at.exception, at.exception
    assert any("Major releases and central-bank decisions" in m.value for m in at.markdown)
    at.session_state["mkt_view"] = None  # a second click on the selected view keeps it
    at.run()
    assert at.session_state["mkt_view"] == "Global"


def test_calendar_view_carries_over_between_countries():
    cal = ":material/calendar_month: Calendar"
    at = run_markets(mkt_country="India", mkt_section=cal)
    at.session_state["mkt_view"] = "Global"
    at.run()
    at.session_state["mkt_country"] = "United States"
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["mkt_view"] == "Global"  # Global stays Global
    at.session_state["mkt_view"] = "United States"
    at.run()
    at.session_state["mkt_country"] = "India"
    at.run()
    assert at.session_state["mkt_view"] == "India"  # the home view follows the country


def test_rupee_quote_shows_on_the_latest_briefing_only():
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["page"] = PAGES[5]
    at.run()
    assert not at.exception, at.exception
    if not any("Rupee: market quote" in m.value for m in at.markdown):
        pytest.skip("no briefing reachable in this environment")
    pick = next(s for s in at.selectbox if s.key == "brief_date")
    if len(pick.options) < 2:
        pytest.skip("only one briefing available")
    pick.set_value(pick.options[1]).run()
    assert not at.exception, at.exception
    assert not any("Rupee: market quote" in m.value for m in at.markdown)


def test_market_insights_card_shows_the_briefing_summary_and_opens_the_briefing():
    at = run_markets(mkt_country="India")
    assert not at.exception, at.exception
    if not any("Market insights" in m.value for m in at.markdown):
        pytest.skip("no briefing index reachable in this environment")
    at.button(key="mkt_read_more").click().run()
    assert not at.exception, at.exception
    assert at.session_state["page"] == ":material/newspaper: Daily briefing"


def test_markets_page_uses_no_broker_feeds_or_nse_symbols():
    """Legal conditions (5 Dec 2026): no forex/CFD broker price feeds; NSE data is not licensed for widgets."""
    import re
    source = Path(APP).read_text(encoding="utf-8")
    block = source[source.index("MARKETS = {"):source.index("def tv_widget")]
    block += source[source.index("def rupee_quote_box"):source.index("def brent_card")]  # the briefing's rupee quote
    symbols = set(re.findall(r'"([A-Z_]+):[A-Z0-9!_]+', block))
    assert symbols, "no symbols found in the MARKETS block"
    # BSE (exchange), FX_IDC (ICE Data Services, a composite feed), AMEX and NASDAQ (US-listed funds). Not TVC: its
    # gold and Brent symbols are CFD-based.
    assert symbols <= {"BSE", "FX_IDC", "AMEX", "NASDAQ"}, symbols
    # Sources named without a prefix: the heatmap's company list and the movers list's exchange.
    assert set(re.findall(r'"dataSource": "([^"]+)"', block)) == {"SENSEX", "SPX500"}
    assert set(re.findall(r'"exchange": "([^"]+)"', block)) == {"BSE", "US"}
    assert not re.search(r'"(NSE|NSEIX|NIFTY\w*)[":]', block), "NSE data is not licensed for these widgets"
    for banned in ("technical-analysis", "screener", "broker", "ideas"):
        assert f"embed-widget-{banned}" not in source


def test_data_sources_not_in_menu_but_linked_from_compare():
    at = run(PAGES[3], "India")
    assert not any("Data sources" in o for o in at.radio[0].options)
    at.button(key="open_sources").click().run()
    assert not at.exception, at.exception
    assert any("Data sources" in m.value for m in at.markdown)
    assert at.radio[0].value is None  # no menu item is highlighted while on Data sources
    at.button(key="close_sources").click().run()
    assert not at.exception, at.exception
    assert any("<h1>Compare</h1>" in m.value for m in at.markdown)
    # From Data sources, every menu item navigates, including Compare itself.
    for target, heading in [(PAGES[3], "<h1>Compare</h1>"), (PAGES[1], "<h1>Countries</h1>")]:
        at.button(key="open_sources").click().run()  # we are on Compare before each round
        assert any("Data sources" in m.value for m in at.markdown)
        at.radio[0].set_value(target).run()
        assert not at.exception, at.exception
        assert any(heading in m.value for m in at.markdown), target
