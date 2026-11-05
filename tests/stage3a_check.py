import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""
stage3a_check.py
----------------
Offline check of Pass 2 (extract.py) and the queue processing in pipeline_v2.py.
Gemini, Google News, article downloads and config are replaced by fakes, so this
makes NO API call and needs no internet. It uses its own temporary database.

    python -m tests.stage3a_check
"""
import csv
import json
import os
import re
import shutil
import sys
import types
from datetime import date

# ------------------------------------------------------------------ fakes
class GeminiExtractionError(Exception):
    pass


FAKE = {"calls": 0, "pass2_calls": 0, "fail_pass2_call": None, "fail_error": "503 UNAVAILABLE"}


def _clean(raw):
    return re.sub(r"^```json|```$", "", raw.strip(), flags=re.MULTILINE).strip()


# keyword in the HEADLINE -> what the fake Gemini answers for that article
SCRIPT = {
    "Gebremariam as CEO": [dict(type="movement", text_quality="good", executive_name="Tewolde Gebremariam",
        change_type="appointment", new_role="CEO and Managing Director", company="Air India",
        previous_role="Group CEO", previous_company="Ethiopian Airlines Group",
        predecessor="Campbell Wilson", effective_date="August 1", confidence="high",
        summary="Air India has named a new chief executive.", notes=None)],
    "Aswin K": [dict(type="movement", text_quality="good", executive_name="Aswin K",
        change_type="appointment", new_role="General Manager, India", company="Singapore Airlines",
        previous_role="General Manager, Italy", effective_date="2026-08-01", confidence="high",
        summary="Singapore Airlines has a new India head.")],
    "Steve Johnson": [dict(type="movement", text_quality="good", executive_name="Steve Johnson",
        change_type="retirement", new_role=None, company="American Airlines",
        previous_role="Vice Chair and Chief Strategy Officer", effective_date="year-end 2026",
        confidence="high", summary="A senior executive will retire.")],
    "BAAM Appointments": [
        dict(type="movement", text_quality="good", executive_name="Aaron Colt", change_type="promotion",
             new_role="FBO Safety Manager", company="ACI Jet", confidence="medium", summary="Promotion one."),
        dict(type="movement", text_quality="good", executive_name="Jane Roe", change_type="appointment",
             new_role="Director of Maintenance", company="Gamma Aviation", confidence="medium", summary="Promotion two.")],
    "FedEx shows off": [dict(type="news", text_quality="good", category="cargo",
        title="FedEx Debuts Retro 777F", summary="FedEx unveiled a heritage-livery freighter.")],
    "dog abandoned": [dict(type="irrelevant", text_quality="good")],
    "Thin Article": [dict(type="news", text_quality="good", category="airlines",
        title="Carrier Posts Results", summary="This summary must be discarded because the text was thin.")],
    "ECS Group names Hernandez": [dict(type="movement", text_quality="good", executive_name="Hernandez",
        change_type="appointment", new_role="Americas COO", company="ECS Group", confidence="high",
        summary="This summary must be discarded because the text was missing.")],
    "Weird Values": [dict(type="news", text_quality="good", category="gadgets",
        title="Odd Category", summary="A summary.")],
    "Odd Move": [dict(type="movement", text_quality="good", executive_name="Pat Quinn", change_type="hired",
        new_role="CFO", company="Delta Air", confidence="maybe", summary="A summary.")],
    "Aegean Airlines appoints new CEO": [dict(type="movement", text_quality="good", executive_name=None,
        change_type="appointment", new_role="CEO", company="Aegean Airlines", confidence="medium")],
    "Tewolde Gebremariam new chief": [dict(type="movement", text_quality="good", executive_name="Tewolde Gebremariam",
        change_type="appointment", new_role="Chief Executive", company="Air India", confidence="high",
        summary="A second outlet reports the same appointment.")],
    # "Silent Article": Gemini returns nothing for it
}


def fake_gemini(prompt):
    FAKE["calls"] += 1
    if "ARTICLES:" in prompt:                                    # ---- Pass 2
        FAKE["pass2_calls"] += 1
        if FAKE["fail_pass2_call"] == FAKE["pass2_calls"]:
            raise RuntimeError(FAKE["fail_error"])
        out = []
        for m in re.finditer(r"--- ARTICLE (\d+) ---\nHEADLINE: (.*)\nTEXT: ", prompt):
            aid, headline = int(m.group(1)), m.group(2)
            for key, objs in SCRIPT.items():
                if key in headline:
                    out += [{**o, "article_id": aid} for o in objs]
        return types.SimpleNamespace(text="```json\n" + json.dumps(out) + "\n```")
    out = []                                                      # ---- Pass 1
    for m in re.finditer(r"^(\d+)\. (.+)$", prompt.split("HEADLINES:\n")[1], flags=re.MULTILINE):
        label = "irrelevant" if "dog abandoned" in m.group(2) else "unsure"
        out.append({"i": int(m.group(1)), "label": label, "category": None})
    return types.SimpleNamespace(text=json.dumps(out))


ai = types.ModuleType("ai_client")
ai.GeminiExtractionError = GeminiExtractionError
ai._call_gemini_with_retry = fake_gemini
ai._clean_json_response = _clean
sys.modules["ai_client"] = ai
sys.modules["alip.ai.ai_client"] = ai

cfg = types.ModuleType("config")
cfg.GOOGLE_NEWS_QUERIES, cfg.GOOGLE_NEWS_REGIONS, cfg.FETCH_CONCURRENCY = ["q1"], [{"gl": "US"}, {"gl": "IN"}], 2
sys.modules["config"] = cfg
sys.modules["alip.config"] = cfg

LONG = "Body text of a real article. " * 40            # about 1,100 characters = good
ARTICLES = [   # (headline, url, text, hint)
    ("Air India appoints Gebremariam as CEO & MD - BusinessLine", "https://bl.com/1", LONG, "ok"),
    ("Singapore Airlines Appoints Aswin K As India GM - ETV Bharat", "https://etv.com/2", LONG, "ok"),
    ("American Airlines executive Steve Johnson to retire - ECIKS", "https://ec.com/3", LONG, "ok"),
    ("BAAM Appointments: ACI Jet, Gamma Aviation & More - Aviation Week", "https://aw.com/4", LONG, "ok"),
    ("FedEx shows off retro-livery 777F - Air Cargo News", "https://acn.com/5", LONG, "ok"),
    ("The dog abandoned at the airport has a forever home - Yahoo", "https://y.com/6", LONG, "ok"),
    ("Thin Article about results - Somewhere", "https://s.com/7", "Short teaser text only.", "thin"),
    ("ECS Group names Hernandez as Americas COO - Air Cargo News", "https://acn.com/8", None, "blocked"),
    ("Weird Values story - Site", "https://s.com/9", LONG, "ok"),
    ("Odd Move at Delta Air - Site", "https://s.com/10", LONG, "ok"),
    ("Silent Article that Gemini forgets - Site", "https://s.com/11", LONG, "ok"),
    ("Aegean Airlines appoints new CEO - Travel Radar", "https://tr.com/12", LONG, "ok"),
    ("Air India names Tewolde Gebremariam new chief - Mint", "https://mint.com/13", LONG, "ok"),
]
DL = {u: {"url": u, "text": t, "hint": h, "chars": len(t or "")} for _, u, t, h in ARTICLES}

af = types.ModuleType("sources.article_fetcher")
af.download_all = lambda urls, **kwargs: [DL[u] for u in urls]
gn = types.ModuleType("sources.google_news")
gn.fetch_headlines = lambda q, r: [f"{h} | {u}" for h, u, _, _ in ARTICLES]
pkg = types.ModuleType("sources")
pkg.google_news, pkg.article_fetcher = gn, af
sys.modules.update({"sources": pkg, "sources.google_news": gn, "sources.article_fetcher": af})

from alip.database import db  # noqa: E402
from alip.ai import extract  # noqa: E402
from alip.core import pipeline_v2, triage  # noqa: E402

TEST_DB, TEST_EXPORTS = "alip_stage3a_test.db", "stage3a_test_exports"
results = []


def check(label, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"   ({detail})" if detail else ""))


def fresh():
    for f in (TEST_DB, TEST_DB + ".bak_before_v1", TEST_DB + ".bak_before_v2",
              TEST_DB + ".bak_before_v3"):
        if os.path.exists(f):
            os.remove(f)
    shutil.rmtree(TEST_EXPORTS, ignore_errors=True)
    db.DB_PATH, pipeline_v2.EXPORT_DIR = TEST_DB, TEST_EXPORTS
    FAKE.update(calls=0, pass2_calls=0, fail_pass2_call=None, fail_error="503 UNAVAILABLE")
    db.init_db()


def rows(sql, *a):
    c = db.get_connection()
    import sqlite3
    c.row_factory = sqlite3.Row
    r = c.execute(sql, a).fetchall()
    c.close()
    return r


def count(table):
    return rows(f"SELECT COUNT(*) n FROM {table}")[0]["n"]


quiet = lambda *_a, **_k: None

# ------------------------------------------------------------------ helpers
print("\n1. SMALL HELPERS")
check("ISO date accepted", extract.parse_iso_date("2026-08-01") == "2026-08-01")
check("'August 1' rejected", extract.parse_iso_date("August 1") is None)
check("impossible date rejected", extract.parse_iso_date("2026-02-31") is None)
check("'null' text becomes None", extract._clean("null") is None and extract._clean(" N/A ") is None)
check("source name from headline suffix", extract.source_name_from_title("A big story - Economic Times") == "Economic Times")
check("no suffix -> no source name", extract.source_name_from_title("A big story with no source") is None)
check("title without source", extract.title_without_source("A big story - Economic Times") == "A big story")
check("text quality: worse one wins", extract.worse_quality("good", "thin") == "thin"
      and extract.worse_quality("missing", "good") == "missing")
check("one-word name -> confidence low", extract._normalise_confidence("high", "Hernandez", "good") == "low")
check("poor text caps confidence at medium", extract._normalise_confidence("high", "Ann Lee", "thin") == "medium")
check("garbage confidence -> medium", extract._normalise_confidence("maybe", "Ann Lee", "good") == "medium")

# ------------------------------------------------------------------- prompt
print("\n2. THE PASS 2 PROMPT")
items = [{"headline": "X names Y - Z", "url": "https://secret.example/1", "text": "Body", "hint": "ok"},
         {"headline": "No text one", "url": "https://secret.example/2", "text": None, "hint": "blocked"}]
p = extract.build_pass2_prompt(items, today=date(2026, 10, 27))
check("today's date is given (for year inference)", "2026-10-27" in p)
check("association head counts as a movement", "industry association" in p and "managing director" in p)
check("one object per person for roundups", "repeating the article_id" in p)
check("missing text is flagged for Gemini", "(article text unavailable" in p)
check("URLs are not sent", "secret.example" not in p)
check("dates must be ISO", "YYYY-MM-DD" in p)
check("Pass 1's label is not part of the input", "label" not in p.split("ARTICLES:")[1])

# ------------------------------------------------------------------ parsing
print("\n3. PARSING")
for bad, name in (("nope", "garbage"), ('{"a": 1}', "an object instead of a list")):
    try:
        extract.parse_pass2_response(bad, items)
        check(f"{name} raises GeminiExtractionError", False)
    except GeminiExtractionError:
        check(f"{name} raises GeminiExtractionError", True)
out, st = extract.parse_pass2_response(json.dumps([{"article_id": 99, "type": "news"}]), items)
check("unknown article_id ignored, items stay 'missing'", all(o["status"] == "missing" for o in out) and st["bad_id"] == 1)
out, st = extract.parse_pass2_response(json.dumps([{"article_id": 1, "type": "poem"}]), items)
check("unknown type ignored, item stays 'missing'", out[0]["status"] == "missing" and st["bad_type"] == 1)

# ---------------------------------------------------- the 13 realistic articles
print("\n4. PASS 2 ON 13 REALISTIC ARTICLES (fake Gemini, 2 batches)")
fresh()
q_items = [{"headline": h, "url": u, "text": t, "hint": hint, "source_name": extract.source_name_from_title(h)}
           for h, u, t, hint in ARTICLES]
outs = extract.extract_from_articles(q_items)
check("13 articles = 2 Gemini calls (10 + 3)", FAKE["pass2_calls"] == 2, f"{FAKE['pass2_calls']} calls")
check("one outcome per article", len(outs) == 13)
m = outs[0]["movements"][0]
check("Air India: FULL name from the article body", m.executive_name == "Tewolde Gebremariam")
check("Air India: previous role, previous company, predecessor kept",
      (m.previous_role, m.previous_company, m.predecessor) == ("Group CEO", "Ethiopian Airlines Group", "Campbell Wilson"))
check("Air India: 'August 1' (no year) becomes None, not a wrong date", m.effective_date is None)
check("Air India: summary kept (text was good)", m.summary and m.text_quality == "good")
check("Air India: source name taken from the headline", m.source_name == "BusinessLine")
check("Singapore: valid ISO date kept", outs[1]["movements"][0].effective_date == "2026-08-01")
r = outs[2]["movements"][0]
check("Retirement: change_type kept, no new role, previous role kept",
      (r.change_type, r.new_role, r.previous_role) == ("retirement", "", "Vice Chair and Chief Strategy Officer"))
check("Retirement: vague date 'year-end 2026' becomes None", r.effective_date is None)
check("Roundup: two movements from one article", [x.executive_name for x in outs[3]["movements"]] == ["Aaron Colt", "Jane Roe"])
check("News: category and clean title", outs[4]["news"].category == "cargo" and outs[4]["news"].title == "FedEx Debuts Retro 777F")
check("Irrelevant article recorded as irrelevant", outs[5]["irrelevant"] and outs[5]["status"] == "ok")
n = outs[6]["news"]
check("THIN text: Gemini said good, code downgrades to thin and DROPS the summary",
      n.text_quality == "thin" and n.summary is None)
h = outs[7]["movements"][0]
check("BLOCKED article: quality 'missing', summary dropped", h.text_quality == "missing" and h.summary is None)
check("BLOCKED + one-word name: confidence low", h.confidence == "low")
check("Invalid category corrected to other_aviation", outs[8]["news"].category == "other_aviation")
check("Invalid change_type -> None, garbage confidence -> medium",
      outs[9]["movements"][0].change_type is None and outs[9]["movements"][0].confidence == "medium")
check("Article Gemini forgot is 'missing' (will be retried)", outs[10]["status"] == "missing")
check("Movement with no name is dropped with a reason, not retried",
      outs[11]["status"] == "ok" and outs[11]["dropped"] == ["movement_without_name_or_company"]
      and not outs[11]["movements"])

# ------------------------------------------------------------ batch failure
print("\n5. A FAILED BATCH")
FAKE.update(pass2_calls=0, fail_pass2_call=2)
outs = extract.extract_from_articles(q_items)
check("first 10 fine, last 3 marked failed",
      [o["status"] for o in outs[:10]].count("failed") == 0 and [o["status"] for o in outs[10:]] == ["failed"] * 3)
FAKE["fail_pass2_call"] = None

# ------------------------------------------------------ queue -> database
print("\n6. QUEUE -> DOWNLOAD -> PASS 2 -> DATABASE")
fresh()
for h_, u, _t, _hint in ARTICLES:
    db.add_pending(db.hash_content(f"{h_} | {u}"), h_, u, None, "unsure")
pending = [dict(r) for r in db.get_pending(30, 3)]
s = pipeline_v2.process_queue(pending, write=True, progress=quiet)
check("Air India saved with every field",
      (lambda r: r and r[0]["previous_role"] == "Group CEO" and r[0]["predecessor"] == "Campbell Wilson"
       and r[0]["summary"] and r[0]["source_name"] == "BusinessLine"
       and r[0]["text_quality"] == "good")(rows("SELECT * FROM moves WHERE name_key='gebremariam tewolde'")))
check("Second outlet's Gebremariam MERGED, link kept",
      s["movement_merged"] == 1 and len(rows("SELECT * FROM moves WHERE name_key='gebremariam tewolde'")) == 1
      and rows("SELECT COUNT(*) n FROM move_sources WHERE move_id=(SELECT id FROM moves WHERE name_key='gebremariam tewolde')")[0]["n"] == 2)
check("7 distinct moves saved", count("moves") == 7, f"{count('moves')}")
check("3 news items saved", count("news") == 3, f"{count('news')}")
hr = rows("SELECT * FROM moves WHERE company='ECS Group'")[0]
check("blocked-article move: low confidence, flagged for review, no summary",
      hr["confidence"] == "low" and hr["needs_review"] == 1 and hr["summary"] is None)
check("retirement saved as retirement with empty new_role",
      (lambda r: r["change_type"] == "retirement" and r["new_role"] == "")(rows("SELECT * FROM moves WHERE company='American Airlines'")[0]))
left = [r["headline"] for r in db.get_pending(30, 3)]
check("only the forgotten article stays queued, attempts = 1",
      left == [ARTICLES[10][0]]
      and rows("SELECT download_attempts FROM pending_articles")[0]["download_attempts"] == 0,
      str(left))
completed_hashes = [
    db.hash_content(f"{headline} | {url}")
    for i, (headline, url, _text, _hint) in enumerate(ARTICLES)
    if i != 10
]
check("completed articles are removed and their fingerprints recorded",
      all(db.is_already_processed(h) for h in completed_hashes)
      and count("pending_articles") == 1)
check("irrelevant + dropped articles left the queue", s["irrelevant"] == 1 and s["dropped"] == 1)
check("results CSV written", os.path.exists(s["csv"]) and len(list(csv.DictReader(open(s["csv"], encoding="utf-8-sig")))) >= 13)

for _ in range(2):
    rr = [dict(r) for r in db.get_pending(30, 3)]
    s2 = pipeline_v2.process_queue(rr, write=True, progress=quiet)
check("repeated missing Gemini output remains queued without download retries",
      s2["gave_up"] == 0 and s2["retry_gemini"] == 1
      and db.get_pending(30, 3)[0]["download_attempts"] == 0)
failed_hash = db.hash_content(f"{ARTICLES[10][0]} | {ARTICLES[10][1]}")
check("Gemini omissions are not recorded as Pass 2 completion",
      count("pending_articles") == 1 and not db.is_already_processed(failed_hash))

# ------------------------------------------------------------- failed batch live
print("\n7. GEMINI FAILS WHILE PROCESSING THE QUEUE")
fresh()
for h_, u, _t, _hint in ARTICLES[:3]:
    db.add_pending(db.hash_content(f"{h_} | {u}"), h_, u, None, "unsure")
FAKE.update(pass2_calls=0, fail_pass2_call=None)
for error in ("503 UNAVAILABLE", "429 RESOURCE_EXHAUSTED", "network timeout"):
    FAKE["fail_error"] = error
    FAKE["fail_pass2_call"] = FAKE["pass2_calls"] + 1
    s = pipeline_v2.process_queue([dict(r) for r in db.get_pending(30, 3)],
                                  write=True, progress=quiet)
    check(f"{error}: failed batch stays queued without consuming downloads",
          count("moves") == 0 and len(db.get_pending(30, 3)) == 3
          and all(r["download_attempts"] == 0 for r in rows("SELECT * FROM pending_articles"))
          and count("processed_items") == 0 and s["retry_gemini"] == 3)
FAKE["fail_pass2_call"] = None
s = pipeline_v2.process_queue([dict(r) for r in db.get_pending(30, 3)],
                              write=True, progress=quiet)
check("Gemini success after repeated API failures saves and completes all articles",
      s["movement_saved"] == 3 and count("pending_articles") == 0
      and count("processed_items") == 3)

# ----------------------------------------------------------------- preview
print("\n8. PREVIEW MODE WRITES NOTHING")
fresh()
os.makedirs(TEST_EXPORTS, exist_ok=True)
src = os.path.join(TEST_EXPORTS, "old.csv")
with open(src, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(["source_type", "headline_or_post_text", "url", "status"])
    for h_, u, _t, _hint in ARTICLES[:5] + ARTICLES[5:6]:
        w.writerow(["news", h_, u, "x"])
printed = []
s = pipeline_v2.run_full(preview_csv=src, limit=10, pass2=True, progress=lambda *a: printed.append(" ".join(map(str, a))))
check("Pass 1 skipped the dog story, 5 articles went to Pass 2", s["irrelevant"] == 1 and s["pass2"]["articles"] == 5)
check("preview JSON was printed", any("PASS 2 JSON (preview)" in p for p in printed))
check("database untouched (moves, news, queue, processed)",
      count("moves") == 0 and count("news") == 0 and count("pending_articles") == 0 and count("processed_items") == 0)
check("preview without --pass2 stops after Pass 1", "pass2" not in pipeline_v2.run_full(
    preview_csv=src, limit=10, pass2=False, progress=quiet))

# --------------------------------------------------------------- live, full
print("\n9. LIVE RUN: FETCH -> PASS 1 -> QUEUE -> PASS 2 -> SAVE")
fresh()
s = pipeline_v2.run_full(progress=quiet)
check("1 Pass 1 call + 2 Pass 2 calls (12 queued articles)", FAKE["calls"] == 3, f"{FAKE['calls']} calls")
check("moves and news saved by the full run", count("moves") == 7 and count("news") == 3)
check("queue left with only the forgotten article", count("pending_articles") == 1)
check("all 13 headlines marked processed", count("processed_items") == 13)
calls_before = FAKE["calls"]
s = pipeline_v2.run_full(progress=quiet)
check("second run: nothing new; only the retry article is read (1 Pass 2 call)",
      FAKE["calls"] == calls_before + 1)
s = pipeline_v2.run_full(triage_only=True, progress=quiet)
check("--triage-only never reads articles", "pass2" not in s)

fresh()
shutil.rmtree(TEST_EXPORTS, ignore_errors=True)
for f in (TEST_DB, TEST_DB + ".bak_before_v1", TEST_DB + ".bak_before_v2"):
    if os.path.exists(f):
        os.remove(f)
print(f"\n{sum(results)}/{len(results)} checks passed.  (No Gemini call was made; test files removed.)")
