"""
config.py
---------
Every constant, API key, and tunable setting lives here. If you want to
change *what* the program searches for, *how far back* it looks, or *which*
keys it needs — this is the only file you should need to touch.
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXPORT_DIR = PROJECT_ROOT / "exports"
load_dotenv(PROJECT_ROOT / ".env")

# ---------------------------------------------------------------------------
# API keys / secrets
# ---------------------------------------------------------------------------
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
DATABASE_URL = os.environ.get("DATABASE_URL")
DATABASE_SCHEMA = os.environ.get("DATABASE_SCHEMA", "public")
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL")          # optional
GOOGLE_SERVICE_ACCOUNT_JSON = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")  # optional
GOOGLE_SHEET_ID = os.environ.get("GOOGLE_SHEET_ID")              # optional

if not GEMINI_API_KEY:
    sys.exit(
        "ERROR: GEMINI_API_KEY not found.\n"
        "Create a file named .env in the project root containing:\n"
        "    GEMINI_API_KEY=your_key_here\n"
        "Get a free key at https://aistudio.google.com/apikey"
    )

GEMINI_MODEL = "gemini-3.6-flash"  # gemini-2.5-flash is deprecated (fully shuts down Oct 16, 2026;
                                     # already inaccessible to newer accounts/projects now)


# ---------------------------------------------------------------------------
# Search tuning — this is your "intel" knob panel
# ---------------------------------------------------------------------------
RECENCY_WINDOW_DAYS = 6      # only keep items published within this many days
MAX_ARTICLE_AGE_DAYS = int(os.environ.get("MAX_ARTICLE_AGE_DAYS", "30"))
if MAX_ARTICLE_AGE_DAYS < 0:
    raise ValueError("MAX_ARTICLE_AGE_DAYS must be non-negative.")

# How many Google News query/region combinations to fetch AT THE SAME TIME
# instead of one after another. This is the main lever for scan speed —
# the old sequential approach (1 at a time) took ~1 hour with 16 queries x
# 4 regions. Higher = faster, but too high risks looking like bot traffic
# and getting rate-limited/blocked (this already happened once with
# DuckDuckGo scraping) — keep this moderate, don't max it out.
FETCH_CONCURRENCY = 8
MAX_DECODE_PER_QUERY = 50    # cap network calls to the Google News link decoder
MAX_FINAL_RESULTS = 50       # cap the final deduped output list (console/Slack only — DB always keeps everything)
# Stage-1 Scikit gate; candidates below this score are not downloaded.
SCIKIT_PRE_SCRAPE_THRESHOLD = float(
    os.environ.get("SCIKIT_PRE_SCRAPE_THRESHOLD", "0.25")
)
if not 0.0 <= SCIKIT_PRE_SCRAPE_THRESHOLD <= 1.0:
    raise ValueError("SCIKIT_PRE_SCRAPE_THRESHOLD must be between 0 and 1.")


SCAN_START_HOUR = 10   # 24-hour format, local system time
SCAN_END_HOUR = 18
SCAN_INTERVAL_MINUTES = 60

_SUBJECTS = [
    '(airline OR airlines OR airways)',
    '(airport OR "air navigation" OR "civil aviation authority")',
    '(aerospace OR "aircraft maker" OR "space company")',
    '(aviation OR "air cargo" OR "aircraft leasing" OR MRO)',
]

_ACTIONS = [
    '(appoints OR appointed OR names OR "named as")',
    '("joins as" OR promotes OR promoted OR "takes over as")',
    '("steps down" OR resigns OR retires OR "to succeed")',
]

_ROLES = '(CEO OR CFO OR COO OR chief OR president OR chairman OR director)'

GOOGLE_NEWS_QUERIES = [
    f'{subject} {action} {_ROLES} when:{RECENCY_WINDOW_DAYS}d'
    for subject in _SUBJECTS
    for action in _ACTIONS
]


# GOOGLE_NEWS_QUERIES = [
#     # "aviation CEO appointed",
#     # "airline CEO named",
#     # "aerospace CEO appointed",
#     # "airport CEO named",
#     # "aviation chairman appointed",
#     # "airline board member appointed",
#     # "aerospace president appointed",
#     # "aviation CFO named",
#     # "airline managing director appointed",
#     # "aerospace executive promoted",
#     # "airline succeeds as CEO",
#     # "aviation steps down as CEO",
#     # "aviation names COO",
#     # "airline appoints board of directors",
#     "appointed CEO of airline",
#     "aerospace names president",
# ]

# Google News RSS defaults to one country's edition. Querying only
# gl=US&ceid=US:en means leadership news covered primarily by regional
# outlets outside the US (Gulf carriers, Indian aviation, European
# aerospace, etc.) may never surface at all, regardless of how the query
# is worded. Each entry here is one regional edition to query.
#
# Trade-off: more regions = broader real-world coverage, but also more
# RSS requests per run (this doesn't touch your Gemini quota — that stays
# at 2 calls/run regardless — but it does add real runtime, since each
# region re-runs every query). Trim this list if scans get too slow.
GOOGLE_NEWS_REGIONS = [
    {"hl": "en-US", "gl": "US", "ceid": "US:en"},   # North America
    {"hl": "en-GB", "gl": "GB", "ceid": "GB:en"},   # UK / Europe
    {"hl": "en-IN", "gl": "IN", "ceid": "IN:en"},   # South Asia
    {"hl": "en-AE", "gl": "AE", "ceid": "AE:en"},   # Middle East / Gulf carriers
]

# Google Custom Search JSON API — used to discover LinkedIn posts, since
# LinkedIn posts aren't indexed by Google News, and DuckDuckGo's HTML
# endpoint blocks automated requests (confirmed via a 202 anti-bot response).
GOOGLE_CSE_API_KEY = os.environ.get("GOOGLE_CSE_API_KEY")
GOOGLE_CSE_CX = os.environ.get("GOOGLE_CSE_CX")

LINKEDIN_SEARCH_QUERIES = [
    "site:linkedin.com/posts aviation CEO appointed",
    "site:linkedin.com/posts aviation CCO appointed",
    "site:linkedin.com/posts airport director appointed",
    "site:linkedin.com/posts aerospace executive named",
]

# ---------------------------------------------------------------------------
# Shared HTTP headers
# ---------------------------------------------------------------------------
HEADERS_STANDARD = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

# LinkedIn serves server-rendered Open Graph meta tags to known "unfurl" bots
# (Slack, Facebook, Twitter/X) so shared links preview correctly, even
# without a login. We spoof one of those user-agents.
LINKEDIN_BOT_HEADERS = {
    "User-Agent": "Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
    "Accept": "text/html",
}