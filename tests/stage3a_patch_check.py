import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""
stage3a_patch_check.py
----------------------
Offline check of the Stage 3a patch: crash-proof article fetcher, temporary vs
permanent download failures, canonical URLs, and the ALIP_DB switch.
requests, trafilatura, Gemini and config are replaced by fakes: no internet, no
API call. Uses its own temporary database.

    python -m tests.stage3a_patch_check
"""
import json
import os
import re
import shutil
import subprocess
import sys
import types

# ------------------------------------------------------------- fake requests
class RequestException(Exception):
    pass


class FakeTimeout(RequestException):
    pass


class FakeConnError(RequestException):
    pass


PAGES = {}          # url -> ("status", code, html) | ("raise", exception)


def fake_get(url, headers=None, timeout=None):
    kind = PAGES[url]
    if kind[0] == "raise":
        raise kind[1]
    return types.SimpleNamespace(status_code=kind[1], text=kind[2])


fr = types.ModuleType("requests")
fr.RequestException, fr.Timeout, fr.ConnectionError, fr.get = RequestException, FakeTimeout, FakeConnError, fake_get
sys.modules["requests"] = fr


def fake_extract(html, **kw):
    if html == "CRASH":
        raise ValueError("parser crash")
    return "" if html == "EMPTY" else html


ft = types.ModuleType("trafilatura")
ft.extract = fake_extract
sys.modules["trafilatura"] = ft

# ------------------------------------------------------ fake Gemini / config
class GeminiExtractionError(Exception):
    pass


SEEN = {"articles": 0}


def fake_gemini(prompt):
    n = len(re.findall(r"--- ARTICLE \d+ ---", prompt))
    SEEN["articles"] = n
    out = []
    for m in re.finditer(r"--- ARTICLE (\d+) ---\nHEADLINE: (.*)\nTEXT: ", prompt):
        out.append({"article_id": int(m.group(1)), "type": "news", "text_quality": "good",
                    "category": "airlines", "title": "Story " + m.group(2)[:20], "summary": "A summary."})
    return types.SimpleNamespace(text=json.dumps(out))


ai = types.ModuleType("ai_client")
ai.GeminiExtractionError = GeminiExtractionError
ai._call_gemini_with_retry = fake_gemini
ai._clean_json_response = lambda raw: raw
sys.modules["ai_client"] = ai
sys.modules["alip.ai.ai_client"] = ai
cfg = types.ModuleType("config")
cfg.GOOGLE_NEWS_QUERIES, cfg.GOOGLE_NEWS_REGIONS, cfg.FETCH_CONCURRENCY = ["q"], [{"gl": "US"}], 1
sys.modules["config"] = cfg
sys.modules["alip.config"] = cfg
gn = types.ModuleType("sources.google_news")
gn.fetch_headlines = lambda q, r: []
sys.modules["sources.google_news"] = gn

import sources                                   # noqa: E402
sources.google_news = gn
from sources import article_fetcher as real_fetcher   # noqa: E402  (the REAL fetcher, fake network)
from alip.database import db, dedupe_keys  # noqa: E402
from alip.ai import extract  # noqa: E402
from alip.core import pipeline_v2  # noqa: E402

TEST_DB, TEST_EXPORTS = "alip_patch_test.db", "patch_test_exports"
results = []


def check(label, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"   ({detail})" if detail else ""))


# ------------------------------------------------------------ canonical_url
print("\n1. CANONICAL URLS")
cu = dedupe_keys.canonical_url
check("tracking parameters removed, article kept",
      cu("https://abc7news.com/story/x/19597243/?userab=kfsn_content_recs-582*variant_b&utm_source=a") ==
      "https://abc7news.com/story/x/19597243/")
check("?outputType=amp removed", cu("https://www.knoe.com/2026/10/22/story/?outputType=amp") ==
      "https://www.knoe.com/2026/10/22/story/")
check("trailing /amp/ removed", cu("https://verticalmag.com/news/story/amp/") == "https://verticalmag.com/news/story")
check("fragment removed, host lower-cased", cu("https://News.Example.com/a#section") == "https://news.example.com/a")
check("an id parameter is KEPT", cu("https://site.com/read?id=5&utm_medium=x") == "https://site.com/read?id=5")
check("idempotent", cu(cu("https://a.com/b/amp?utm_x=1")) == cu("https://a.com/b/amp?utm_x=1"))
check("garbage never crashes", cu("not a url") == "not a url" and cu("") == "" and cu(None) == "")

# ------------------------------------------------------------------ fetcher
print("\n2. THE ARTICLE FETCHER (real code, fake network)")
LONG = "A proper sentence about aviation. " * 30
cases = {
    "ok": (("status", 200, LONG), "ok"),
    "thin": (("status", 200, "Short teaser."), "thin"),
    "empty": (("status", 200, "EMPTY"), "empty"),
    "forbidden": (("status", 403, ""), "blocked"),
    "unauthorized": (("status", 401, ""), "blocked"),
    "missing": (("status", 404, ""), "gone"),
    "gone": (("status", 410, ""), "gone"),
    "slowdown": (("status", 429, ""), "temporary"),
    "server500": (("status", 500, ""), "temporary"),
    "server503": (("status", 503, ""), "temporary"),
    "teapot": (("status", 418, ""), "http_error"),
    "timeout": (("raise", FakeTimeout("t")), "temporary"),
    "connection": (("raise", FakeConnError("c")), "temporary"),
    "other": (("raise", RequestException("r")), "temporary"),
    "crash": (("status", 200, "CRASH"), "error"),
}
for name, (page, expected) in cases.items():
    PAGES[f"https://t/{name}"] = page
    got = real_fetcher.fetch_article_text(f"https://t/{name}")
    check(f"{name:<13} -> {expected}", got["hint"] == expected, got["hint"])
check("OK page gives text, failures give None",
      real_fetcher.fetch_article_text("https://t/ok")["text"] and real_fetcher.fetch_article_text("https://t/crash")["text"] is None)
urls = ["https://t/ok", "https://t/crash", "https://t/timeout", "https://t/missing"]
many = real_fetcher.download_all(urls, concurrency=2)
check("one crashing page does not break the batch, order kept",
      [m["hint"] for m in many] == ["ok", "error", "temporary", "gone"])

# ----------------------------------------------- queue: temporary vs permanent
print("\n3. QUEUE: TEMPORARY FAILURES WAIT, PERMANENT ONES DO NOT")
SCRIPTED = {}
DOWNLOAD_CALLS = {}


def scripted_download(urls, **kw):
    for url in urls:
        DOWNLOAD_CALLS[url] = DOWNLOAD_CALLS.get(url, 0) + 1
    return [SCRIPTED[u] for u in urls]


pipeline_v2.article_fetcher = types.SimpleNamespace(download_all=scripted_download)


def fresh():
    for f in (TEST_DB, TEST_DB + ".bak_before_v1", TEST_DB + ".bak_before_v2",
              TEST_DB + ".bak_before_v3"):
        if os.path.exists(f):
            os.remove(f)
    shutil.rmtree(TEST_EXPORTS, ignore_errors=True)
    db.DB_PATH, pipeline_v2.EXPORT_DIR = TEST_DB, TEST_EXPORTS
    db.init_db()


def q(sql, *args):
    c = db.get_connection()
    r = c.execute(sql, args).fetchall()
    c.close()
    return r


def row(headline, url, attempts):
    h = db.hash_content(headline)
    db.add_pending(h, headline, url, None, "unsure")
    c = db.get_connection()
    c.execute("UPDATE pending_articles SET download_attempts = ? WHERE content_hash = ?", (attempts, h))
    c.commit()
    c.close()
    return {"headline": headline, "url": url, "content_hash": h, "published_at": None,
            "download_attempts": attempts, "download_state": "pending"}


fresh()
ok_text = "Body text. " * 80
DOWNLOAD_CALLS.clear()
rows_ = [
    row("A fine article - Site A", "https://news.test/a?utm_source=x&id=7#frag", 0),
    row("B temporary first time - Site B", "https://news.test/b", 0),
    row("C temporary second time - Site C", "https://news.test/c", 1),
    row("D temporary last chance - Site D", "https://news.test/d", 2),
    row("E blocked - Site E", "https://news.test/e", 0),
]
SCRIPTED.update({
    rows_[0]["url"]: {"url": "a", "text": ok_text, "hint": "ok", "chars": 800},
    rows_[1]["url"]: {"url": "b", "text": None, "hint": "temporary", "chars": 0},
    rows_[2]["url"]: {"url": "c", "text": None, "hint": "temporary", "chars": 0},
    rows_[3]["url"]: {"url": "d", "text": None, "hint": "temporary", "chars": 0},
    rows_[4]["url"]: {"url": "e", "text": None, "hint": "blocked", "chars": 0},
})
s = pipeline_v2.process_queue(rows_, write=True, progress=lambda *a: None)
check("Gemini was asked about only 3 of the 5 (A, D, E)", SEEN["articles"] == 3, str(SEEN["articles"]))
left = {r[0]: r[1] for r in q("SELECT headline, download_attempts FROM pending_articles")}
check("B and C stay queued, attempts raised to 1 and 2",
      left == {"B temporary first time - Site B": 1, "C temporary second time - Site C": 2}, str(left))
check("A, D and E leave the queue (D uses final fallback, E is permanent)",
      len(left) == 2
      and q("SELECT COUNT(*) FROM pending_articles WHERE headline='D temporary last chance - Site D'")[0][0] == 0)
check("2 deferred counted as retries", s["retry"] == 2 and s["gave_up"] == 0)
check("third temporary failure is recorded as fallback",
      q("SELECT COUNT(*) FROM processed_items WHERE content_hash=?",
        db.hash_content("D temporary last chance - Site D"))[0][0] == 1)
summ = dict(q("SELECT title, summary FROM news"))
check("A keeps its summary; D and E (no article text) have none",
      sum(1 for v in summ.values() if v) == 1 and len(summ) == 3, str(len(summ)))
check("stored link is the clean one",
      [r[0] for r in q("SELECT source_url FROM news WHERE source_url LIKE '%news.test/a%'")] == ["https://news.test/a?id=7"])
with open(s["csv"], encoding="utf-8-sig") as f:
    text = f.read()
check("results CSV records RETRY_DOWNLOAD 1/3 and 2/3",
      "RETRY_DOWNLOAD 1/3" in text and "RETRY_DOWNLOAD 2/3" in text)

pending_again = [dict(r) for r in db.get_pending(10)]
pipeline_v2.process_queue(pending_again, write=True, progress=lambda *a: None)
check("download failure #2 still waits; failure #3 uses headline fallback",
      q("SELECT download_attempts FROM pending_articles WHERE headline='B temporary first time - Site B'")[0][0] == 2
      and q("SELECT COUNT(*) FROM pending_articles WHERE headline='C temporary second time - Site C'")[0][0] == 0
      and DOWNLOAD_CALLS["https://news.test/b"] == 2
      and DOWNLOAD_CALLS["https://news.test/c"] == 2)
pipeline_v2.process_queue([dict(r) for r in db.get_pending(10)], write=True,
                          progress=lambda *a: None)
check("third temporary download attempt falls back without a fourth download",
      DOWNLOAD_CALLS["https://news.test/b"] == 3
      and q("SELECT COUNT(*) FROM pending_articles WHERE headline='B temporary first time - Site B'")[0][0] == 0)

fresh()
rows_ = [row(r["headline"], r["url"], r["download_attempts"]) for r in rows_]
SEEN["articles"] = 0
pipeline_v2.process_queue(rows_, write=False, progress=lambda *a: None)
check("PREVIEW never defers: all 5 are read, database untouched",
      SEEN["articles"] == 5 and len(q("SELECT * FROM news")) == 0
      and {r[1] for r in q("SELECT headline, download_attempts FROM pending_articles")} == {0, 1, 2})

# ------------------------------------------ permanent failure and Gemini retry
print("\n4. PERMANENT DOWNLOAD FAILURE IS NOT REPEATED")
fresh()
original_extract = extract.extract_from_articles
extract.extract_from_articles = lambda items: [
    {**extract._blank_outcome(), "status": "failed"} for _ in items
]
for label, url, hint in (
    ("403", "https://news.test/blocked-retry", "blocked"),
    ("404", "https://news.test/gone-retry", "gone"),
):
    permanent = row(f"{label} source - Site", url, 0)
    SCRIPTED[url] = {"url": url, "text": None, "hint": hint, "chars": 0}
    pipeline_v2.article_fetcher = types.SimpleNamespace(download_all=scripted_download)
    pipeline_v2.process_queue([permanent], write=True, progress=lambda *a: None)
    stored = db.get_pending(10)
    check(f"{label} enters headline fallback without download retries",
          len(stored) == 1 and stored[0]["download_attempts"] == 1
          and stored[0]["download_state"] == "fallback")
    SCRIPTED.pop(url)
    seen_downloads = []
    pipeline_v2.article_fetcher = types.SimpleNamespace(
        download_all=lambda urls, **kwargs: seen_downloads.extend(urls) or []
    )
    pipeline_v2.process_queue([dict(stored[0])], write=True, progress=lambda *a: None)
    check(f"{label} fallback retry does not redownload the permanent URL",
          not seen_downloads and db.get_pending(10)[0]["download_attempts"] == 1)
    db.remove_pending([stored[0]["content_hash"]])
extract.extract_from_articles = original_extract
pipeline_v2.article_fetcher = types.SimpleNamespace(download_all=scripted_download)

# ------------------------------------------------------------- ALIP_DB switch
print("\n4. RUN AGAINST A COPY WITH THE ALIP_DB SWITCH")
code = "from alip.database import db; print(db.DB_PATH)"
plain = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env={k: v for k, v in os.environ.items() if k != "ALIP_DB"}).stdout.strip()
switched = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env={**os.environ, "ALIP_DB": "alip_live_test.db"}).stdout.strip()
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
check("default database is anchored at the project root",
      plain == os.path.join(project_root, "alip.db"), plain)
check("relative ALIP_DB is anchored at the project root",
      switched == os.path.join(project_root, "alip_live_test.db"), switched)

fresh()
for f in (TEST_DB, TEST_DB + ".bak_before_v1", TEST_DB + ".bak_before_v2",
          TEST_DB + ".bak_before_v3"):
    if os.path.exists(f):
        os.remove(f)
shutil.rmtree(TEST_EXPORTS, ignore_errors=True)
print(f"\n{sum(results)}/{len(results)} checks passed.  (No network and no Gemini call; test files removed.)")
