"""Shared HTTP helper for fetchers that don't need source-specific handling."""
import time

import requests

USER_AGENT = "MacroLens/0.1 (macro data dashboard)"


class FetchError(RuntimeError):
    pass


MAX_RATE_WAITS = 5    # HTTP 429 "too many requests": wait as told, at most this many times per call
MAX_RATE_WAIT_S = 120  # and never longer than this per wait


def _retry_after(r) -> int:
    """Seconds the server asks us to wait (MoSPI's API puts it in the JSON body as retryAfter)."""
    for read in (lambda: r.json().get("retryAfter"), lambda: r.headers.get("Retry-After")):
        try:
            return max(0, min(int(read()), MAX_RATE_WAIT_S))
        except (ValueError, TypeError, AttributeError):
            continue
    return 60


def get(url: str, params: dict | None = None, session=None, retries: int = 3, timeout: int = 60,
        headers: dict | None = None):
    """GET with retries and backoff. Returns the Response (status 200) or raises FetchError.

    4xx errors are not retried (a bad request will not fix itself), except 429 "too many requests",
    where we wait as long as the server asks and try again.
    """
    session = session or requests.Session()
    last_err = None
    attempt, rate_waits = 0, 0
    while attempt < retries:
        attempt += 1
        try:
            r = session.get(url, params=params, headers={"User-Agent": USER_AGENT, **(headers or {})},
                            timeout=timeout)
            if r.status_code == 200:
                return r
            last_err = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code == 429 and rate_waits < MAX_RATE_WAITS:
                rate_waits += 1
                attempt -= 1  # being asked to slow down is not a failed attempt
                time.sleep(_retry_after(r) + 2)
                continue
            if 400 <= r.status_code < 500:
                break
        except requests.RequestException as e:
            last_err = str(e)
        if attempt < retries:
            time.sleep(2 ** (attempt - 1))
    raise FetchError(f"GET {url} failed: {last_err}")
