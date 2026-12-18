"""
sources/linkedin.py
--------------------
The "Hyper-Fresh Tracker" — discovers public LinkedIn posts about aviation
leadership moves via the Google Custom Search JSON API, then scrapes each
one for real content via Open Graph meta tags, falling back to slug-parsing
if that's blocked.

(Previously used DuckDuckGo's HTML endpoint for discovery — dropped after
confirming it returns a 202 anti-bot block page instead of real results.
Google Custom Search is an officially sanctioned API, so it doesn't get
silently blocked the way scraping did.)

Note: this file does NOT call Gemini. Scraping is separated from AI
extraction so main.py can batch all scraped posts into a single Gemini
call via ai_client.extract_moves_from_linkedin_batch() — this is what
keeps the program under the free-tier daily request quota.
"""

import re
from urllib.parse import urlparse, unquote

import requests

from alip import config

OG_TITLE_RE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]*)"', re.IGNORECASE)
OG_DESC_RE = re.compile(r'<meta\s+property="og:description"\s+content="([^"]*)"', re.IGNORECASE)
LINKEDIN_POST_RE = re.compile(r"https://www\.linkedin\.com/posts/[^\s\"&]+")


def discover_posts(max_per_query: int = 8) -> list[str]:
    """
    LinkedIn post discovery via automated search is currently disabled.

    Two approaches were tried and both hit real, confirmed walls:
      1. DuckDuckGo HTML scraping — blocked (returns a 202 anti-bot
         challenge page instead of real results).
      2. Google Custom Search JSON API — Google has closed this API off
         to newly-created Cloud projects as of 2026 (returns a 403
         "project does not have access" error regardless of correct setup).

    Until a paid search API is set up (Bing/Brave/SerpAPI all have real
    costs beyond a small free trial), use the `manual_urls` list in
    main.py to paste specific LinkedIn post URLs you spot yourself — that
    pipeline (scraping + Gemini extraction + dedup) works end-to-end.
    """
    return []


def _fetch_og_tags(url: str) -> dict | None:
    """Try to get real post title/description via OG meta tags. Returns None on failure."""
    try:
        resp = requests.get(url, headers=config.LINKEDIN_BOT_HEADERS, timeout=10, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text
        title_match = OG_TITLE_RE.search(html)
        desc_match = OG_DESC_RE.search(html)
        if not title_match:
            return None
        return {
            "title": title_match.group(1),
            "description": desc_match.group(1) if desc_match else "",
        }
    except requests.RequestException:
        return None


def _parse_slug(url: str) -> dict:
    """Fallback: slice name/company out of the URL slug text itself."""
    path = unquote(urlparse(url).path)
    slug = path.strip("/").split("/")[-1]
    parts = re.split(r"[-_]", slug)
    guess_name = " ".join(p.capitalize() for p in parts[:2] if p.isalpha())
    return {"title": guess_name or slug, "description": ""}


def scrape_post_text(url: str) -> dict:
    """
    Fetch a LinkedIn post's real text via OG tags, falling back to slug
    parsing. Returns {"text": ..., "url": ..., "source": "og-tags"|"slug-fallback"}.
    Does NOT call Gemini — see module docstring.
    """
    og = _fetch_og_tags(url)
    if og:
        source = "og-tags"
        text = f"{og['title']} {og['description']}"
    else:
        source = "slug-fallback"
        text = _parse_slug(url)["title"]

    print(f"  [linkedin:{source}] {url}")
    return {"text": text, "url": url, "source": source}