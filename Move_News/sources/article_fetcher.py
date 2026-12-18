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

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests
import trafilatura
from lxml import html
from lxml.etree import ParserError
from trafilatura.metadata import extract_metadata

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


def _parse_article_date(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    try:
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (OverflowError, ValueError):
        return None


def _jsonld_published_date(value: object) -> str | None:
    if isinstance(value, list):
        for item in value:
            found = _jsonld_published_date(item)
            if found:
                return found
    elif isinstance(value, dict):
        for key in ("datePublished", "dateCreated", "dateModified"):
            found = _parse_article_date(value.get(key))
            if found:
                return found
        for key in ("@graph", "mainEntity", "article", "itemListElement"):
            found = _jsonld_published_date(value.get(key))
            if found:
                return found
    return None


def _fallback_article_date(page: str) -> str | None:
    try:
        document = html.fromstring(page)
    except (ParserError, ValueError, TypeError):
        return None

    for element in document.xpath(
        'descendant-or-self::meta[translate(@property, "ABCDEFGHIJKLMNOPQRSTUVWXYZ", '
        '"abcdefghijklmnopqrstuvwxyz")="article:published_time"]'
        ' | descendant-or-self::meta[translate(@name, "ABCDEFGHIJKLMNOPQRSTUVWXYZ", '
        '"abcdefghijklmnopqrstuvwxyz")="article:published_time"]'
    ):
        found = _parse_article_date(element.get("content"))
        if found:
            return found

    for element in document.xpath(
        'descendant-or-self::script[@type="application/ld+json"]'
    ):
        try:
            found = _jsonld_published_date(json.loads(element.text or ""))
        except (json.JSONDecodeError, TypeError):
            continue
        if found:
            return found

    for element in document.xpath("descendant-or-self::time[@datetime]"):
        found = _parse_article_date(element.get("datetime"))
        if found:
            return found
    return None


def _article_date(page: str, url: str) -> str | None:
    try:
        metadata = extract_metadata(page, default_url=url)
    except Exception as error:
        print(
            f"  [article-fetch] date metadata failed: {type(error).__name__}: "
            f"{str(error)[:160]}"
        )
        metadata = None
    found = _parse_article_date(getattr(metadata, "date", None))
    return found or _fallback_article_date(page)


def fetch_article_text(url: str, max_chars: int = 3000,
                       min_good_chars: int = 500, timeout: int = 15) -> dict:
    result = {
        "url": url,
        "text": None,
        "hint": "error",
        "chars": 0,
        "article_date": None,
    }
    try:
        with requests.get(url, headers=HEADERS, timeout=timeout) as resp:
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
                result["article_date"] = _article_date(resp.text, url)
                text = _tidy(
                    trafilatura.extract(
                        resp.text, include_comments=False, include_tables=False
                    )
                    or ""
                )
                result["chars"] = len(text)
                if not text:
                    result["hint"] = "empty"
                else:
                    result["text"] = text[:max_chars]
                    result["hint"] = "ok" if len(text) >= min_good_chars else "thin"
        if result["hint"] in ("blocked", "gone", "temporary", "http_error"):
            print(f"  [article-fetch] HTTP {code}: {result['hint']}")
    except (requests.Timeout, requests.ConnectionError) as error:
        result["hint"] = "temporary"
        print(f"  [article-fetch] temporary request failure: {error}")
    except requests.RequestException as error:
        result["hint"] = (
            "error" if type(error).__name__ in ("InvalidURL", "InvalidSchema", "MissingSchema")
            else "temporary"
        )
        print(
            f"  [article-fetch] {type(error).__name__}: {str(error)[:160]} "
            f"(hint: {result['hint']})"
        )
    except Exception as error:              # isolate parser failures to this article
        result["hint"] = "error"
        print(
            f"  [article-fetch] extraction failed: {type(error).__name__}: "
            f"{str(error)[:160]}"
        )
    return result


def download_all(urls: list[str], concurrency: int = 4, **kwargs) -> list[dict]:
    """Fetch many articles, a few at a time. Result order matches `urls`."""
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        return list(ex.map(lambda u: fetch_article_text(u, **kwargs), urls))