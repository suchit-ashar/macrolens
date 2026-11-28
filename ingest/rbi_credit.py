"""RBI "Sectoral Deployment of Bank Credit": published year-on-year growth of credit by broad sector.

Route (rbi.org.in, plain HTML, no login):
  1. Index:   https://rbi.org.in/Scripts/Data_Sectoral_Deployment.aspx
              GET lists recent releases; older years come from the page's own year form (POST hdnYear).
  2. Release: https://rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=<prid>
              The text states the y-o-y growth (per cent) of non-food credit, agriculture, industry,
              services and personal loans. Those published figures are stored as they are; nothing is
              calculated here.

Not used: the Statement I/II spreadsheets linked from each release are on rbidocs.rbi.org.in, which answers
scripts with a CAPTCHA page. We never bypass that, so amounts (Rs crore) and sub-sectors are not available.

source_series is "credit:<sector>" with <sector> one of non_food_credit, agriculture, industry, services,
personal_loans. Dates are the first day of the data month named in the release title. RBI's reference date
changed over time (last reporting Friday, fortnight end, month end from Dec 2025), and from Jul 2023 to Jun 2025
its growth rates exclude the impact of the HDFC merger: see the indicator notes.
"""
import re
import time
from datetime import date, datetime, timezone
from html import unescape

import pandas as pd
import requests

from ingest.http import USER_AGENT, FetchError

INDEX_URL = "https://rbi.org.in/Scripts/Data_Sectoral_Deployment.aspx"
RELEASE_URL = "https://rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid={prid}"
SLEEP = 0.5  # seconds between requests to rbi.org.in
FULL_HISTORY_YEARS = 4

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug",
                                      "sep", "oct", "nov", "dec"], 1)}
TITLE_RE = re.compile(r"Sectoral Deployment of Bank Credit\W+([A-Z][a-z]+)\s*,?\s*(\d{4})", re.I)
PCT_RE = re.compile(r"(\(-\)\s*|-|minus\s+)?(\d+(?:\.\d+)?)\s*per\s*cent", re.I)
PREV_AFTER = re.compile(r"year ago|corresponding|previous year|last year|a year back", re.I)
PREV_BEFORE = re.compile(r"(from|compared (with|to)|vis-a-vis|as against|against)\s*$", re.I)
SAME_AS_PREV = re.compile(r"same (level )?as|unchanged from", re.I)
# sector -> (pattern near the start of its highlight paragraph, max start position)
SECTORS = {
    "non_food_credit": (re.compile(r"non-food bank credit", re.I), None),
    "agriculture": (re.compile(r"agricultur", re.I), 90),
    "industry": (re.compile(r"\bindustry\b|industrial credit", re.I), 60),
    "services": (re.compile(r"\bservices\b", re.I), 60),
    "personal_loans": (re.compile(r"personal loans?\b", re.I), 60),
}

_CACHE: dict = {}


class RbiCreditError(FetchError):
    pass


class _Client:
    def __init__(self, session=None):
        self.s = session or requests.Session()
        self.n = 0

    def go(self, method: str, url: str, **kw) -> str:
        last = None
        for attempt in range(3):
            if self.n:
                time.sleep(SLEEP)
            self.n += 1
            try:
                r = self.s.request(method, url, headers={"User-Agent": USER_AGENT}, timeout=90, **kw)
                if r.status_code == 200:
                    text = r.content.decode("utf-8", errors="replace")  # pages mix in some cp1252 bytes
                    if "What code is in the image" in text:
                        raise RbiCreditError(f"{url}: bot-check (CAPTCHA) page served; not bypassing it")
                    return text
                last = f"HTTP {r.status_code}"
                if 400 <= r.status_code < 500:
                    break
            except requests.RequestException as e:
                last = str(e)
            time.sleep(2 ** attempt)
        raise RbiCreditError(f"{method} {url} failed: {last}")

    def index(self, year: int | None = None) -> str:
        html = self.go("GET", INDEX_URL)
        if year is None:
            return html
        form = {n: (re.search(r'name="%s"[^>]*value="([^"]*)"' % n, html) or [None, ""])[1]
                for n in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION")}
        if not form["__VIEWSTATE"]:
            raise RbiCreditError("index page: ASP.NET form fields not found (layout changed?)")
        return self.go("POST", INDEX_URL, data={**form, "hdnYear": str(year), "UsrFontCntr$btn": ""})


def clean(s: str) -> str:
    s = unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ").replace("�", "'")
    return re.sub(r"\s+", " ", s).strip()


def parse_index(html: str) -> list[tuple[int, date]]:
    """-> [(prid, data month)] for every 'Sectoral Deployment of Bank Credit – <Month> <Year>' link."""
    out = []
    for m in re.finditer(r"prid=(\d+)['\"]?>([^<]+)</a>", html):
        t = TITLE_RE.search(clean(m.group(2)))
        if t and t.group(1)[:3].lower() in MONTHS:
            out.append((int(m.group(1)), date(int(t.group(2)), MONTHS[t.group(1)[:3].lower()], 1)))
    return out


def _paragraphs(html: str) -> list[str]:
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.S)
    html = re.sub(r"<(script|style)\b.*?</\1\s*>", " ", html, flags=re.S | re.I)
    m = re.search(r"Date\s*:", html)
    body = html[m.start():] if m else html
    out = []
    for b in re.findall(r"<(?:p|li)\b[^>]*>(.*?)</(?:p|li)\s*>", body, flags=re.S | re.I):
        t = clean(b)
        if t and t not in out:
            out.append(t)
    return out


