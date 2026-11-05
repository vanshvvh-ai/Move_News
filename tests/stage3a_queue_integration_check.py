import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""
Offline integration checks for Pass 2 retries and download fallback.
Uses the real ai_client retry wrapper, extract module, queue processor, and
SQLite functions with mocked Gemini/download responses and a temporary DB.

    python -m tests.stage3a_queue_integration_check
"""
import csv
import json
import os
import runpy
import sys
import tempfile
import types


class APIError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class FakeModels:
    def __init__(self):
        self.responses = []
        self.calls = 0
        self.prompts = []

    def generate_content(self, **kwargs):
        self.calls += 1
        self.prompts.append(kwargs["contents"])
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


fake_models = FakeModels()
genai = types.ModuleType("google.genai")
genai.Client = lambda **kwargs: types.SimpleNamespace(models=fake_models)
google = types.ModuleType("google")
google.__path__ = []
google.genai = genai
sys.modules["google"] = google
sys.modules["google.genai"] = genai

config = types.ModuleType("config")
config.GEMINI_API_KEY = "offline-integration-key"
config.GEMINI_MODEL = "offline-integration-model"
config.GOOGLE_NEWS_QUERIES = []
config.GOOGLE_NEWS_REGIONS = []
config.FETCH_CONCURRENCY = 1
sys.modules["config"] = config
sys.modules["alip.config"] = config

download_calls = {}
download_responses = {}


def fake_download_all(urls, **kwargs):
    results = []
    for url in urls:
        download_calls[url] = download_calls.get(url, 0) + 1
        response = download_responses[url]
        results.append(dict(response))
    return results


article_fetcher = types.ModuleType("sources.article_fetcher")
article_fetcher.download_all = fake_download_all
google_news = types.ModuleType("sources.google_news")
google_news.fetch_headlines = lambda *_: []
sources = types.ModuleType("sources")
sources.__path__ = []
sources.article_fetcher = article_fetcher
sources.google_news = google_news
sys.modules.update({
    "sources": sources,
    "sources.article_fetcher": article_fetcher,
    "sources.google_news": google_news,
})

from alip.ai import ai_client  # noqa: E402
from alip.database import db  # noqa: E402
from alip.core import pipeline_v2  # noqa: E402

results = []


def check(label, condition, detail=""):
    passed = bool(condition)
    results.append(passed)
    print(f"  [{'PASS' if passed else 'FAIL'}] {label}" +
          (f" ({detail})" if detail else ""))


def queue_article(headline, url):
    content_hash = db.hash_article_url(url)
    db.add_pending(content_hash, headline, url, None, "unsure")
    db.mark_processed(content_hash)
    return content_hash


def pending_rows():
    return [dict(row) for row in db.get_pending(20)]


def count(sql, args=()):
    conn = db.get_connection()
    try:
        return conn.execute(sql, args).fetchone()[0]
    finally:
        conn.close()


# def run_normal_cli_limit_20():
#     original_argv = sys.argv
#     try:
#         sys.argv = ["pipeline_v2.py", "--limit", "20"]
#         runpy.run_path(
#             os.path.join(os.path.dirname(__file__), "..", "pipeline_v2.py"),
#             run_name="__main__",
#         )
#     finally:
#         sys.argv = original_argv

def run_normal_cli_limit_20():
    pipeline_v2.main(["--limit", "20"])

with tempfile.TemporaryDirectory(prefix="alip-queue-integration-") as temp_dir:
    previous_cwd = os.getcwd()
    os.chdir(temp_dir)
    try:
        db.DB_PATH = os.path.join(temp_dir, "integration.db")
        pipeline_v2.EXPORT_DIR = os.path.join(temp_dir, "exports")
        db.init_db()
        original_sleep = ai_client.time.sleep
        delays = []
        ai_client.time.sleep = delays.append
        try:
            print("\n1. GEMINI 503 BATCH FAILURE AND NEXT-RUN RECOVERY")
            failure_articles = [
                (f"Aviation carrier names executive {index} - Source {index}",
                 f"https://carrier{index}.example.test/executive")
                for index in range(1, 11)
            ]
            failure_hashes = [
                queue_article(headline, url) for headline, url in failure_articles
            ]
            for _, url in failure_articles:
                download_responses[url] = {
                    "url": url, "text": "Detailed article body. " * 40,
                    "hint": "ok", "chars": 920,
                }

            processed_before_failure = count(
                "SELECT COUNT(*) FROM processed_items"
            )
            for label, error in (
                ("503 UNAVAILABLE", APIError(503, "UNAVAILABLE")),
                ("429 RESOURCE_EXHAUSTED", APIError(429, "RESOURCE_EXHAUSTED")),
                ("network timeout", TimeoutError("request timed out")),
            ):
                fake_models.responses = [
                    error for _ in range(ai_client._MAX_RETRIES)
                ]
                run_normal_cli_limit_20()
                after_failure = pending_rows()
                failure_number = len(delays) // 2
                check(f"{label}: normal CLI --limit 20 preserves all 10 pending articles",
                      {row["content_hash"] for row in after_failure}
                      == set(failure_hashes)
                      and len(after_failure) == 10)
                check(f"{label}: exactly 3 API attempts and 15-second delays",
                      fake_models.calls == failure_number * ai_client._MAX_RETRIES
                      and delays[-2:] == [15, 15])
                check(f"{label}: download attempts remain unchanged",
                      all(row["download_attempts"] == 0 for row in after_failure))
                check(f"{label}: no Pass 2 completion records were added",
                      all(db.is_already_processed(item_hash)
                          for item_hash in failure_hashes)
                      and count("SELECT COUNT(*) FROM processed_items")
                      == processed_before_failure == 10)
                failed_csv = max(
                    (os.path.join("exports", name)
                     for name in os.listdir("exports") if name.startswith("pass2_")),
                    key=os.path.getmtime,
                )
                with open(failed_csv, newline="", encoding="utf-8-sig") as file:
                    failed_csv_actions = [
                        row["action"] for row in csv.DictReader(file)
                    ]
                check(f"{label}: CSV marks all 10 articles RETRY_GEMINI",
                      len(failed_csv_actions) == 10
                      and all(action == "RETRY_GEMINI"
                              for action in failed_csv_actions))

            check("normal CLI sent the same 10 pending articles on every failed run",
                  len(fake_models.prompts) == 9
                  and all("Below are 10 articles" in prompt
                          for prompt in fake_models.prompts))

            fake_models.responses = [
                types.SimpleNamespace(text=json.dumps([
                    {
                        "article_id": article_id,
                        "type": "movement",
                        "text_quality": "good",
                        "executive_name": f"Executive Person {article_id}",
                        "change_type": "appointment",
                        "new_role": "Chief Executive Officer",
                        "company": f"Carrier {article_id} Airways",
                        "confidence": "high",
                        "summary": "Processing succeeded after retry.",
                    }
                    for article_id in range(1, 11)
                ]))
            ]
            run_normal_cli_limit_20()
            check("next normal CLI run retries the same 10 pending articles",
                  fake_models.calls == 10
                  and len(fake_models.prompts) == 10
                  and "Below are 10 articles" in fake_models.prompts[-1])
            check("successful recovery saves all 10 distinct movements",
                  count("SELECT COUNT(*) FROM moves") == 10
                  and count(
                      "SELECT COUNT(DISTINCT executive_name || '|' || company) FROM moves"
                  ) == 10)
            check("successful recovery removes all 10 queue entries",
                  count("SELECT COUNT(*) FROM pending_articles") == 0)
            check("successful recovery retains all 10 processed fingerprints",
                  all(db.is_already_processed(item_hash)
                      for item_hash in failure_hashes)
                  and count("SELECT COUNT(*) FROM processed_items") == 10)
            check("successful Gemini processing did not consume download attempts",
                  all(download_calls[url] == 4 for _, url in failure_articles))
            success_csv = max(
                (os.path.join("exports", name)
                 for name in os.listdir("exports") if name.startswith("pass2_")),
                key=os.path.getmtime,
            )
            with open(success_csv, newline="", encoding="utf-8-sig") as file:
                success_csv_actions = [
                    row["action"] for row in csv.DictReader(file)
                ]
            check("successful Pass 2 CSV marks all 10 rows MOVEMENT_SAVED",
                  len(success_csv_actions) == 10
                  and all(action == "MOVEMENT_SAVED"
                          for action in success_csv_actions))

            download_counts_after_success = dict(download_calls)
            run_normal_cli_limit_20()
            check("following normal run does not reprocess completed articles",
                  fake_models.calls == 10
                  and count("SELECT COUNT(*) FROM moves") == 10
                  and count("SELECT COUNT(*) FROM pending_articles") == 0
                  and download_calls == download_counts_after_success)

            print("\n2. THREE TEMPORARY DOWNLOAD ATTEMPTS AND HEADLINE FALLBACK")
            temp_headline = "Regional airline releases operating update - Source C"
            temp_url = "https://c.example.test/temporary"
            temp_hash = queue_article(temp_headline, temp_url)
            download_responses[temp_url] = {
                "url": temp_url, "text": None, "hint": "temporary", "chars": 0,
            }
            fallback_seen = []

            def check_fallback_response(prompt):
                conn = db.get_connection()
                try:
                    state = conn.execute(
                        """SELECT download_attempts, download_state
                           FROM pending_articles WHERE content_hash = ?""",
                        (temp_hash,),
                    ).fetchone()
                finally:
                    conn.close()
                fallback_seen.append(
                    (state[0] if state else None, state[1] if state else None,
                     "(article text unavailable" in prompt)
                )
                return types.SimpleNamespace(text=json.dumps([{
                    "article_id": 1,
                    "type": "news",
                    "text_quality": "missing",
                    "category": "airlines",
                    "title": "Headline-only Aviation Update",
                    "summary": None,
                }]))

            fake_models.responses = []
            api_calls_before_download_case = fake_models.calls
            for run_number in (1, 2):
                result = pipeline_v2.process_queue(
                    pending_rows(), write=True, progress=lambda *_: None
                )
                stored = pending_rows()
                check(f"temporary download attempt {run_number} remains queued",
                      len(stored) == 1
                      and stored[0]["download_attempts"] == run_number
                      and stored[0]["download_state"] == "pending"
                      and result["retry_download"] == 1)

            # A callable response lets the fake inspect persisted fallback state
            # and the actual prompt at the third-run API boundary.
            fake_models.responses = [None]
            original_generate = fake_models.generate_content

            def generate_with_fallback_prompt(**kwargs):
                if fake_models.responses and fake_models.responses[0] is None:
                    fake_models.responses[0] = check_fallback_response(kwargs["contents"])
                return original_generate(**kwargs)

            fake_models.generate_content = generate_with_fallback_prompt
            try:
                final_result = pipeline_v2.process_queue(
                    pending_rows(), write=True, progress=lambda *_: None
                )
            finally:
                fake_models.generate_content = original_generate

            check("download was attempted exactly 3 times",
                  download_calls[temp_url] == 3,
                  str(download_calls[temp_url]))
            check("third failure persisted fallback before Gemini processed it",
                  fallback_seen == [(3, "fallback", True)], str(fallback_seen))
            check("third-failure headline fallback was processed successfully",
                  final_result["news_saved"] == 1
                  and count("SELECT COUNT(*) FROM news WHERE title = ?",
                            ("Headline-only Aviation Update",)) == 1)
            check("fallback success removed the item and recorded completion",
                  count("SELECT COUNT(*) FROM pending_articles WHERE content_hash = ?",
                        (temp_hash,)) == 0
                  and db.is_already_processed(temp_hash))
            check("no Gemini request occurred for the first two download failures",
                  fake_models.calls == api_calls_before_download_case + 1)
        finally:
            ai_client.time.sleep = original_sleep
    finally:
        os.chdir(previous_cwd)

print(f"\n{sum(results)}/{len(results)} integration checks passed.")
if not all(results):
    raise SystemExit(1)

