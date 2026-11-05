import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""
stage2_check.py
---------------
Offline check of Pass 1 (triage.py) and the new scan path (pipeline_v2.py).
Gemini, Google News and config are replaced by fakes, so this makes NO API call
and needs no internet. It uses its own temporary database and folder.

    python -m tests.stage2_check
"""
import csv
import json
import os
import re
import shutil
import sys
import types

# ---------------------------------------------------------------- fakes
class GeminiExtractionError(Exception):
    pass

FAKE = {"fail": False, "calls": 0, "drop_vague": True}


def _clean(raw):
    return re.sub(r"^```json|```$", "", raw.strip(), flags=re.MULTILINE).strip()


def _fake_gemini(prompt):
    """Labels numbered headlines by keyword; simulates real-world slips."""
    FAKE["calls"] += 1
    if FAKE["fail"]:
        raise RuntimeError("503 UNAVAILABLE high demand")
    out = []
    for m in re.finditer(r"^(\d+)\. (.+)$", prompt.split("HEADLINES:\n")[1], flags=re.MULTILINE):
        i, title = int(m.group(1)), m.group(2)
        if "New CEO named at company" in title and FAKE["drop_vague"]:
            continue                                  # Gemini forgets this one
        if "Hotels" in title:
            out.append({"i": i, "label": "irrelevant", "category": None})
        elif "names" in title and "IndiGo" in title:
            out.append({"i": i, "label": "movement", "category": None})
        elif "MRO" in title:
            out.append({"i": i, "label": "news", "category": "mro"})
        else:
            out.append({"i": i, "label": "news", "category": "airlines"})
    return types.SimpleNamespace(text="```json\n" + json.dumps(out) + "\n```")


ai = types.ModuleType("ai_client")
ai.GeminiExtractionError = GeminiExtractionError
ai._call_gemini_with_retry = _fake_gemini
ai._clean_json_response = _clean
sys.modules["ai_client"] = ai
sys.modules["alip.ai.ai_client"] = ai

cfg = types.ModuleType("config")
cfg.GOOGLE_NEWS_QUERIES = ["q1", "q2"]
cfg.GOOGLE_NEWS_REGIONS = [{"gl": "US"}, {"gl": "IN"}]
cfg.FETCH_CONCURRENCY = 2
sys.modules["config"] = cfg
sys.modules["alip.config"] = cfg

SHARED = [
    "IndiGo names Rahul Sharma as CEO - Economic Times | https://et.com/a",
    "Choice Hotels names new president and CEO - Hotel Dive | https://hd.com/b",
    "MRO firm signs engine repair deal - AIN | https://ain.com/c",
    "New CEO named at company - Somewhere | https://x.com/vague",
]


def _fake_fetch(query, region):
    shared = list(SHARED)
    if region["gl"] == "IN":
        shared[0] = shared[0].replace(
            "https://et.com/a", "https://et.com/a?utm_source=regional_feed")
    return shared + [f"Generic aviation story {query} {region['gl']} - Site | https://s.com/{query}{region['gl']}"]


gn = types.ModuleType("sources.google_news")
gn.fetch_headlines = _fake_fetch
af = types.ModuleType("sources.article_fetcher")       # pipeline_v2 imports it too
af.download_all = lambda urls, **kwargs: []
pkg = types.ModuleType("sources")
pkg.google_news = gn
pkg.article_fetcher = af
sys.modules["sources"] = pkg
sys.modules["sources.google_news"] = gn
sys.modules["sources.article_fetcher"] = af

from alip.database import db  # noqa: E402
from alip.core import triage, pipeline_v2  # noqa: E402

TEST_DB, TEST_EXPORTS = "alip_stage2_test.db", "stage2_test_exports"
results = []


def check(label, ok, detail=""):
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"   ({detail})" if detail else ""))


def fresh():
    for f in (TEST_DB, TEST_DB + ".bak_before_v1"):
        if os.path.exists(f):
            os.remove(f)
    shutil.rmtree(TEST_EXPORTS, ignore_errors=True)
    db.DB_PATH = TEST_DB
    pipeline_v2.EXPORT_DIR = TEST_EXPORTS
    FAKE.update(fail=False, calls=0, drop_vague=True)
    db.init_db()


def count(table):
    c = db.get_connection()
    n = c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    c.close()
    return n


quiet = lambda *_a, **_k: None

# ------------------------------------------------------------------ prompt
print("\n1. THE PROMPT")
titles = ["IndiGo names Rahul Sharma as CEO - ET", "Airport reopens runway - AIN"]
p = triage.build_triage_prompt(titles)
check("every headline is numbered in the prompt", "1. IndiGo names" in p and "2. Airport reopens" in p)
check("policy: senior roles + moving to/from aviation", "moving to or from" in p and "vice president" in p)
check("'unsure' rule and 'never irrelevant' rule present", '"unsure"' in p and "NEVER use \"irrelevant\"" in p)
check("all news categories listed", all(c in p for c in triage.NEWS_CATEGORIES))
check("URLs are not sent to Gemini", "http" not in triage.build_triage_prompt(
    [triage.split_line("Some title - X | https://example.com/page")[0]]))

# ------------------------------------------------------------------ parsing
print("\n2. PARSING GEMINI'S ANSWER")
raw = json.dumps([
    {"i": 1, "label": "movement", "category": "mro"},       # category ignored for non-news
    {"i": 2, "label": "NEWS", "category": "Airlines"},      # case-insensitive
    {"i": 3, "label": "news", "category": "gadgets"},       # invalid category
    {"i": 4, "label": "maybe"},                             # invalid label
    {"i": 1, "label": "irrelevant"},                        # duplicate index: first wins
    {"i": 99, "label": "news", "category": "mro"},          # out of range
    # i=5 missing entirely
])
res, st = triage.parse_triage_response("```json\n" + raw + "\n```", 5)
check("exactly one result per headline", len(res) == 5)
check("movement keeps no category", res[0]["label"] == "movement" and res[0]["category"] is None)
check("label and category are case-insensitive", res[1]["label"] == "news" and res[1]["category"] == "airlines")
check("invalid category -> other_aviation", res[2]["category"] == "other_aviation")
check("invalid label -> unsure (never irrelevant)", res[3]["label"] == "unsure")
check("missing entry -> unsure (never irrelevant)", res[4]["label"] == "unsure" and res[4]["note"] == "missing_from_answer")
check("first answer wins for a duplicated index", res[0]["label"] == "movement")
check("problems are counted", st == {"missing": 1, "bad_label": 1, "bad_category": 1}, str(st))
for bad, name in (("not json at all", "garbage text"), ('{"a": 1}', "JSON object instead of list")):
    try:
        triage.parse_triage_response(bad, 3)
        check(f"{name} raises GeminiExtractionError", False)
    except GeminiExtractionError:
        check(f"{name} raises GeminiExtractionError", True)

# ----------------------------------------------------------------- chunking
print("\n3. BATCHING AND FAILURE")
triage.TRIAGE_BATCH_SIZE = 3
lines = [f"MRO deal {i} - AIN | https://a.com/{i}" for i in range(8)]
fresh()
out = triage.triage_headlines(lines)
check("8 headlines with batch size 3 = 3 calls", FAKE["calls"] == 3, f"{FAKE['calls']} calls")
check("all 8 labelled", all(r is not None for r in out))
fresh()
calls = {"n": 0}
orig = ai._call_gemini_with_retry


def flaky(prompt):
    calls["n"] += 1
    if calls["n"] == 2:
        raise RuntimeError("503 UNAVAILABLE")
    return orig(prompt)


triage._call_gemini_with_retry = flaky
out = triage.triage_headlines(lines)
triage._call_gemini_with_retry = orig
check("a failed batch yields None only for its own headlines",
      [r is None for r in out] == [False] * 3 + [True] * 3 + [False] * 2)
triage.TRIAGE_BATCH_SIZE = 100

# ------------------------------------------------------------ live pipeline
print("\n4. LIVE SCAN (fake feeds, fake Gemini, temporary database)")
fresh()
s = pipeline_v2.run_stage2(progress=quiet)
check("8 unique headlines after URL dedupe across regions", s["triaged"] == 8, f"{s['triaged']}")
check("counts: 1 movement, 1 irrelevant, 5 news, 1 unsure",
      (s["movement"], s["irrelevant"], s["news"], s["unsure"]) == (1, 1, 5, 1),
      str({k: s[k] for k in ("movement", "irrelevant", "news", "unsure")}))
check("queue holds everything except the irrelevant one", count("pending_articles") == 7)
check("all 8 headlines marked processed", count("processed_items") == 8)
c = db.get_connection()
kinds = dict(c.execute("SELECT kind, COUNT(*) FROM pending_articles GROUP BY kind").fetchall())
mro = c.execute("SELECT category FROM pending_articles WHERE headline LIKE 'MRO firm%'").fetchone()
c.close()
check("queue kinds are movement=1, news=5, unsure=1", kinds == {"movement": 1, "news": 5, "unsure": 1}, str(kinds))
check("news category carried into the queue", mro and mro[0] == "mro")
check("review CSV written with a row per headline",
      len(list(csv.DictReader(open(s["review_csv"], encoding="utf-8-sig")))) == 8)

calls_before = FAKE["calls"]
s2 = pipeline_v2.run_stage2(progress=quiet)
check("second scan: nothing new, Gemini not called", s2["triaged"] == 0 and FAKE["calls"] == calls_before)
gn.fetch_headlines = lambda *_a: [
    "Updated syndication headline - ET | https://et.com/a?utm_campaign=regional"
]
s3 = pipeline_v2.run_stage2(progress=quiet)
check("same article with a new headline and tracking URL is not reprocessed",
      s3["triaged"] == 0 and FAKE["calls"] == calls_before)
gn.fetch_headlines = _fake_fetch

# ------------------------------------------------------------- failure path
print("\n5. WHEN GEMINI FAILS")
fresh()
FAKE["fail"] = True
s = pipeline_v2.run_stage2(progress=quiet)
check("all headlines counted as failed", s["failed"] == 8)
check("nothing marked processed, nothing queued", count("processed_items") == 0 and count("pending_articles") == 0)
FAKE["fail"] = False
s = pipeline_v2.run_stage2(progress=quiet)
check("next run retries all 8", s["triaged"] == 8 and count("processed_items") == 8)

# ------------------------------------------------------------------- limit
print("\n6. --limit")
fresh()
s = pipeline_v2.run_stage2(limit=3, progress=quiet)
check("only 3 triaged and marked", s["triaged"] == 3 and count("processed_items") == 3)
s = pipeline_v2.run_stage2(progress=quiet)
check("the other 5 are still new next run", s["triaged"] == 5)

# ----------------------------------------------------------------- preview
print("\n7. PREVIEW MODE")
fresh()
os.makedirs(TEST_EXPORTS, exist_ok=True)
src = os.path.join(TEST_EXPORTS, "old.csv")
with open(src, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(["source_type", "headline_or_post_text", "url", "status"])
    w.writerow(["news", "IndiGo names Rahul Sharma as CEO - ET", "https://et.com/a", "EXTRACTED"])
    w.writerow(["news", "IndiGo names Rahul Sharma as CEO - ET", "https://et.com/a", "EXTRACTED"])  # dup url
    w.writerow(["news", "Choice Hotels names CEO - Hotel Dive", "https://hd.com/b", "REJECTED"])
    w.writerow(["linkedin", "some post", "https://linkedin.com/p", "REJECTED"])
s = pipeline_v2.run_stage2(preview_csv=src, progress=quiet)
check("duplicate URLs and LinkedIn rows ignored", s["triaged"] == 2)
check("preview writes NOTHING to the database", count("processed_items") == 0 and count("pending_articles") == 0)
check("preview still writes the review CSV", os.path.exists(s["review_csv"]))

fresh()
for f in (TEST_DB, TEST_DB + ".bak_before_v1"):
    if os.path.exists(f):
        os.remove(f)
shutil.rmtree(TEST_EXPORTS, ignore_errors=True)
print(f"\n{sum(results)}/{len(results)} checks passed.  (No Gemini call was made; test files removed.)")
