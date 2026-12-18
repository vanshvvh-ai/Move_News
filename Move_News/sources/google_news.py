"""
sources/google_news.py
-----------------------
The Google News RSS integration filters results to a recency window, decodes
redirect links to publisher URLs, and exposes both compatible headline lines
and metadata-rich items. This file owns the RSS URL and link-decoding details.
"""

import html
import re
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET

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


def _log_fetch_stats(
    query: str,
    region: dict,
    raw_items: int,
    eligible: int,
    decode_attempted: int,
    decoded: int,
    cap_stopped: bool,
    fetch_error: bool = False,
) -> None:
    print(
        f"  [rss-stats] query={query!r} region={region['gl']} "
        f"raw_items={raw_items} eligible={eligible} "
        f"decode_attempted={decode_attempted} decoded={decoded} "
        f"decode_failed={decode_attempted - decoded} "
        f"cap_stopped={'yes' if cap_stopped else 'no'} "
        f"fetch_error={'yes' if fetch_error else 'no'}"
    )


def fetch_headlines(query: str, region: dict | None = None) -> list[str]:
    """
    Pull headlines from a Google News RSS search feed, restricted to the last
    RECENCY_WINDOW_DAYS days, with each link resolved to its real publisher
    URL. Items that are too old or fail to decode are silently dropped rather
    than passed downstream as dead links.

    region: dict with 'hl', 'gl', 'ceid' keys (see config.GOOGLE_NEWS_REGIONS).
    Defaults to the US edition if not provided.
    """
    return [
        f"{item['headline']} | {item['url']}"
        for item in fetch_headline_items(query, region)
    ]


def _clean_rss_description(value: str, max_chars: int = 300) -> str:
    """Convert an RSS description to plain, bounded snippet text."""
    text = html.unescape(value or "")
    text = re.sub(r"<[^>]*>", " ", text)
    text = " ".join(text.split())
    if len(text) > max_chars:
        return text[: max_chars - 3].rstrip() + "..."
    return text


def fetch_headline_items(query: str, region: dict | None = None) -> list[dict]:
    """Fetch RSS items with publisher URL, publication time, and description."""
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
        _log_fetch_stats(query, region, 0, 0, 0, 0, False, fetch_error=True)
        return []

    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as error:
        _log_fetch_stats(query, region, 0, 0, 0, 0, False, fetch_error=True)
        print(f"  [warn] Google News returned invalid RSS for {query!r}: {error}")
        return []

    items = root.findall(".//item")
    headlines = []
    dropped_old = 0
    dropped_broken = 0
    eligible_items = []

    for item in items:
        title = item.findtext("title") or ""
        link = item.findtext("link") or ""
        pub_date = item.findtext("pubDate") or ""
        if not (title and link):
            continue

        if not _is_recent(pub_date):
            dropped_old += 1
            continue

        description = item.findtext("description") or item.findtext("summary") or ""
        eligible_items.append((title, link, pub_date, description))

    decode_attempted = 0
    decoded = 0
    cap_stopped = False
    for title, link, pub_date, description in eligible_items:
        if decode_attempted >= config.MAX_DECODE_PER_QUERY:
            cap_stopped = True
            break

        decode_attempted += 1
        real_url = _resolve_google_news_link(link)
        if not real_url:
            dropped_broken += 1
            continue

        decoded += 1
        iso = _to_iso_utc(pub_date)
        if iso:
            _PUBLISHED.setdefault(real_url, iso)   # same story via several queries: keep first
        headlines.append(
            {
                "headline": title.strip(),
                "url": real_url,
                "published_at": iso,
                "snippet": _clean_rss_description(description),
            }
        )

    _log_fetch_stats(
        query,
        region,
        len(items),
        len(eligible_items),
        decode_attempted,
        decoded,
        cap_stopped,
    )

    if dropped_old or dropped_broken:
        print(f"    (dropped {dropped_old} older than {config.RECENCY_WINDOW_DAYS}d, "
              f"{dropped_broken} unresolvable links)")

    return headlines