"""India Sector Watch: section definitions, the public data feed, and checks on the AI-written commentary.

Owner's rules (28 Nov 2026): every figure is exactly what the source published (MacroLens calculates nothing),
and no investment advice. The AI commentary is written outside MacroLens (the owner's ChatGPT scheduled task)
from the feed below, saved to briefings/sector-watch.md on the claude/briefings branch, and shown on the site
only if it passes `check_commentary`: every number it quotes must be a published figure in that section's
feed, no advice words, and it must be about the latest data month. Otherwise the site shows the rule-based facts.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

SECTIONS = [
    {"title": "Bank credit by sector",
     "sub": "RBI, Sectoral Deployment of Bank Credit. From Jul 2023 to Jun 2025, RBI's growth rates exclude the "
            "impact of the HDFC merger.", "kind": "growth",
     "headline": True, "signed": True,
     "rows": [("in_credit_non_food_yoy", "Non-food credit (total)"), ("in_credit_agriculture_yoy", "Agriculture"),
              ("in_credit_industry_yoy", "Industry"), ("in_credit_services_yoy", "Services"),
              ("in_credit_personal_yoy", "Personal loans")],
     "credit": "Source: Reserve Bank of India, monthly press releases \"Sectoral Deployment of Bank Credit\". "
               "Reproduced without modification; not endorsed by RBI. From Jul 2023 to Jun 2025 RBI's growth rates "
               "exclude the impact of the HDFC merger."},
    {"title": "Industry output", "sub": "Index of Core Industries, Office of the Economic Adviser (DPIIT)",
     "kind": "growth", "headline": True, "signed": True,
     "rows": [("in_core_overall_yoy", "All core industries"), ("in_core_coal_yoy", "Coal"),
              ("in_core_crude_oil_yoy", "Crude oil"), ("in_core_natural_gas_yoy", "Natural gas"),
              ("in_core_refinery_yoy", "Refinery products"), ("in_core_fertilizers_yoy", "Fertilisers"),
              ("in_core_steel_yoy", "Steel"), ("in_core_cement_yoy", "Cement"),
              ("in_core_electricity_yoy", "Electricity"), ("in_core_iron_ore_yoy", "Iron ore")],
     "credit": "Source: Office of the Economic Adviser, DPIIT, Ministry of Commerce & Industry, Government of India: "
               "Index of Core Industries (base 2022-23). The latest month is provisional. Values reproduced "
               "unchanged; not endorsed by OEA/DPIIT."},
    {"title": "Industrial production by sector", "sub": "Index of Industrial Production (IIP), MoSPI",
     "kind": "growth", "headline": True, "signed": True,
     "rows": [("in_iip_general_yoy", "IIP, general"), ("in_iip_mining_yoy", "Mining"),
              ("in_iip_manufacturing_yoy", "Manufacturing"), ("in_iip_electricity_yoy", "Electricity and gas supply")],
     "credit": "Source: National Statistics Office, Ministry of Statistics and Programme Implementation (MoSPI), "
               "Government of India: Index of Industrial Production (base 2022-23), via api.mospi.gov.in. The latest "
               "month is a quick estimate, revised later. Values reproduced unchanged; layout by MacroLens; not "
               "endorsed by NSO/MoSPI."},
    {"title": "Industrial production by use", "sub": "Index of Industrial Production (IIP), MoSPI: use-based groups",
     "kind": "growth", "headline": False, "signed": True,
     "rows": [("in_iip_primary_yoy", "Primary goods"), ("in_iip_capital_yoy", "Capital goods"),
              ("in_iip_intermediate_yoy", "Intermediate goods"), ("in_iip_infra_yoy", "Infra and construction goods"),
              ("in_iip_cons_durables_yoy", "Consumer durables"), ("in_iip_cons_nondurables_yoy", "Consumer non-durables")],
     "credit": "Source: National Statistics Office, MoSPI, Government of India: Index of Industrial Production (base "
               "2022-23), use-based classification, via api.mospi.gov.in. Values reproduced unchanged; not endorsed "
               "by NSO/MoSPI."},
    {"title": "Prices", "sub": "Consumer Price Index, MoSPI", "kind": "growth", "headline": True, "signed": False,
     "rows": [("in_cpi_inflation", "CPI inflation"), ("in_food_inflation", "Food and beverages inflation")],
     "credit": "Source: National Statistics Office, MoSPI, Government of India: Consumer Price Index (base 2024). "
               "Values reproduced unchanged; not endorsed by NSO/MoSPI.",
     "context_numbers": [2, 4, 6]},  # RBI's 4% target and 2-6% tolerance band (published policy, not data)
    {"title": "GDP", "sub": "National Accounts, MoSPI (quarterly)", "kind": "growth", "headline": True,
     "signed": True, "rows": [("in_gdp_growth", "Real GDP"), ("in_gdp_growth_nominal", "Nominal GDP")],
     "credit": "Source: National Statistics Office, MoSPI, Government of India: National Accounts (base 2022-23). "
               "Values reproduced unchanged; not endorsed by NSO/MoSPI."},
    {"title": "External and jobs", "sub": "Ministry of Commerce & Industry (trade), RBI (balance of payments), MoSPI (jobs)", "kind": "level", "headline": False,
     "signed": False,
     "rows": [("in_merch_exports", "Merchandise exports"), ("in_merch_imports", "Merchandise imports"),
              ("in_fdi_india_net", "FDI into India, net"), ("in_fpi_net", "Foreign portfolio investment, net"),
              ("in_current_account", "Current account balance"), ("in_unemployment", "Unemployment rate (PLFS)")],
     "credit": "Sources: Ministry of Commerce & Industry (trade); Reserve Bank of India (balance of payments); "
               "National Statistics Office, MoSPI (PLFS). Values reproduced unchanged; not endorsed by the sources."},
]
FEED_PERIODS = 13   # a year of context for the AI ("highest in the last year")
CHECK_PERIODS = 3   # but the numbers it may quote come from each row's latest 3 periods only
AI_COMMENTARY_ENABLED = True  # off switch for the Sector Watch AI text (edit, commit, deploy); the briefing is separate

# Words that read as investment advice (SEBI research-analyst / finfluencer rules): the commentary is rejected.
# Plain economics stays allowed: "investment" (a GDP term), "favourable base effect", "upside/downside risks",
# "returns to its earlier pace", "shares of/in", "exit from contraction", "avoid double counting".
# Row labels that contain a listed word ("Foreign portfolio investment") are removed before the scan.
ADVICE_WORDS = re.compile(
    r"\b(buy\w*|sell(?!-off)\w*|invest(s|ed|ing|ors?)?\b|opportunit\w*|recommend\w*|(target )?price targets?|"
    r"target price|outperform\w*|underperform\w*|overweight|underweight|stocks?|shares\b(?!\s+(of|in)\b)|"
    r"equit(y|ies)|nifty|sensex|bullish|bearish|rall(y|ies)|(?<!to the )(up|down)side\b(?!\s+risks?)|positive for|"
    r"negative for|beneficiar\w*|should benefit|stand to (gain|benefit)|winners?|losers?|accumulat\w*|"
    r"returns? (on|from)\b|mutual funds?|ipos?|exposure|attractive|favou?r(s|ed|ing)?\b|go (long|short)|"
    r"stay long|re-?rat\w*|valuations?|portfolio\w*|bet on|top picks?|load(ing)? up|position(ed|ing)? for|"
    r"tilt\w* towards|cheap|(under|over)valued|prefer\w*|good trade|tailwind\w*|reward\w*|may gain|gain from|"
    r"corporate earnings|earnings of|names\b|consider adding)", re.I)
SAFE_PHRASES = re.compile(r"foreign portfolio investment|\bFPI\b", re.I)
# A number: also right after "Rs." or "c." (the lookbehind skips only the decimals of a number like 10.9);
# an en dash or minus sign before it counts as a sign.
NUMBER = re.compile(r"(?<![\w,])(?<!\d\.)[−–+-]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)")
UNIT_AFTER = re.compile(r"\s*(%|％|per[\s-]?cent|percent|pc\b|pp\b|percentage|bps?\b|basis|bn\b|billion|mn\b|million|"
                        r"crore|lakh|tn\b|trillion|x\b|times|-?fold)", re.I)
RANGE_AFTER = re.compile(r"\s*[–-]\s*\d")
CURRENCY_BEFORE = re.compile(r"(\$|₹|€|£|US\$|Rs\.?|INR)\s*$", re.I)
NUMBER_WORDS = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|half|twice|double|"
    r"triple)(?:[\s-]+\w+)?\s*(%|per\s?cent|percent|percentage|bps|basis|billion|bn\b|crore|lakh|million|times|-?fold)"
    r"|\b\w+-?fold\b|\b(a\s+)?(quarter|half)(\s+a)?\s+(percentage\s+)?point|\b\w+-thirds?\b|\b\w+-quarters?\b", re.I)
POLICY_NEAR = re.compile(r"target|band|tolerance", re.I)
FELL_BEFORE = re.compile(r"\b(fell|declined|contracted|dropped|shrank|outflows?(\s+of)?)\s+(by\s+)?[$₹]?\s*$", re.I)
ROSE_BEFORE = re.compile(r"\b(rose|grew|increased|expanded|inflows?(\s+of)?)\s+(by\s+)?[$₹]?\s*$", re.I)
MARKDOWN = re.compile(r"\*\*|`|(^|\s)#|(^|\s)[-*•]\s|\[[^\]]*\]\(|https?://|<[a-z/]", re.I)


def period_label(ts, frequency: str) -> str:
    ts = pd.Timestamp(ts)
    if frequency == "quarterly":
        return f"{ts:%b}–{ts + pd.DateOffset(months=2):%b %Y}"
    return f"{ts:%b %Y}"


def latest_label(latest: list[tuple]) -> str:
    """Section label from each row's (latest date, frequency): 'Oct 2026', or 'Oct 2026 / Sep 2026' when rows differ.

    The site's bar chart uses the same label, and the AI commentary must carry exactly this as its data month,
    so a new release in any row (e.g. a new balance-of-payments month) makes older commentary stale.
    """
    labels = {}
    for d, f in sorted(latest, key=lambda r: pd.Timestamp(r[0]), reverse=True):  # newest first, by date
        labels.setdefault(period_label(d, f), None)
    return " / ".join(labels)


def _series(clean_dir: Path, iid: str) -> pd.DataFrame:
    path = clean_dir / f"{iid}.parquet"
    if not path.exists():
        return pd.DataFrame(columns=["date", "value"])
    df = pd.read_parquet(path)
    if "fetched_at" in df.columns:  # latest vintage per date
        df = df.sort_values("fetched_at").drop_duplicates("date", keep="last")
    return df.sort_values("date")[["date", "value"]].dropna()


def build_feed(clean_dir: Path, registry: dict) -> dict:
    """Published figures for every Sector Watch row: what the AI commentary may use, and nothing else."""
    sections = []
    for sec in SECTIONS:
        rows, latest = [], []
        for iid, label in sec["rows"]:
            if iid not in registry:
                continue
            freq = registry[iid]["frequency"]
            s = _series(clean_dir, iid).tail(FEED_PERIODS)
            if s.empty:
                continue
            latest.append((s["date"].iloc[-1], freq))
            rows.append({"label": label, "source": registry[iid]["source"], "unit": registry[iid]["unit"],
                         "frequency": freq,
                         "values": [{"period": period_label(d, freq), "value": round(float(v), 2)}
                                    for d, v in zip(s["date"], s["value"])]})
        if rows:
            sections.append({"title": sec["title"], "kind": sec["kind"],
                             "measure": ("growth, % vs the same period a year earlier, as published"
                                         if sec["kind"] == "growth" else "values as published (US$ bn; unemployment %)"),
                             "data_month": latest_label(latest), "rows": rows})
    return {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "about": "Published official figures shown on MacroLens Sector Watch. Use only these numbers.",
            "sections": sections}


def write_feed(clean_dir: Path, registry: dict, out_path: Path) -> Path:
    """Write the feed only when its figures changed, so a run with no new data makes no commit or redeploy."""
    feed = build_feed(clean_dir, registry)
    if out_path.exists():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
            if {k: v for k, v in old.items() if k != "generated_at"} == {k: v for k, v in feed.items()
                                                                          if k != "generated_at"}:
                return out_path
        except (ValueError, OSError):
            pass  # unreadable old feed: rewrite it
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(feed, indent=1, ensure_ascii=False), encoding="utf-8")
    return out_path


# ---------------- AI commentary: parse and check ----------------
def parse_commentary(md: str) -> dict[str, dict]:
    """briefings/sector-watch.md -> {section title: {"data_month": "Oct 2026", "text": "..."}}.

    Expected format (see the owner's ChatGPT prompt):
        ## <section title>
        Data month: <Mon YYYY | Mon–Mon YYYY | Mon YYYY / Mon YYYY>
        <2-4 plain sentences>
    """
    out = {}
    for block in re.split(r"^##\s+", (md or "").lstrip("﻿"), flags=re.M)[1:]:
        title, _, body = block.partition("\n")
        m = re.search(r"^\s*Data month:\s*(.+?)\s*$", body, flags=re.M)
        text = re.sub(r"^\s*Data month:.*$", "", body, flags=re.M).strip()
        text = re.sub(r"\s+", " ", text)
        if title.strip() and m and text:
            out[title.strip()] = {"data_month": m.group(1).replace("-", "–"), "text": text}
    return out


def _allowed_values(feed_section: dict) -> set[float]:
    """Signed published values from each row's latest CHECK_PERIODS periods (two-decimal ones also at one decimal)."""
    vals = set()
    for row in feed_section["rows"]:
        for p in row["values"][-CHECK_PERIODS:]:
            v = float(p["value"])
            vals.update({round(v, 2), round(v, 1)})
    return vals


def check_commentary(text: str, feed_section: dict, context_numbers=()) -> list[str]:
    """Problems that stop the AI text from being shown ([] = OK).

    Numbers: every figure (a number with %, per cent, bn, a currency sign, a range...) must be a published value
    from a row's latest periods. Its sign must match when a sign is written, or when the words just before it say
    which way it went ("fell 23.1%", "outflows of $6.7 bn" need a negative published value; "grew", "inflows of"
    a positive one). Years and small counts (up to 12, no unit) are allowed; numbers written in words with a unit
    are not. Context numbers (RBI's 2/4/6%) only right next to "target" or "band".
    Known limit: a published value attached to the wrong row or period ("Steel grew 26.4%" when that is iron ore's
    figure) cannot be caught by this check; the prompt asks for exact figures and the content review covers it.
    """
    problems = []
    scan = SAFE_PHRASES.sub(" ", text)
    hit = ADVICE_WORDS.search(scan)
    if hit:
        problems.append(f"advice wording: '{hit.group(0)}'")
    if MARKDOWN.search(text):
        problems.append("formatting (Markdown, links or HTML) in the text")
    word_number = NUMBER_WORDS.search(text)
    if word_number:
        problems.append(f"number written in words: '{word_number.group(0)}'")
    allowed = _allowed_values(feed_section)
    context = {float(c) for c in context_numbers}
    for m in NUMBER.finditer(text):
        raw = m.group(0).replace("−", "-").replace("–", "-").replace(",", "")
        try:
            v = float(raw)
        except ValueError:
            continue
        before, after = text[max(0, m.start() - 30):m.start()], text[m.end():m.end() + 12]
        is_figure = (bool(UNIT_AFTER.match(after)) or bool(RANGE_AFTER.match(after))
                     or bool(CURRENCY_BEFORE.search(before)) or "." in raw or raw[0] in "+-")
        if not is_figure and v.is_integer() and (v <= 12 or 2000 <= v <= 2035):
            continue  # a count ("6 of 9 industries") or a year
        near = text[max(0, m.start() - 20):m.end() + 15]
        if abs(v) in context and POLICY_NEAR.search(near):
            continue  # e.g. RBI's 4% target, 2-6% band
        if raw[0] in "+-":
            ok = round(v, 2) in allowed
        elif FELL_BEFORE.search(before):
            ok = round(-v, 2) in allowed
        elif ROSE_BEFORE.search(before):
            ok = round(v, 2) in allowed
        else:
            ok = round(v, 2) in allowed or round(-v, 2) in allowed
        if not ok:
            problems.append(f"number not in the latest published figures (or wrong direction): {m.group(0)}")
    if len(text) > 900:
        problems.append("too long")
    return problems
