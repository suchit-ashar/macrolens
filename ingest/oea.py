"""Index of Core Industries (ICI), Office of the Economic Adviser (OEA), DPIIT: published growth rates.

The 2022-23 base covers nine industries (the classic eight plus iron ore).

Page:  https://eaindustry.nic.in/ici_download_data.asp
File:  the "Download ICI data (Base Year = 2022-23)" Excel link on that page. The file name carries the
       release date (e.g. Core_Industries_2022_23_20261120.xlsx), so the link is read from the page each run.
Sheet: "Growth (%)": one row per month (labels like "Oct-26"), then annual/cumulative rows (skipped).
       Only the growth rates OEA publishes are stored; nothing is calculated here.

source_series is "ici:<column>" where <column> is the sheet's column heading, e.g. "ici:Steel" or
"ici:Overall Index". Only the 2022-23 base is used; the 2011-12 series is never mixed in. The first year
of the new base (Apr 2023 - Mar 2024) has no published growth rate and is left out.

eaindustry.nic.in serves its certificate without the intermediates, so a plain certificate check fails.
The missing intermediates are downloaded, hop by hop, from the addresses named in the certificates
(Authority Information Access); the data connection is then verified normally against certifi.
"""
import re
import socket
import ssl
import tempfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin

import certifi
import pandas as pd
import requests

from ingest.http import USER_AGENT, FetchError

PAGE = "https://eaindustry.nic.in/ici_download_data.asp"
BASE = "2022-23"
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "oea"

_CACHE: dict = {}  # one workbook download per run, shared by all ICI series


class OeaError(FetchError):
    pass


MAX_CHAIN_HOPS = 3  # leaf -> intermediate -> cross-signed intermediate -> (certifi root)


def _decode(pem: str, path: Path, host: str) -> dict:
    path.write_text(pem)
    try:
        return ssl._ssl._test_decode_cert(str(path))  # stdlib certificate decoder (private); exposes caIssuers
    except AttributeError as e:  # if a future Python removes it, fail clearly instead of guessing
        raise OeaError(f"{host}: cannot read the certificate's caIssuers on this Python version") from e


def _ca_issuers(info: dict) -> list[str]:
    return [u for u in info.get("caIssuers", ()) if u.startswith(("http://", "https://"))]


def _ca_bundle(host: str) -> str:
    """certifi roots plus the intermediates named, hop by hop, in the host's own certificate chain (AIA caIssuers).

    Only intermediates are added; a self-signed certificate (a root) is never added. On Python 3.11 (GitHub
    Actions) the chain must therefore end at a certifi root. Let's Encrypt's 2026 chain needs two hops (YR1,
    then Root YR cross-signed by ISRG Root X1). Python 3.13+ with urllib3 also accepts partial chains, so
    there the first hop alone is enough.
    """
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # only to read the leaf certificate's AIA field; no data is fetched this way
    with socket.create_connection((host, 443), timeout=30) as s, ctx.wrap_socket(s, server_hostname=host) as ss:
        leaf_der = ss.getpeercert(binary_form=True)
    tmp = Path(tempfile.gettempdir()) / "macrolens_oea"  # one fixed folder, overwritten each run
    tmp.mkdir(exist_ok=True)
    info = _decode(ssl.DER_cert_to_PEM_cert(leaf_der), tmp / "leaf.pem", host)
    issuers = _ca_issuers(info)
    if not issuers:
        raise OeaError(f"{host}: certificate chain incomplete and no caIssuers address to complete it")
    intermediates = []
    for hop in range(MAX_CHAIN_HOPS):
        if not issuers:
            break
        r = requests.get(issuers[0], headers={"User-Agent": USER_AGENT}, timeout=60)
        r.raise_for_status()
        body = r.content
        pem = body.decode() if body.lstrip().startswith(b"-----BEGIN") else ssl.DER_cert_to_PEM_cert(body)
        info = _decode(pem, tmp / f"chain{hop}.pem", host)
        if info.get("subject") == info.get("issuer"):  # a root: trust must come from certifi, not from a download
            break
        intermediates.append(pem)
        issuers = _ca_issuers(info)
    if not intermediates:
        raise OeaError(f"{host}: caIssuers led only to a root certificate, nothing to complete the chain with")
    bundle = tmp / "ca_bundle.pem"
    bundle.write_text(Path(certifi.where()).read_text() + "\n" + "\n".join(intermediates))
    return str(bundle)


