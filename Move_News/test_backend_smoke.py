import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from alip import config
from alip.ai import extract
from alip.api import app as api
from alip.core import pipeline_v2
from sources import article_fetcher


class ArticleAgeSmokeTests(unittest.TestCase):
    def test_article_date_fallback_reads_meta_jsonld_and_time(self):
        samples = (
            (
                '<meta property="article:published_time" '
                'content="2026-01-02T03:04:05Z">',
                "2026-01-02T03:04:05+00:00",
            ),
            (
                '<script type="application/ld+json">'
                '{"@type":"NewsArticle","datePublished":"2026-01-03"}'
                "</script>",
                "2026-01-03T00:00:00+00:00",
            ),
            (
                '<time datetime="2026-01-04T05:06:07+02:00">Published</time>',
                "2026-01-04T03:06:07+00:00",
            ),
        )
        with patch.object(
            article_fetcher, "extract_metadata", return_value=SimpleNamespace(date=None)
        ):
            for markup, expected in samples:
                with self.subTest(markup=markup):
                    self.assertEqual(
                        article_fetcher._article_date(markup, "https://example.test/a"),
                        expected,
                    )

    def test_old_article_is_routed_general_and_processed_without_gemini(self):
        old_date = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
        item = {
            "content_hash": "old-hash",
            "headline": "Old airline leadership article",
            "url": "https://example.test/old",
            "published_at": "RSS-date",
            "snippet": "recent RSS snippet",
        }
        with (
            patch.object(pipeline_v2.prefilter, "classify_batch",
                         return_value=[{"probability": 0.9}]),
            patch.object(
                pipeline_v2.article_fetcher,
                "download_all",
                return_value=[{
                    "url": item["url"],
                    "text": "Short article",
                    "hint": "ok",
                    "article_date": old_date,
                }],
            ),
            patch.object(pipeline_v2.db, "get_pending_urls", return_value=set()),
            patch.object(pipeline_v2.db, "record_classification") as record,
            patch.object(pipeline_v2.db, "discard_old_article") as discard,
            patch.object(pipeline_v2.db, "add_pending") as add_pending,
            patch.object(pipeline_v2.extract, "extract_from_articles") as gemini,
        ):
            result = pipeline_v2.process_queue(
                [item],
                write=True,
                model=object(),
                already_deduplicated=True,
            )

        self.assertEqual(result["skipped_old_articles"], 1)
        self.assertEqual(result["general_news"], 1)
        self.assertEqual(record.call_args.args[2], "GENERAL_NEWS")
        self.assertEqual(record.call_args.args[5], "article_too_old")
        discard.assert_called_once_with("old-hash", item["url"])
        add_pending.assert_not_called()
        gemini.assert_not_called()

    def test_future_article_date_is_unknown_and_rss_date_is_kept(self):
        future_date = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        item = {
            "headline": "Recent article",
            "url": "https://example.test/recent",
            "published_at": "RSS-date",
            "snippet": "",
        }
        with (
            patch.object(
                pipeline_v2.prefilter,
                "classify_batch",
                return_value=[{"probability": 0.9}],
            ),
            patch.object(
                pipeline_v2.article_fetcher,
                "download_all",
                return_value=[{
                    "url": item["url"],
                    "text": "Short text",
                    "hint": "ok",
                    "article_date": future_date,
                }],
            ),
        ):
            scored = pipeline_v2._score_candidates([item], object(), progress=lambda _: None)

        self.assertIsNone(scored[0]["article_date"])
        self.assertFalse(scored[0]["article_too_old"])
        self.assertEqual(scored[0]["published_at"], "RSS-date")
        self.assertEqual(scored[0]["model_route"], "LEADERSHIP_CHANGE")

    def test_trafilatura_date_is_used_before_html_fallback(self):
        markup = '<meta property="article:published_time" content="2026-01-02">'
        with (
            patch.object(
                article_fetcher,
                "extract_metadata",
                return_value=SimpleNamespace(date="2026-01-01"),
            ),
        ):
            self.assertEqual(
                article_fetcher._article_date(markup, "https://example.test/a"),
                "2026-01-01T00:00:00+00:00",
            )

    def test_download_result_adds_date_without_changing_existing_keys(self):
        response = MagicMock()
        response.status_code = 200
        response.text = "<html><body>Article</body></html>"
        response.__enter__.return_value = response
        with (
            patch.object(article_fetcher.requests, "get", return_value=response),
            patch.object(
                article_fetcher,
                "_article_date",
                return_value="2026-01-01T00:00:00+00:00",
            ),
            patch.object(article_fetcher.trafilatura, "extract", return_value="Text"),
        ):
            result = article_fetcher.fetch_article_text("https://example.test/a")

        self.assertEqual(
            set(result),
            {"url", "text", "hint", "chars", "article_date"},
        )
        self.assertEqual(result["hint"], "thin")
        self.assertEqual(result["article_date"], "2026-01-01T00:00:00+00:00")


class RegionAndStopSmokeTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.fastapi_app)

    def test_regions_endpoint_and_scan_region_validation(self):
        with (
            patch.object(api.db, "create_scan_run") as create_run,
            patch.object(api, "_run_fetch_phase") as run_fetch,
        ):
            response = self.client.get("/api/regions")
            self.assertEqual(
                response.json(),
                [
                    {"code": str(region["gl"]), "label": api.REGION_LABELS.get(
                        str(region["gl"]), str(region["gl"])
                    )}
                    for region in config.GOOGLE_NEWS_REGIONS
                ],
            )
            accepted = self.client.post(
                "/api/scans", json={"regions": ["US", "US"]}
            )
            self.assertEqual(accepted.status_code, 202)
            self.assertEqual(create_run.call_args.args[1], ["US"])
            run_fetch.assert_called_once()

            create_run.reset_mock()
            defaulted = self.client.post("/api/scans", json={"regions": []})
            self.assertEqual(defaulted.status_code, 202)
            self.assertEqual(
                create_run.call_args.args[1],
                [str(region["gl"]).upper() for region in config.GOOGLE_NEWS_REGIONS],
            )
            omitted = self.client.post("/api/scans")
            self.assertEqual(omitted.status_code, 202)
            self.assertEqual(
                create_run.call_args.args[1],
                [str(region["gl"]).upper() for region in config.GOOGLE_NEWS_REGIONS],
            )

        invalid = self.client.post("/api/scans", json={"regions": ["XX"]})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(
            invalid.json()["error"]["code"],
            "unknown_region",
        )

    def test_stop_accepts_active_and_fetched_and_rejects_terminal_statuses(self):
        allowed = {
            "queued": {"id": "scan", "status": "stopping"},
            "fetching": {"id": "scan", "status": "stopping"},
            "extracting": {"id": "scan", "status": "stopping"},
            "fetched": {
                "id": "scan",
                "status": "cancelled",
                "accepted": True,
            },
            "stopping": {"id": "scan", "status": "stopping"},
        }
        with patch.object(api.db, "request_scan_stop") as request_stop:
            for current, response_status in (
                ("queued", "stopping"),
                ("fetching", "stopping"),
                ("extracting", "stopping"),
                ("fetched", "cancelled"),
                ("stopping", "stopping"),
            ):
                with self.subTest(status=current):
                    request_stop.return_value = allowed[current]
                    response = self.client.post("/api/scans/scan/stop")
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(response.json()["status"], response_status)

            for terminal in ("done", "failed", "cancelled"):
                with self.subTest(status=terminal):
                    request_stop.return_value = {"id": "scan", "status": terminal}
                    response = self.client.post("/api/scans/scan/stop")
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(
                        response.json()["error"]["code"], "scan_not_stoppable"
                    )

            request_stop.return_value = None
            missing = self.client.post("/api/scans/missing/stop")
            self.assertEqual(missing.status_code, 404)

    def test_headline_fetch_uses_only_selected_regions(self):
        selected = config.GOOGLE_NEWS_REGIONS[0]
        with (
            patch.object(pipeline_v2.config, "GOOGLE_NEWS_QUERIES", ["query"]),
            patch.object(
                pipeline_v2.google_news, "fetch_headline_items", return_value=[]
            ) as fetch,
        ):
            self.assertEqual(
                pipeline_v2.collect_new_headlines(
                    progress=lambda _: None,
                    regions=[selected],
                ),
                (0, []),
            )
        fetch.assert_called_once_with("query", selected)