def _percents(text: str) -> list[tuple[float, str, str]]:
    ms = list(PCT_RE.finditer(text))
    out = []
    for i, m in enumerate(ms):
        v = float(m.group(2)) * (-1 if m.group(1) else 1)
        before = text[ms[i - 1].end() if i else max(0, m.start() - 40):m.start()]
        after = text[m.end():ms[i + 1].start() if i + 1 < len(ms) else m.end() + 80]
        out.append((v, before, after))
    return out


def current_growth(sentence: str) -> float | None:
    """The current-year growth in a sentence that also quotes the year-ago growth (either order)."""
    p = _percents(sentence)
    if not p:
        return None
    if len(p) == 1:
        return p[0][0]
    a, b = p[0], p[1]
    a_is_prev = bool(PREV_AFTER.search(a[2])) or bool(PREV_BEFORE.search(a[1]))
    b_is_prev = bool(PREV_AFTER.search(b[2])) or bool(PREV_BEFORE.search(b[1]))
    return b[0] if a_is_prev and not b_is_prev else a[0]


def parse_release(html: str) -> dict[str, float]:
    """-> {sector: published y-o-y growth %} for the sectors the release text gives a number for."""
    out = {}
    for p in _paragraphs(html):
        if not PCT_RE.search(p) or not re.search(r"y-o-y|year-on-year|growth|grew", p, re.I):
            continue
        for sector, (rx, head) in SECTORS.items():
            if sector in out:
                continue
            m = rx.search(p)
            if not m or (head is not None and m.start() > head):
                continue
            if sector == "non_food_credit" and not re.search(r"y-o-y|year-on-year", p, re.I):
                continue
            first_sentence = re.split(r"(?<=\.)\s+(?=[A-Z'\"])", p)[0]
            value = current_growth(first_sentence)
            if value is not None:
                out[sector] = value
            break
    return out


def _all_months(since, session=None) -> tuple[pd.DataFrame, dict]:
    key = str(since)
    if key in _CACHE:
        return _CACHE[key]
    client = _Client(session)
    releases = dict(parse_index(client.index()))
    if not releases:
        raise RbiCreditError("index page: no 'Sectoral Deployment of Bank Credit' links (layout changed?)")
    this_year = date.today().year  # the archive is by release year
    years = 2 if since else FULL_HISTORY_YEARS
    for y in range(this_year, this_year - years, -1):
        releases.update(dict(parse_index(client.index(y))))
    by_month: dict[date, int] = {}
    for prid, month in releases.items():  # if RBI re-issues a month, the newer release (higher prid) wins
        if month not in by_month or prid > by_month[month]:
            by_month[month] = prid
    floor = (pd.Timestamp(since) - pd.DateOffset(months=3)).date() if since else date.min
    rows, urls = [], {}
    for month in sorted(m for m in by_month if m >= floor):
        prid = by_month[month]
        # The page is parsed in memory and not stored: RBI's terms prohibit caching its pages (legal review 28 Nov 2026).
        html = client.go("GET", RELEASE_URL.format(prid=prid))
        found = parse_release(html)
        if len(found) < len(SECTORS):  # wording changed or a challenge page: stop rather than skip a month silently
            missing = sorted(set(SECTORS) - set(found))
            raise RbiCreditError(f"{RELEASE_URL.format(prid=prid)} ({month:%b %Y}): could not read {missing}; "
                                 "the release text or page may have changed")
        for sector, value in found.items():
            rows.append({"date": pd.Timestamp(month), "sector": sector, "value": value})
        urls[pd.Timestamp(month)] = RELEASE_URL.format(prid=prid)
    _CACHE[key] = (pd.DataFrame(rows, columns=["date", "sector", "value"]), urls)
    return _CACHE[key]


def fetch(source_series: str, since=None, session=None, save_raw: bool = True):
    kind, _, sector = source_series.partition(":")
    if kind != "credit" or sector not in SECTORS:
        raise RbiCreditError(f"Unknown series {source_series!r}; expected credit:<{'|'.join(SECTORS)}>")
    data, urls = _all_months(since, session)
    df = data[data["sector"] == sector][["date", "value"]].sort_values("date").reset_index(drop=True)
    latest = df["date"].max() if not df.empty else None
    meta = {"last_updated": None, "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source_url": urls.get(latest)}
    return df, meta
