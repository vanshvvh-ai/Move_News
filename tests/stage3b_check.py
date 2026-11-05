import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""
stage3b_check.py
----------------
Offline check of Stage 3b: the Google News publication date is kept and reaches
the work queue (pending_articles.published_at). Requests, trafilatura, Gemini,
the link decoder and config are replaced by fakes: no internet, no API call.
Uses its own temporary database and exports folder.

    python -m tests.stage3b_check
"""
import os
import shutil
import sys
import tempfile
import types
import urllib.parse

# ------------------------------------------------------------------ fakes
RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Alpha names new CEO - Site A</title><link>https://gn/1</link>
      <pubDate>Mon, 02 Nov 2026 07:30:00 GMT</pubDate></item>
<item><title>Beta appoints CFO - Site B</title><link>https://gn/2</link>
      <pubDate>Sun, 01 Nov 2026 20:00:00 +0530</pubDate></item>
<item><title>Gamma has a bad date - Site C</title><link>https://gn/3</link>
      <pubDate>not a date</pubDate></item>
</channel></rss>"""


class RequestException(Exception):
    pass


fr = types.ModuleType("requests")
fr.RequestException = RequestException
fr.Timeout = type("Timeout", (RequestException,), {})
fr.ConnectionError = type("ConnectionError", (RequestException,), {})
fr.utils = types.SimpleNamespace(quote=urllib.parse.quote)
fr.get = lambda *a, **k: types.SimpleNamespace(content=RSS, status_code=200, raise_for_status=lambda: None)
sys.modules["requests"] = fr
sys.modules["trafilatura"] = types.ModuleType("trafilatura")

dec = types.ModuleType("googlenewsdecoder")
dec.gnewsdecoder = lambda url, interval=1: {"success": True, "decoded_url": url.replace("https://gn/", "https://pub.test/")}
sys.modules["googlenewsdecoder"] = dec

cfg = types.ModuleType("config")
cfg.RECENCY_WINDOW_DAYS = 36500        # accept the fixed fake dates whatever today is
cfg.HEADERS_STANDARD = {}
cfg.MAX_DECODE_PER_QUERY = 50
cfg.GOOGLE_NEWS_QUERIES = ["q"]
cfg.GOOGLE_NEWS_REGIONS = [{"hl": "en-US", "gl": "US", "ceid": "US:en"}]
cfg.FETCH_CONCURRENCY = 1
sys.modules["config"] = cfg
sys.modules["alip.config"] = cfg

# Pass 1 / Pass 2 modules are faked: this check is only about dates.
fake_triage = types.ModuleType("triage")
fake_triage.split_line = lambda line: tuple(line.rpartition(" | ")[::2])
fake_triage.triage_headlines = lambda lines: [{"label": "movement", "category": None, "note": ""} for _ in lines]
sys.modules["triage"] = fake_triage
sys.modules["alip.core.triage"] = fake_triage
fake_extract = types.ModuleType("extract")
fake_extract.source_name_from_title = lambda t: None
sys.modules["extract"] = fake_extract
sys.modules["alip.ai.extract"] = fake_extract

TEST_DIR = tempfile.mkdtemp(prefix="alip-stage3b-")
TEST_DB, TEST_EXPORTS = os.path.join(TEST_DIR, "alip_3b_test.db"), os.path.join(TEST_DIR, "3b_test_exports")
for f in (TEST_DB, TEST_DB + ".bak_before_v1", TEST_DB + ".bak_before_v2"):
    if os.path.exists(f):
        os.remove(f)
shutil.rmtree(TEST_EXPORTS, ignore_errors=True)
os.environ["ALIP_DB"] = TEST_DB

from sources import google_news            # noqa: E402  (the REAL file, fake network)
from alip.database import db  # noqa: E402
from alip.core import pipeline_v2  # noqa: E402

pipeline_v2.EXPORT_DIR = TEST_EXPORTS
results = []


def check(label, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"   ({detail})" if detail else ""))


# ------------------------------------------------------------- 1. google_news
print("\n1. GOOGLE NEWS KEEPS THE PUBLICATION DATE")
lines = google_news.fetch_headlines("q", cfg.GOOGLE_NEWS_REGIONS[0])
check("return format is still 'title | url'", lines[0] == "Alpha names new CEO - Site A | https://pub.test/1", lines[0])
check("GMT date stored as ISO UTC",
      google_news.get_published_at("https://pub.test/1") == "2026-11-02T07:30:00+00:00",
      str(google_news.get_published_at("https://pub.test/1")))
check("+0530 date converted to UTC",
      google_news.get_published_at("https://pub.test/2") == "2026-11-01T14:30:00+00:00",
      str(google_news.get_published_at("https://pub.test/2")))
check("unparseable date -> None (and that headline is not kept anyway)",
      google_news.get_published_at("https://pub.test/3") is None)
check("unknown URL -> None", google_news.get_published_at("https://nowhere/x") is None)
check("second fetch keeps the FIRST date seen (setdefault)",
      (google_news._PUBLISHED.__setitem__("https://pub.test/1", "2026-11-02T07:30:00+00:00"),
       google_news.fetch_headlines("q", cfg.GOOGLE_NEWS_REGIONS[0]),
       google_news.get_published_at("https://pub.test/1"))[2] == "2026-11-02T07:30:00+00:00")

# ----------------------------------------------------------- 2. into the queue
print("\n2. THE DATE REACHES THE WORK QUEUE")
s = pipeline_v2.run_stage2(progress=lambda *a: None)
conn = db.get_connection()
rows = {r[0]: r[1] for r in conn.execute("SELECT url, published_at FROM pending_articles")}
conn.close()
check("pending row has the RSS date", rows.get("https://pub.test/1") == "2026-11-02T07:30:00+00:00", str(rows))
check("second pending row has its own converted date", rows.get("https://pub.test/2") == "2026-11-01T14:30:00+00:00")
check("returned items carry published_at too",
      {i["url"]: i["published_at"] for i in s["items"]}.get("https://pub.test/1") == "2026-11-02T07:30:00+00:00")
queued = db.get_pending(10)
check("get_pending() hands the date on to Pass 2 rows", all(r["published_at"] for r in queued), str([r["published_at"] for r in queued]))

# ---------------------------------------------------------- 3. safe without it
print("\n3. STAYS SAFE WHEN THE DATE FEATURE IS ABSENT (old fakes in the other check scripts)")
saved = google_news.get_published_at
del google_news.get_published_at
check("_published_at() returns None instead of crashing", pipeline_v2._published_at("https://x") is None)
google_news.get_published_at = saved

for f in (TEST_DB, TEST_DB + ".bak_before_v1", TEST_DB + ".bak_before_v2"):
    if os.path.exists(f):
        os.remove(f)
shutil.rmtree(TEST_EXPORTS, ignore_errors=True)
shutil.rmtree(TEST_DIR, ignore_errors=True)
print(f"\n{sum(results)}/{len(results)} checks passed.  (No network and no Gemini call; test files removed.)")
