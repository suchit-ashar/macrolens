"""India Sector Watch: section definitions, the public data feed, and checks on the AI-written commentary.

Owner's rules (28 Nov 2026): every figure is exactly what the source published (MacroLens calculates nothing),
and no investment advice. The AI commentary is written outside MacroLens (the owner's ChatGPT scheduled task)
from the feed below, saved to briefings/sector-watch.md on the claude/briefings branch, and shown on the site
only if it passes `check_commentary`: every percentage it quotes must be a published figure in that section's
feed, no advice words, and it must be about the latest data month. Otherwise the site shows the rule-based facts.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

SECTIONS = [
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
    {"title": "Bank credit by sector", "sub": "RBI, Sectoral Deployment of Bank Credit", "kind": "growth",
     "headline": True, "signed": True,
     "rows": [("in_credit_non_food_yoy", "Non-food credit (total)"), ("in_credit_agriculture_yoy", "Agriculture"),
              ("in_credit_industry_yoy", "Industry"), ("in_credit_services_yoy", "Services"),
              ("in_credit_personal_yoy", "Personal loans")],
     "credit": "Source: Reserve Bank of India, monthly press releases \"Sectoral Deployment of Bank Credit\". "
               "Reproduced without modification; not endorsed by RBI. From Jul 2023 to Jun 2025 RBI's growth rates "
               "exclude the impact of the HDFC merger."},
    {"title": "Prices", "sub": "Consumer Price Index, MoSPI", "kind": "growth", "headline": True, "signed": False,
     "rows": [("in_cpi_inflation", "CPI inflation"), ("in_food_inflation", "Food and beverages inflation")],
     "credit": "Source: National Statistics Office, MoSPI, Government of India: Consumer Price Index (base 2024). "
               "Values reproduced unchanged; not endorsed by NSO/MoSPI.",
     "context_numbers": [2, 4, 6]},  # RBI's 4% target and 2-6% tolerance band (published policy, not data)
    {"title": "GDP", "sub": "National Accounts, MoSPI (quarterly)", "kind": "growth", "headline": True,
     "signed": True, "rows": [("in_gdp_growth", "Real GDP"), ("in_gdp_growth_nominal", "Nominal GDP")],
     "credit": "Source: National Statistics Office, MoSPI, Government of India: National Accounts (base 2022-23). "
               "Values reproduced unchanged; not endorsed by NSO/MoSPI."},
    {"title": "External and jobs", "sub": "Trade, balance of payments and jobs", "kind": "level", "headline": False,
     "signed": False,
     "rows": [("in_merch_exports", "Merchandise exports"), ("in_merch_imports", "Merchandise imports"),
              ("in_fdi_india_net", "FDI into India, net"), ("in_fpi_net", "Foreign portfolio investment, net"),
              ("in_current_account", "Current account balance"), ("in_unemployment", "Unemployment rate (PLFS)")],
     "credit": "Sources: Ministry of Commerce & Industry (trade); Reserve Bank of India (balance of payments); "
               "National Statistics Office, MoSPI (PLFS). Values reproduced unchanged; not endorsed by the sources."},
]
FEED_PERIODS = 13  # latest value plus a year of history, so the commentary can say "highest since ..."

# Words that read as investment advice (SEBI research-analyst / finfluencer rules): the commentary is rejected.
ADVICE_WORDS = re.compile(r"\b(buy|sell|invest(ing|ors? should)?|opportunit(y|ies)|recommend\w*|target price|"
                          r"outperform\w*|underperform\w*|overweight|underweight|stocks? to|bet on|portfolio)\b", re.I)
NUMBER = re.compile(r"(?<![\w.])[−-]?\d+(?:\.\d+)?")


def period_label(ts, frequency: str) -> str:
    ts = pd.Timestamp(ts)
    if frequency == "quarterly":
        return f"{ts:%b}–{ts + pd.DateOffset(months=2):%b %Y}"
    return f"{ts:%b %Y}"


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
        rows, latest = [], None
        for iid, label in sec["rows"]:
            if iid not in registry:
                continue
            freq = registry[iid]["frequency"]
            s = _series(clean_dir, iid).tail(FEED_PERIODS)
            if s.empty:
                continue
            latest = max(latest, s["date"].iloc[-1]) if latest is not None else s["date"].iloc[-1]
            rows.append({"label": label, "source": registry[iid]["source"], "unit": registry[iid]["unit"],
                         "frequency": freq,
                         "values": [{"period": period_label(d, freq), "value": round(float(v), 2)}
                                    for d, v in zip(s["date"], s["value"])]})
        if rows:
            freq = rows[0]["frequency"]
            sections.append({"title": sec["title"], "kind": sec["kind"],
                             "measure": ("growth, % vs the same period a year earlier, as published"
                                         if sec["kind"] == "growth" else "values as published (US$ bn; unemployment %)"),
                             "data_month": period_label(latest, freq), "rows": rows})
    return {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "about": "Published official figures shown on MacroLens Sector Watch. Use only these numbers.",
            "sections": sections}


def write_feed(clean_dir: Path, registry: dict, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(build_feed(clean_dir, registry), indent=1, ensure_ascii=False), encoding="utf-8")
    return out_path


# ---------------- AI commentary: parse and check ----------------
def parse_commentary(md: str) -> dict[str, dict]:
    """briefings/sector-watch.md -> {section title: {"data_month": "Oct 2026", "text": "..."}}.

    Expected format (see the owner's ChatGPT prompt):
        ## <section title>
        Data month: <Mon YYYY | Mon–Mon YYYY>
        <2-4 sentences>
    """
    out = {}
    for block in re.split(r"^##\s+", md or "", flags=re.M)[1:]:
        title, _, body = block.partition("\n")
        m = re.search(r"^\s*Data month:\s*(.+?)\s*$", body, flags=re.M)
        text = re.sub(r"^\s*Data month:.*$", "", body, flags=re.M).strip()
        text = re.sub(r"\s+", " ", text)
        if title.strip() and m and text:
            out[title.strip()] = {"data_month": m.group(1).replace("-", "–"), "text": text}
    return out


def _published_strings(feed_section: dict) -> set[float]:
    vals = set()
    for row in feed_section["rows"]:
        for p in row["values"]:
            v = abs(float(p["value"]))
            vals.update({round(v, 2), round(v, 1)})  # 6.09 may be quoted as 6.09 or 6.1
    return vals


def check_commentary(text: str, feed_section: dict, context_numbers=()) -> list[str]:
    """Problems that stop the AI text from being shown ([] = OK)."""
    problems = []
    if ADVICE_WORDS.search(text):
        problems.append(f"advice wording: '{ADVICE_WORDS.search(text).group(0)}'")
    allowed = _published_strings(feed_section) | {float(c) for c in context_numbers}
    for m in NUMBER.finditer(text):
        raw = m.group(0).replace("−", "-")
        v = abs(float(raw))
        after = text[m.end():m.end() + 2]
        is_year = v.is_integer() and 2000 <= v <= 2035 and "%" not in after
        is_small_count = v.is_integer() and v <= 12 and "%" not in after and "." not in raw
        if is_year or is_small_count:
            continue
        if round(v, 2) not in allowed and round(v, 1) not in allowed:
            problems.append(f"number not in the published figures: {m.group(0)}")
    if len(text) > 900:
        problems.append("too long")
    return problems