class ExtractionFailureSmokeTests(unittest.TestCase):
    def test_failed_outcome_reason_is_saved_per_scan(self):
        scored = [{
            "content_hash": "failure-hash",
            "headline": "Leadership change",
            "url": "https://example.test/move",
            "snippet": "A leader was appointed",
            "published_at": None,
            "text": "A sufficiently long article body",
            "hint": "ok",
            "source_name": "Example",
            "model_route": "LEADERSHIP_CHANGE",
            "pre_scrape_prob": 0.9,
            "post_scrape_prob": 0.8,
            "scrape_ok": True,
            "body_scored": True,
            "fallback_reason": "",
        }]
        failed = {
            "status": "failed",
            "reason": "GeminiExtractionError: response unavailable",
        }
        with (
            patch.object(pipeline_v2, "_score_candidates", return_value=scored),
            patch.object(pipeline_v2.db, "get_pending_urls", return_value=set()),
            patch.object(pipeline_v2.db, "record_classification"),
            patch.object(pipeline_v2.db, "add_pending"),
            patch.object(pipeline_v2.db, "link_pending_to_scan"),
            patch.object(pipeline_v2.db, "record_scan_failure") as record_failure,
            patch.object(
                pipeline_v2.extract,
                "extract_from_articles",
                return_value=[failed],
            ),
        ):
            result = pipeline_v2.process_queue(
                [{"headline": "candidate"}],
                write=True,
                model=object(),
                already_deduplicated=True,
                scan_id="scan-id",
            )

        self.assertEqual(result["extraction_failed"], 1)
        record_failure.assert_called_once_with(
            "scan-id",
            "failure-hash",
            "Leadership change",
            "https://example.test/move",
            failed["reason"],
        )

    def test_gemini_stops_between_batches_and_marks_unattempted_items(self):
        items = [
            {"headline": f"Headline {index}", "url": f"https://example.test/{index}"}
            for index in range(21)
        ]
        answer = SimpleNamespace(
            text=json.dumps(
                [
                    {"article_id": index, "type": "irrelevant"}
                    for index in range(1, 11)
                ]
            )
        )
        with patch.object(
            extract, "_call_gemini_with_retry", return_value=answer
        ) as call_gemini:
            outcomes = extract.extract_from_articles(
                items,
                should_cancel=iter((False, True)).__next__,
            )

        self.assertEqual(call_gemini.call_count, 1)
        self.assertTrue(all(outcome["status"] == "ok" for outcome in outcomes[:10]))
        self.assertTrue(
            all(outcome["status"] == "cancelled" for outcome in outcomes[10:])
        )

    def test_download_work_stops_after_the_current_batch(self):
        candidates = [
            {"headline": f"Headline {index}", "url": f"https://example.test/{index}"}
            for index in range(5)
        ]
        checks = iter((False, False, True))
        with (
            patch.object(
                pipeline_v2.prefilter,
                "classify_batch",
                return_value=[{"probability": 0.9}] * len(candidates),
            ),
            patch.object(
                pipeline_v2.article_fetcher,
                "download_all",
                return_value=[{"url": item["url"], "text": None, "hint": "empty"}
                              for item in candidates[:4]],
            ) as download,
        ):
            with self.assertRaises(pipeline_v2.ScanCancelled):
                pipeline_v2._score_candidates(
                    candidates,
                    object(),
                    progress=lambda _: None,
                    should_cancel=lambda: next(checks),
                )

        download.assert_called_once()
        self.assertEqual(len(download.call_args.args[0]), 4)


class ScanResponseSmokeTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.fastapi_app)

    def test_scan_and_latest_include_failed_extractions(self):
        now = datetime.now(timezone.utc)
        row = {
            "id": "scan-id",
            "status": "done",
            "phase": "done",
            "progress_message": "Finished",
            "counts": {"extraction_failed": 1},
            "regions": ["US"],
            "started_at": now,
            "finished_at": now,
            "error": None,
        }
        failure = {
            "headline": "A headline",
            "url": "https://example.test/article",
            "reason": "extraction_failed",
            "failed_at": now,
        }
        with (
            patch.object(api.db, "get_scan_run", return_value=row),
            patch.object(api.db, "get_latest_scan_run", return_value=row),
            patch.object(api.db, "get_scan_failures", return_value=[failure]),
        ):
            for endpoint in ("/api/scans/scan-id", "/api/scans/latest"):
                with self.subTest(endpoint=endpoint):
                    response = self.client.get(endpoint)
                    self.assertEqual(response.status_code, 200)
                    body = response.json()
                    self.assertEqual(body["regions"], ["US"])
                    self.assertEqual(body["counts"]["skipped_old_articles"], 0)
                    self.assertEqual(
                        body["failed_extractions"],
                        [{
                            "headline": failure["headline"],
                            "url": failure["url"],
                            "reason": failure["reason"],
                            "failed_at": now.isoformat().replace("+00:00", "Z"),
                        }],
                    )


if __name__ == "__main__":
    unittest.main()
