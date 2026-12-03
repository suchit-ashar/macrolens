"""US Treasury daily par yield curve rates, straight from the US Treasury (home.treasury.gov).

FRED republishes the same numbers (DGS2, DGS10, ...) about one business day later, so reading the
Treasury's own CSV gives the previous US session's close by the next Indian morning.

The Treasury publishes one CSV per year (older years grouped, e.g. 1990-1999) and lists them in its
manifest.json; the website's own Text View reads the same files. A run downloads only the files that
cover the last stored date onward. (The old "daily-treasury-rates.csv/<year>/all" address stopped
working in the site's redesign of early December 2026.)
source_series: "<curve>:<column>", e.g. "nominal:10 Yr" or "real:10 YR" (column names as in the CSV header).
"""
import io
import re
from datetime import date, datetime, timezone

import pandas as pd

from ingest.http import FetchError, get

SITE = "https://home.treasury.gov"
MANIFEST = SITE + "/api/rates/manifest.json"
ARCHIVE_DIR = "/resource-center/data-chart-center/interest-rates/daily-treasury-rate-archives/"
CURVES = {"nominal": "par-yield-curve-rates", "real": "par-real-yield-curve-rates"}
FIRST_YEAR = 1990  # used only when nothing is stored yet


class TreasuryError(FetchError):
    pass


def parse_csv(text: str, column: str) -> pd.DataFrame:
    raw = pd.read_csv(io.StringIO(text))
    cols = {c.strip().lower(): c for c in raw.columns}
    if "date" not in cols or column.strip().lower() not in cols:
        raise TreasuryError(f"column '{column}' not in Treasury CSV (columns: {list(raw.columns)[:8]}...)")
    dates = raw[cols["date"]].astype(str).str.strip()
    parsed = pd.to_datetime(dates, format="%m/%d/%Y", errors="coerce")
    parsed = parsed.fillna(pd.to_datetime(dates, format="%m/%d/%y", errors="coerce"))  # older files: 1/2/90
    if len(raw) and parsed.isna().all():
        raise TreasuryError(f"no readable dates in Treasury CSV (first: {dates.iloc[0]!r})")
    df = pd.DataFrame({"date": parsed, "value": pd.to_numeric(raw[cols[column.strip().lower()]], errors="coerce")})
    df = df.dropna().sort_values("date").reset_index(drop=True)
    bad = df[(df["value"] < -5) | (df["value"] > 25)]
    if not bad.empty:
        raise TreasuryError(f"Treasury {column} value {bad['value'].iloc[0]} on {bad['date'].iloc[0].date()} looks wrong")
    return df


def archive_files(manifest: dict, curve: str, start_year: int) -> list[str]:
    """CSV paths from the Treasury manifest for one curve, covering start_year onward, oldest first."""
    pattern = re.compile(re.escape(ARCHIVE_DIR + CURVES[curve]) + r"-(\d{4})(?:-(\d{4}))?\.csv$")
    files = []
    for item in manifest.get("artifacts") or []:
        m = pattern.fullmatch(str(item.get("path", ""))) if isinstance(item, dict) else None
        if m:
            first, last = int(m.group(1)), int(m.group(2) or m.group(1))
            if last >= start_year:
                files.append((first, item["path"]))
    if not files:
        raise TreasuryError(f"Treasury manifest lists no {curve} yield CSV from {start_year} on")
    return [path for _, path in sorted(files)]


def fetch(source_series: str, since=None, session=None, today: date | None = None):
    curve, column = source_series.split(":", 1)
    if curve not in CURVES:
        raise TreasuryError(f"unknown Treasury curve '{curve}'")
    # `today` is unused since the manifest lists the available years; kept so callers need not change.
    start = since.year if since else FIRST_YEAR
    manifest = get(MANIFEST, session=session).json()
    if not isinstance(manifest, dict) or manifest.get("complete") is not True:
        raise TreasuryError("Treasury file list (manifest.json) is missing or marked incomplete")
    frames = []
    for path in archive_files(manifest, curve, start):
        text = get(SITE + path, session=session).text
        if text.strip():
            frames.append(parse_csv(text, column))
    if not frames:
        raise TreasuryError("Treasury returned no data")
    df = pd.concat(frames).drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    if since is not None:
        df = df[df["date"] >= pd.Timestamp(since)]
    meta = {"last_updated": str(df["date"].iloc[-1].date()) if not df.empty else None,
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return df.reset_index(drop=True), meta
