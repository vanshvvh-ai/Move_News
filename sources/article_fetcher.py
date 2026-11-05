"""
sources/article_fetcher.py
--------------------------
Downloads an article page and extracts just the readable article text.
NEVER raises: whatever goes wrong becomes text=None plus a hint, so one bad page
cannot stop a scan.

hint values
    ok          500+ characters of text extracted
    thin        some text but under min_good_chars (often a paywall teaser)
    empty       page loaded but no article text found
  permanent (retrying will not help):
    blocked     401 / 403 (the site refuses us)
    gone        404 / 410 (the page no longer exists)
    http_error  any other 4xx
    error       something unexpected broke while reading this page
  temporary (worth trying again later):
    temporary   timeout, connection problem, 429 (slow down) or a 5xx server error
"""

import re
from concurrent.futures import ThreadPoolExecutor

import requests
import trafilatura

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}


def _tidy(text: str) -> str:
    """Collapse whitespace; put a space where two sentences were glued together."""
    text = " ".join(text.split())
    return re.sub(r"([a-z])([.!?])([A-Z])", r"\1\2 \3", text)


def fetch_article_text(url: str, max_chars: int = 3000,
                       min_good_chars: int = 500, timeout: int = 15) -> dict:
    result = {"url": url, "text": None, "hint": "error", "chars": 0}
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        code = resp.status_code
        if code in (401, 403):
            result["hint"] = "blocked"
        elif code in (404, 410):
            result["hint"] = "gone"
        elif code == 429 or code >= 500:
            result["hint"] = "temporary"
        elif code >= 400:
            result["hint"] = "http_error"
        else:
            text = _tidy(trafilatura.extract(resp.text, include_comments=False,
                                             include_tables=False) or "")
            result["chars"] = len(text)
            if not text:
                result["hint"] = "empty"
            else:
                result["text"] = text[:max_chars]
                result["hint"] = "ok" if len(text) >= min_good_chars else "thin"
    except (requests.Timeout, requests.ConnectionError):
        result["hint"] = "temporary"
    except requests.RequestException as e:
        result["hint"] = (
            "error" if type(e).__name__ in ("InvalidURL", "InvalidSchema", "MissingSchema")
            else "temporary"
        )
    except Exception:                      # parser crashes and other unexpected local failures
        result["hint"] = "error"
    return result


def download_all(urls: list[str], concurrency: int = 4, **kwargs) -> list[dict]:
    """Fetch many articles, a few at a time. Result order matches `urls`."""
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        return list(ex.map(lambda u: fetch_article_text(u, **kwargs), urls))