def _get(session: requests.Session, url: str) -> requests.Response:
    host = requests.utils.urlparse(url).hostname
    for _ in range(2):
        try:
            r = session.get(url, headers={"User-Agent": USER_AGENT}, timeout=90, verify=_CACHE.get(("verify", host), True))
            if r.status_code != 200:
                raise OeaError(f"GET {url}: HTTP {r.status_code}")
            return r
        except requests.exceptions.SSLError:
            if ("verify", host) in _CACHE:
                raise
            _CACHE[("verify", host)] = _ca_bundle(host)  # retry once with the completed (still verified) chain
    raise OeaError(f"GET {url}: TLS verification failed")


def _month(label) -> pd.Timestamp | None:
    if isinstance(label, datetime):
        return pd.Timestamp(label.year, label.month, 1)
    m = re.fullmatch(r"\s*([A-Za-z]{3})-(\d{2})\s*", str(label or ""))
    return pd.Timestamp(datetime.strptime(f"{m.group(1)}-{m.group(2)}", "%b-%y")) if m else None


def parse_growth_sheet(xlsx: bytes) -> pd.DataFrame:
    """Growth (%) sheet -> wide frame: date column plus one column per industry (as published)."""
    raw = pd.read_excel(BytesIO(xlsx), sheet_name="Growth (%)", header=None, engine="openpyxl")
    title = str(raw.iat[0, 0])
    base = re.search(r"Base Year\s*(\d{4}-\d{2})", title)
    if not base or base.group(1) != BASE:
        raise OeaError(f"ICI growth sheet: expected base {BASE}, title says {title!r}")
    hdr = next((i for i in range(len(raw)) if str(raw.iat[i, 0]).strip().lower().startswith("months")), None)
    if hdr is None:
        raise OeaError("ICI growth sheet: header row ('Months') not found (layout changed?)")
    names = [str(c).strip() for c in raw.iloc[hdr]]
    body = raw.iloc[hdr + 1:].copy()
    body.columns = names
    body["date"] = body[names[0]].map(_month)
    body = body[body["date"].notna()]
    return body.drop(columns=names[0])


def _workbook(session) -> tuple[pd.DataFrame, str, str]:
    if "wide" not in _CACHE:
        page = _get(session, PAGE).text
        links = re.findall(r'href="([^"]*Core_Industries_(\d{4})_(\d{2})_(\d{8})\.xlsx)"', page)
        wanted = [l for l in links if f"{l[1]}-{l[2]}" == BASE]
        if not wanted:
            raise OeaError(f"No {BASE}-base Excel link on {PAGE} (layout changed?)")
        href, *_, stamp = max(wanted, key=lambda l: l[3])
        url = urljoin(PAGE, href)
        content = _get(session, url).content
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        (RAW_DIR / Path(href).name).write_bytes(content)
        _CACHE["wide"] = (parse_growth_sheet(content), url, f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}")
    return _CACHE["wide"]


def fetch(source_series: str, since=None, session=None, save_raw: bool = True):
    kind, _, column = source_series.partition(":")
    if kind != "ici" or not column:
        raise OeaError(f"Unknown OEA series {source_series!r} (expected 'ici:<column>')")
    wide, url, released = _workbook(session or requests.Session())
    if column not in wide.columns:
        raise OeaError(f"ICI column {column!r} not in sheet (columns: {[c for c in wide.columns if c != 'date']})")
    df = pd.DataFrame({"date": wide["date"], "value": pd.to_numeric(wide[column], errors="coerce")}).dropna()
    meta = {"source_url": url, "last_updated": released, "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return df.sort_values("date").reset_index(drop=True), meta
