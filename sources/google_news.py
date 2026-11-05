"""
sources/google_news.py
-----------------------
The "Background Monitor" — pulls headlines from Google News RSS, filters
them to a recency window, decodes Google's redirect links into real
publisher URLs, and hands raw headline text off to ai_client for
structuring. This file owns everything about how we talk to Google News;
nothing outside this file should know the RSS URL format or decoding logic.
"""

from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

import requests
from googlenewsdecoder import gnewsdecoder

from alip import config


# url -> ISO publication time (UTC), filled in by fetch_headlines() as it runs.
# This is a side channel on purpose: fetch_headlines() still returns "title | url"
# lines, so main.py, the processed-hash inputs and the offline check scripts are
# all unaffected. Use get_published_at(url) to read it.
_PUBLISHED: dict[str, str] = {}


def _to_iso_utc(pub_date_str: str) -> str | None:
    """RSS pubDate ('Mon, 02 Nov 2026 07:30:00 GMT') -> '2026-11-02T07:30:00+00:00', or None."""
    if not pub_date_str:
        return None
    try:
        dt = parsedate_to_datetime(pub_date_str)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def get_published_at(url: str) -> str | None:
    """Publication time Google News reported for this publisher URL, if we saw one."""
    return _PUBLISHED.get(url)


def _is_recent(pub_date_str: str, max_age_days: int = config.RECENCY_WINDOW_DAYS) -> bool:
    """Return True if the RSS pubDate is within max_age_days of now."""
    if not pub_date_str:
        return False
    try:
        pub_dt = parsedate_to_datetime(pub_date_str)
        if pub_dt.tzinfo is None:
            pub_dt = pub_dt.replace(tzinfo=timezone.utc)
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        return pub_dt >= cutoff
    except (TypeError, ValueError):
        return False


# def _resolve_google_news_link(gnews_url: str) -> str | None:
#     """
#     Decode a Google News redirect link (news.google.com/rss/articles/...)
#     into the real publisher URL. Returns None if decoding fails, so callers
#     can drop the item instead of handing the user a dead link.
#     """
#     try:
#         result = gnewsdecoder(gnews_url, interval=1)
#         if result and result.get("status"):
#             return result["decoded_url"]
#         return None
#     except Exception:
#         return None

def _resolve_google_news_link(gnews_url: str) -> str | None:
    try:
        result = gnewsdecoder(gnews_url, interval=1)
    except Exception as e:
        print(f"    [warn] decoder error: {e}")
        return None
    if not result:
        return None
    # 0.1.x used "status", 0.2.x uses "success" - accept either
    ok = result.get("success", result.get("status"))
    if ok and result.get("decoded_url"):
        return result["decoded_url"]
    print(f"    [warn] decode failed: {result.get('message')}")
    return None


def fetch_headlines(query: str, region: dict | None = None) -> list[str]:
    """
    Pull headlines from a Google News RSS search feed, restricted to the last
    RECENCY_WINDOW_DAYS days, with each link resolved to its real publisher
    URL. Items that are too old or fail to decode are silently dropped rather
    than passed downstream as dead links.

    region: dict with 'hl', 'gl', 'ceid' keys (see config.GOOGLE_NEWS_REGIONS).
    Defaults to the US edition if not provided.
    """
    region = region or {"hl": "en-US", "gl": "US", "ceid": "US:en"}

    # "when:Nd" is a native Google News search operator limiting results
    # to the last N days. It's not perfectly enforced, so we double-check
    # with the RSS pubDate below.
    search_q = f"{query} when:{config.RECENCY_WINDOW_DAYS}d"
    url = (
        f"https://news.google.com/rss/search?q={requests.utils.quote(search_q)}"
        f"&hl={region['hl']}&gl={region['gl']}&ceid={region['ceid']}"
    )

    try:
        resp = requests.get(url, headers=config.HEADERS_STANDARD, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  [warn] Google News fetch failed for '{query}': {e}")
        return []

    import xml.etree.ElementTree as ET
    root = ET.fromstring(resp.content)

    headlines = []
    dropped_old = 0
    dropped_broken = 0

    for item in root.findall(".//item"):
        if len(headlines) >= config.MAX_DECODE_PER_QUERY:
            break

        title = item.findtext("title") or ""
        link = item.findtext("link") or ""
        pub_date = item.findtext("pubDate") or ""
        if not (title and link):
            continue

        if not _is_recent(pub_date):
            dropped_old += 1
            continue

        real_url = _resolve_google_news_link(link)
        if not real_url:
            dropped_broken += 1
            continue

        iso = _to_iso_utc(pub_date)
        if iso:
            _PUBLISHED.setdefault(real_url, iso)   # same story via several queries: keep first
        headlines.append(f"{title} | {real_url}")

    if dropped_old or dropped_broken:
        print(f"    (dropped {dropped_old} older than {config.RECENCY_WINDOW_DAYS}d, "
              f"{dropped_broken} unresolvable links)")

    return headlines