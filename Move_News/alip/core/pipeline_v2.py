"""RSS ingestion, Scikit-learn routing, and mode-specific Gemini extraction."""

import argparse
import concurrent.futures
import csv
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from alip import config
from alip.ai import extract
from alip.database import db, dedupe_keys
from alip.model import prefilter
from sources import article_fetcher, google_news

EXPORT_DIR = os.fspath(PROJECT_ROOT / "exports")
PASS2_LIMIT = 30
MAX_ATTEMPTS = 3
ARTICLE_CONCURRENCY = 4
PRE_SCRAPE_FALLBACK_THRESHOLD = 0.50
POST_SCRAPE_THRESHOLD = 0.35
PRE_SCRAPE_DOWNLOAD_THRESHOLD = getattr(
    config, "SCIKIT_PRE_SCRAPE_THRESHOLD", 0.25
)
ARTICLE_MAX_CHARS = 100_000
ARTICLE_CHUNK_WORDS = 75
ARTICLE_CHUNK_STEP = 50
BOT_BLOCK_PHRASES = (
    "verifying that you are not a robot",
    "javascript is disabled",
)
CLASSIFICATION_FIELDS = [
    "mode",
    "headline",
    "snippet",
    "url",
    "published_at",
    "model_route",
    "pre_scrape_prob",
    "post_scrape_prob",
    "scrape_hint",
    "fallback_reason",
    "action",
]


class ScanCancelled(Exception):
    """Raised when a scan has received a cooperative cancellation request."""


def _scan_cancellation_check(scan_id: str | None):
    return (lambda: db.is_scan_stopping(scan_id)) if scan_id else None


def _raise_if_cancelled(should_cancel) -> None:
    if should_cancel and should_cancel():
        raise ScanCancelled()


def _published_at(url: str):
    """Return the RSS publication date when known."""
    getter = getattr(google_news, "get_published_at", None)
    return getter(url) if getter else None


def _write_csv(prefix: str, fieldnames: list[str], rows: list[dict]) -> str:
    os.makedirs(EXPORT_DIR, exist_ok=True)
    path = os.path.join(EXPORT_DIR, f"{prefix}_{datetime.now():%Y-%m-%d_%H%M%S}.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _load_classifier_audit_candidates() -> dict[str, dict]:
    """Recover article metadata absent from the classification database table."""
    candidates = {}
    for path in sorted(Path(EXPORT_DIR).glob("classifier_*.csv")):
        with open(path, newline="", encoding="utf-8-sig") as file:
            for row in csv.DictReader(file):
                headline = str(row.get("headline") or "").strip()
                url = str(row.get("url") or "").strip()
                canonical_url = dedupe_keys.canonical_url(url)
                content_hash = db.hash_article_url(canonical_url) if canonical_url else ""
                if not headline or not url or not content_hash:
                    continue
                candidates[content_hash] = {
                    "content_hash": content_hash,
                    "headline": headline,
                    "url": url,
                    "snippet": str(row.get("snippet") or "").strip(),
                    "published_at": row.get("published_at") or None,
                }
    return candidates


def reevaluate_pending(progress=print) -> dict:
    """Back up and re-score pending and unresolved leadership-classified items."""
    backup_schema = db.create_backup("before_reevaluate_pending")
    db.init_db()
    model = prefilter.load_model()
    audit_candidates = _load_classifier_audit_candidates()

    conn = db.get_connection()
    try:
        pending_rows = conn.execute(
            "SELECT * FROM pending_articles ORDER BY created_at"
        ).fetchall()
        classified_hashes = conn.execute(
            """SELECT DISTINCT content_hash FROM classification_results
               WHERE route = 'LEADERSHIP_CHANGE'"""
        ).fetchall()
        source_urls = conn.execute(
            """SELECT source_url FROM moves
               UNION SELECT source_url FROM move_sources"""
        ).fetchall()
        saved_move_hashes = {
            db.hash_article_url(row["source_url"])
            for row in source_urls
            if row["source_url"]
        }

        candidates = {}
        for row in pending_rows:
            candidate = dict(row)
            if not candidate.get("snippet"):
                candidate["snippet"] = audit_candidates.get(
                    candidate["content_hash"], {}
                ).get("snippet", "")
            candidates[candidate["content_hash"]] = candidate

        missing_metadata = 0
        for row in classified_hashes:
            content_hash = row["content_hash"]
            if content_hash in candidates or content_hash in saved_move_hashes:
                continue
            candidate = audit_candidates.get(content_hash)
            if candidate is None:
                missing_metadata += 1
                continue
            candidates[content_hash] = candidate
        if missing_metadata:
            raise RuntimeError(
                f"Cannot reevaluate {missing_metadata} unresolved "
                "LEADERSHIP_CHANGE classification row(s): no matching headline/URL "
                "was found in pending_articles or classifier audit CSVs. "
                "No cleanup changes were applied."
            )

        scored = []
        missing_snippets = 0
        for candidate in candidates.values():
            snippet = str(candidate.get("snippet") or "").strip()
            missing_snippets += not bool(snippet)
            _, probability = prefilter.classify_headline(
                candidate["headline"],
                snippet,
                threshold=PRE_SCRAPE_DOWNLOAD_THRESHOLD,
                model=model,
            )
            scored.append((candidate, float(probability)))

        now = datetime.now(timezone.utc)
        dropped = 0
        kept = 0
        for candidate, probability in scored:
            content_hash = candidate["content_hash"]
            is_leadership = probability >= PRE_SCRAPE_DOWNLOAD_THRESHOLD
            route = "LEADERSHIP_CHANGE" if is_leadership else "GENERAL_NEWS"
            updated = conn.execute(
                """UPDATE classification_results
                   SET route = %s, pre_scrape_prob = %s, post_scrape_prob = NULL,
                       classified_at = %s
                   WHERE content_hash = %s""",
                (route, probability, now, content_hash),
            )
            if updated.rowcount == 0:
                conn.execute(
                    """INSERT INTO classification_results
                       (content_hash, mode, route, pre_scrape_prob,
                        post_scrape_prob, scrape_hint, classified_at)
                       VALUES (%s, 'movement', %s, %s, NULL, 'reevaluated', %s)""",
                    (content_hash, route, probability, now),
                )

            if not is_leadership:
                db.mark_processed(content_hash, conn=conn)
                conn.execute(
                    "DELETE FROM pending_articles WHERE content_hash = %s",
                    (content_hash,),
                )
                dropped += 1
                continue

            canonical_url = dedupe_keys.canonical_url(candidate["url"])
            conn.execute(
                """INSERT INTO pending_articles
                   (content_hash, headline, url, published_at, kind, category,
                    snippet, attempts, download_attempts, download_state, created_at)
                   VALUES (%s, %s, %s, %s, 'movement', NULL, %s, 0, 0, 'pending', %s)
                   ON CONFLICT (content_hash) DO UPDATE SET
                       headline = excluded.headline,
                       url = excluded.url,
                       published_at = COALESCE(excluded.published_at,
                                               pending_articles.published_at),
                       kind = 'movement',
                       snippet = COALESCE(NULLIF(excluded.snippet, ''),
                                          pending_articles.snippet)""",
                (
                    content_hash,
                    candidate["headline"],
                    canonical_url,
                    candidate.get("published_at"),
                    candidate.get("snippet") or None,
                    candidate.get("created_at") or now,
                ),
            )
            kept += 1

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    total = len(scored)
    progress(f"Pre-cleanup PostgreSQL backup schema: {backup_schema}")
    progress(
        "Total pending checked (queue plus unresolved classifier rows): "
        f"{total}"
    )
    progress(f"Dropped as GENERAL_NEWS: {dropped}")
    progress(f"Kept for Gemini: {kept}")
    if missing_snippets:
        progress(
            f"Snippet unavailable for {missing_snippets} item(s); "
            "those were rescored using the headline only."
        )
    return {
        "backup_schema": backup_schema,
        "total_pending_checked": total,
        "dropped_as_general_news": dropped,
        "kept_for_gemini": kept,
        "missing_snippets": missing_snippets,
    }


def collect_new_headlines(
    progress=print,
    regions: list[dict] | None = None,
    should_cancel=None,
) -> tuple[int, list[dict]]:
    """Fetch RSS items, deduplicate canonical URLs, and skip known articles."""
    _raise_if_cancelled(should_cancel)
    selected_regions = (
        config.GOOGLE_NEWS_REGIONS if regions is None else regions
    )
    pairs = [
        (query, region)
        for query in config.GOOGLE_NEWS_QUERIES
        for region in selected_regions
    ]
    fetched_items: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=config.FETCH_CONCURRENCY
    ) as executor:
        futures = {
            executor.submit(google_news.fetch_headline_items, query, region): (
                query,
                region,
            )
            for query, region in pairs
        }
        for done, future in enumerate(
            concurrent.futures.as_completed(futures), start=1
        ):
            if should_cancel and should_cancel():
                for pending in futures:
                    pending.cancel()
                raise ScanCancelled()
            query, region = futures[future]
            items = future.result()
            progress(
                f"Scanning Google News ({query}, {region['gl']}) "
                f"[{done}/{len(pairs)}]  {len(items)} headlines"
            )
            fetched_items.extend(items)

    unique_items = []
    seen_urls = set()
    for item in fetched_items:
        url = str(item.get("url") or "").strip()
        headline = str(item.get("headline") or "").strip()
        canonical = dedupe_keys.canonical_url(url)
        if not url or not headline or not canonical or canonical in seen_urls:
            continue
        seen_urls.add(canonical)
        unique_items.append(
            {
                **item,
                "headline": headline,
                "url": url,
                "snippet": str(item.get("snippet") or "").strip(),
                "published_at": item.get("published_at") or _published_at(url),
            }
        )

    if not unique_items:
        return 0, []

    hashed_items = []
    candidate_hashes = []
    for item in unique_items:
        url_hash = db.hash_article_url(item["url"])
        headline_hash = db.hash_content(f"{item['headline']} | {item['url']}")
        canonical = dedupe_keys.canonical_url(item["url"])
        hashed_items.append((item, url_hash, headline_hash, canonical))
        candidate_hashes.extend((url_hash, headline_hash))

    processed_hashes = db.get_processed_hashes(candidate_hashes)
    pending_urls = db.get_pending_urls()
    new_items = []
    for item, url_hash, headline_hash, canonical in hashed_items:
        if (
            url_hash in processed_hashes
            or headline_hash in processed_hashes
            or canonical in pending_urls
        ):
            continue
        item["content_hash"] = url_hash
        new_items.append(item)

    return len(unique_items), new_items


def _load_preview_candidates(path: str) -> list[dict]:
    """Load URL/headline pairs from an audit CSV without touching the database."""
    with open(path, newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        fields = set(reader.fieldnames or [])
        if "url" not in fields:
            raise ValueError(f"Preview CSV must contain a 'url' column: {path}")
        headline_field = next(
            (
                field
                for field in ("headline", "headline_or_post_text", "title")
                if field in fields
            ),
            None,
        )
        if headline_field is None:
            raise ValueError(
                f"Preview CSV must contain a headline or title column: {path}"
            )
        candidates = []
        for row in reader:
            url = str(row.get("url") or "").strip()
            headline = str(row.get(headline_field) or "").strip()
            if not url or not headline:
                continue
            candidates.append(
                {
                    "headline": headline,
                    "url": url,
                    "snippet": str(row.get("snippet") or "").strip(),
                    "published_at": row.get("published_at") or None,
                    "content_hash": db.hash_article_url(url),
                }
            )
    return candidates


def _deduplicate_candidates(items: list[dict]) -> list[dict]:
    kept = []
    seen = set()
    for item in items:
        url = str(item.get("url") or "").strip()
        canonical = dedupe_keys.canonical_url(url)
        if not url or not canonical or canonical in seen:
            continue
        seen.add(canonical)
        kept.append({**item, "url": url})
    return kept


def _article_chunks(article_text: str) -> list[str]:
    words = article_text.split()
    return [
        " ".join(words[start : start + ARTICLE_CHUNK_WORDS])
        for start in range(0, len(words), ARTICLE_CHUNK_STEP)
        if words[start : start + ARTICLE_CHUNK_WORDS]
    ]


def _score_candidates(
    candidates: list[dict],
    model,
    progress=print,
    should_cancel=None,
) -> list[dict]:
    """Gate on headline/snippet score, then download and score shortlisted articles."""
    _raise_if_cancelled(should_cancel)
    if not candidates:
        return []

    pre_scores = prefilter.classify_batch(
        candidates, threshold=PRE_SCRAPE_DOWNLOAD_THRESHOLD, model=model
    )
    shortlisted_indexes = [
        index
        for index, score in enumerate(pre_scores)
        if float(score["probability"]) >= PRE_SCRAPE_DOWNLOAD_THRESHOLD
    ]
    shortlisted_index_set = set(shortlisted_indexes)
    progress(
        f"Pre-filter kept {len(shortlisted_indexes)}/{len(candidates)} candidate(s) "
        f"(threshold {PRE_SCRAPE_DOWNLOAD_THRESHOLD:.2f}); downloading "
        f"{len(shortlisted_indexes)} article(s), "
        f"{ARTICLE_CONCURRENCY} at a time..."
    )
    download_indexes = [
        index
        for index in shortlisted_indexes
        if candidates[index].get("download_state") != "fallback"
    ]
    downloads = [
        {
            "url": item["url"],
            "text": None,
            "hint": (
                "fallback"
                if index in shortlisted_index_set
                else "pre_filter_skip"
            ),
        }
        for index, item in enumerate(candidates)
    ]
    if download_indexes:
        for start in range(0, len(download_indexes), ARTICLE_CONCURRENCY):
            _raise_if_cancelled(should_cancel)
            batch_indexes = download_indexes[start : start + ARTICLE_CONCURRENCY]
            fetched = article_fetcher.download_all(
                [candidates[index]["url"] for index in batch_indexes],
                concurrency=ARTICLE_CONCURRENCY,
                max_chars=ARTICLE_MAX_CHARS,
            )
            for index, result in zip(batch_indexes, fetched):
                downloads[index] = result
            _raise_if_cancelled(should_cancel)

    scored = []
    chunk_inputs = []

    def score_chunk_batch() -> None:
        if not chunk_inputs:
            return
        _raise_if_cancelled(should_cancel)
        chunk_scores = prefilter.classify_batch(
            chunk_inputs, threshold=POST_SCRAPE_THRESHOLD, model=model
        )
        _raise_if_cancelled(should_cancel)
        for chunk_score in chunk_scores:
            index = chunk_score["_candidate_index"]
            probability = float(chunk_score["probability"])
            prior = scored[index]["post_scrape_prob"]
            if prior is None or probability > prior:
                scored[index]["post_scrape_prob"] = probability
        chunk_inputs.clear()

    for index, (candidate, download, pre_score) in enumerate(
        zip(candidates, downloads, pre_scores)
    ):
        _raise_if_cancelled(should_cancel)
        article_text = str(download.get("text") or "").strip()
        hint = str(download.get("hint") or "error")
        words = article_text.split()
        blocked_text = any(
            phrase in article_text.casefold() for phrase in BOT_BLOCK_PHRASES
        )
        can_score_body = bool(article_text) and len(words) >= 20 and not blocked_text
        article_date = download.get("article_date")
        parsed_article_date = None
        if article_date:
            try:
                parsed_article_date = datetime.fromisoformat(
                    str(article_date).replace("Z", "+00:00")
                )
            except ValueError:
                parsed_article_date = None
            if parsed_article_date and parsed_article_date.tzinfo is None:
                parsed_article_date = parsed_article_date.replace(tzinfo=timezone.utc)
            if parsed_article_date:
                parsed_article_date = parsed_article_date.astimezone(timezone.utc)
                now = datetime.now(timezone.utc)
                if parsed_article_date > now:
                    parsed_article_date = None
        is_too_old = bool(
            parsed_article_date
            and datetime.now(timezone.utc) - parsed_article_date
            > timedelta(days=config.MAX_ARTICLE_AGE_DAYS)
        )
        if parsed_article_date:
            candidate["published_at"] = parsed_article_date.isoformat(
                timespec="seconds"
            )
        scored.append(
            {
                **candidate,
                "text": article_text,
                "hint": hint,
                "article_date": (
                    parsed_article_date.isoformat(timespec="seconds")
                    if parsed_article_date
                    else None
                ),
                "article_too_old": is_too_old,
                "pre_scrape_prob": float(pre_score["probability"]),
                "post_scrape_prob": None,
                "model_route": "GENERAL_NEWS",
                "scrape_ok": hint == "ok" and can_score_body,
                "body_scored": can_score_body,
            }
        )
        if can_score_body and not is_too_old:
            for chunk in _article_chunks(article_text):
                chunk_inputs.append(
                    {
                        "headline": candidate["headline"],
                        "snippet": chunk,
                        "_candidate_index": index,
                    }
                )
                if len(chunk_inputs) >= 256:
                    score_chunk_batch()
    score_chunk_batch()

    for item in scored:
        if item["article_too_old"]:
            item["fallback_reason"] = "article_too_old"
            continue
        post_probability = item["post_scrape_prob"]
        post_passes = (
            post_probability is not None
            and post_probability >= POST_SCRAPE_THRESHOLD
        )
        fallback_passes = (
            not item["scrape_ok"]
            and item["pre_scrape_prob"] >= PRE_SCRAPE_FALLBACK_THRESHOLD
        )
        if post_passes or fallback_passes:
            item["model_route"] = "LEADERSHIP_CHANGE"
        if item["pre_scrape_prob"] < PRE_SCRAPE_DOWNLOAD_THRESHOLD:
            item["fallback_reason"] = "pre_scrape_below_download_threshold"
        elif not item["scrape_ok"] and item["pre_scrape_prob"] < PRE_SCRAPE_FALLBACK_THRESHOLD:
            item["fallback_reason"] = "scrape_unusable_below_fallback_threshold"
        elif not item["scrape_ok"]:
            item["fallback_reason"] = "headline_snippet_fallback"
        else:
            item["fallback_reason"] = ""

    return scored


def process_queue(
    rows: list[dict],
    write: bool = True,
    progress=print,
    mode: str = "movement",
    model=None,
    process_gemini: bool = True,
    export_classifier: bool = False,
    already_deduplicated: bool = False,
    scan_id: str | None = None,
) -> dict:
    """Score queued/new candidates, then send only the selected mode to Gemini."""
    if mode not in ("news", "movement"):
        raise ValueError("mode must be either 'news' or 'movement'.")
    if not rows:
        progress("No candidate articles to classify.")
        return {
            "articles": 0,
            "leadership_changes": 0,
            "general_news": 0,
            "movement_saved": 0,
            "news_saved": 0,
            "retry": 0,
            "extraction_attempted": 0,
            "extraction_failed": 0,
            "skipped_old_articles": 0,
            "new_moves": [],
            "classifier_csv": None,
        }

    classifier = model if model is not None else prefilter.load_model()
    candidates = rows if already_deduplicated else _deduplicate_candidates(rows)
    should_cancel = _scan_cancellation_check(scan_id)
    scored = _score_candidates(
        candidates, classifier, progress, should_cancel=should_cancel
    )
    pending_urls = db.get_pending_urls() if write else set()
    selected = []
    csv_rows = []
    counts = {
        "articles": len(scored),
        "leadership_changes": 0,
        "general_news": 0,
        "movement_saved": 0,
        "news_saved": 0,
        "retry": 0,
        "extraction_attempted": 0,
        "extraction_failed": 0,
        "skipped_old_articles": 0,
    }

    for item in scored:
        _raise_if_cancelled(should_cancel)
        content_hash = item.get("content_hash") or db.hash_article_url(item["url"])
        item["content_hash"] = content_hash
        route = item["model_route"]
        counts[
            "leadership_changes"
            if route == "LEADERSHIP_CHANGE"
            else "general_news"
        ] += 1
        if write:
            db.record_classification(
                content_hash,
                mode,
                route,
                item["pre_scrape_prob"],
                item["post_scrape_prob"],
                "article_too_old" if item.get("article_too_old") else item["hint"],
            )

        selected_for_mode = (
            (mode == "movement" and route == "LEADERSHIP_CHANGE")
            or (mode == "news" and route == "GENERAL_NEWS")
        )
        already_pending = (
            dedupe_keys.canonical_url(item["url"]) in pending_urls if write else False
        )

        if item.get("article_too_old"):
            counts["skipped_old_articles"] += 1
            if write:
                db.discard_old_article(content_hash, item["url"])
            action = "SKIPPED_OLD_ARTICLE"
            csv_rows.append(
                {
                    "mode": mode,
                    "headline": item["headline"],
                    "snippet": item.get("snippet", ""),
                    "url": item["url"],
                    "published_at": item.get("published_at"),
                    "model_route": "GENERAL_NEWS",
                    "pre_scrape_prob": item["pre_scrape_prob"],
                    "post_scrape_prob": (
                        ""
                        if item["post_scrape_prob"] is None
                        else item["post_scrape_prob"]
                    ),
                    "scrape_hint": item["hint"],
                    "fallback_reason": "article_too_old",
                    "action": action,
                }
            )
            continue

        if selected_for_mode:
            if write:
                if not already_pending:
                    db.add_pending(
                        content_hash,
                        item["headline"],
                        item["url"],
                        item.get("published_at"),
                        "movement" if mode == "movement" else "news",
                        snippet=item.get("snippet"),
                    )
                if scan_id:
                    db.link_pending_to_scan(scan_id, content_hash)
                if item["hint"] == "temporary":
                    db.record_download_failure(content_hash, MAX_ATTEMPTS)
                elif item["hint"] not in ("ok", "thin", "fallback"):
                    db.record_download_failure(
                        content_hash, MAX_ATTEMPTS, permanent=True
                    )
            use_article_text = mode == "news" and item["body_scored"]
            use_article_text = use_article_text or (
                mode == "movement"
                and route == "LEADERSHIP_CHANGE"
                and item["body_scored"]
                and item["post_scrape_prob"] is not None
                and item["post_scrape_prob"] >= POST_SCRAPE_THRESHOLD
            )
            if item["text"] and use_article_text:
                gemini_text = item["text"]
            else:
                gemini_text = ". ".join(
                    part for part in (item["headline"], item.get("snippet", "")) if part
                )
            selected.append(
                {
                    "headline": item["headline"],
                    "url": item["url"],
                    "text": gemini_text,
                    "hint": item["hint"],
                    "source_name": extract.source_name_from_title(item["headline"]),
                    "published_at": item.get("published_at"),
                    "content_hash": content_hash,
                    "model_route": route,
                    "pre_scrape_prob": item["pre_scrape_prob"],
                    "post_scrape_prob": item["post_scrape_prob"],
                }
            )
            action = "QUEUED_FOR_GEMINI"
        elif mode == "news" and route == "LEADERSHIP_CHANGE":
            if write:
                if not already_pending:
                    db.add_pending(
                        content_hash,
                        item["headline"],
                        item["url"],
                        item.get("published_at"),
                        "movement",
                        snippet=item.get("snippet"),
                    )
                if item["hint"] == "temporary":
                    db.record_download_failure(content_hash, MAX_ATTEMPTS)
                elif item["hint"] not in ("ok", "thin", "fallback"):
                    db.record_download_failure(
                        content_hash, MAX_ATTEMPTS, permanent=True
                    )
            action = "QUEUED_FOR_MOVEMENT_MODE"
        else:
            if write:
                if already_pending:
                    db.complete_pending([content_hash])
                else:
                    db.mark_processed(content_hash)
            action = "SKIPPED_GENERAL_NEWS" if mode == "movement" else "SKIPPED_MOVEMENT"

        csv_rows.append(
            {
                "mode": mode,
                "headline": item["headline"],
                "snippet": item.get("snippet", ""),
                "url": item["url"],
                "published_at": item.get("published_at"),
                "model_route": route,
                "pre_scrape_prob": item["pre_scrape_prob"],
                "post_scrape_prob": (
                    "" if item["post_scrape_prob"] is None else item["post_scrape_prob"]
                ),
                "scrape_hint": item["hint"],
                "fallback_reason": item["fallback_reason"],
                "action": action,
            }
        )

    classifier_csv = None
    if export_classifier:
        classifier_csv = _write_csv("classifier", CLASSIFICATION_FIELDS, csv_rows)
        progress(f"Classifier decisions saved to {classifier_csv}")

    new_moves = []
    if selected and process_gemini:
        counts["extraction_attempted"] = len(selected)
        progress(
            f"Gemini extraction for {len(selected)} "
            f"{'leadership change' if mode == 'movement' else 'general news'} item(s)..."
        )
        outcomes = extract.extract_from_articles(
            selected, should_cancel=should_cancel
        )
        counts["extraction_attempted"] = sum(
            1 for outcome in outcomes
            if outcome and outcome.get("status") != "cancelled"
        )
        for item, outcome in zip(selected, outcomes):
            if outcome and outcome.get("status") == "cancelled":
                break
            if not outcome or outcome.get("status") != "ok":
                counts["retry"] += 1
                counts["extraction_failed"] += 1
                if write and scan_id:
                    db.record_scan_failure(
                        scan_id,
                        item["content_hash"],
                        item["headline"],
                        item["url"],
                        (outcome or {}).get("reason") or "extraction_failed",
                    )
                continue

            if write:
                if mode == "movement":
                    for movement in outcome["movements"]:
                        if db.save_move(movement):
                            counts["movement_saved"] += 1
                            new_moves.append(movement)
                elif outcome["news"]:
                    if db.save_news(outcome["news"]):
                        counts["news_saved"] += 1
                db.complete_pending([item["content_hash"]])

    if selected and not process_gemini:
        progress("Gemini extraction skipped by classification-only mode.")
    elif counts["extraction_attempted"]:
        progress(
            "Gemini extraction summary: "
            f"{counts['extraction_attempted']} article(s) attempted, "
            f"{counts['extraction_failed']} failed and retained for retry."
        )

    progress(
        "Scikit result: "
        f"{counts['leadership_changes']} LEADERSHIP_CHANGE, "
        f"{counts['general_news']} GENERAL_NEWS"
    )
    return {
        **counts,
        "new_moves": new_moves,
        "classifier_csv": classifier_csv,
    }


def run_stage2(
    preview_csv: str | None = None,
    limit: int | None = None,
    progress=print,
    mode: str = "movement",
    model=None,
    process_gemini: bool = True,
    queue_only: bool = False,
    export_classifier: bool = False,
    include_pending: bool = True,
    scan_id: str | None = None,
    regions: list[dict] | None = None,
) -> dict:
    """Run collection, article download, Scikit scoring, and mode routing."""
    if mode not in ("news", "movement"):
        raise ValueError("mode must be either 'news' or 'movement'.")
    preview = preview_csv is not None
    headlines_found = 0
    if preview:
        candidates = _load_preview_candidates(preview_csv)
        progress(f"PREVIEW: loaded {len(candidates)} candidate(s) from {preview_csv}")
    else:
        candidates = []
        if not queue_only:
            headlines_found, candidates = collect_new_headlines(
                progress,
                regions=regions,
                should_cancel=_scan_cancellation_check(scan_id),
            )
            progress(
                f"{len(candidates)} new candidate(s) from "
                f"{headlines_found} unique RSS items"
            )

        if not queue_only and include_pending:
            pending_rows = [dict(row) for row in db.get_pending(PASS2_LIMIT)]
            candidates = pending_rows + candidates
        else:
            if queue_only:
                pending = (
                    db.get_scan_pending(scan_id)
                    if scan_id
                    else db.get_pending(PASS2_LIMIT)
                )
                candidates = [dict(row) for row in pending]

    candidates = _deduplicate_candidates(candidates)
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be at least 1.")
        candidates = candidates[:limit]
    progress(f"Scoring {len(candidates)} candidate(s) in {mode!r} mode.")
    result = process_queue(
        candidates,
        write=not preview,
        progress=progress,
        mode=mode,
        model=model,
        process_gemini=process_gemini,
        export_classifier=export_classifier,
        already_deduplicated=True,
        scan_id=scan_id,
    )
    return {**result, "headlines_found": headlines_found}


def run_full(
    preview_csv=None,
    limit=None,
    pass2=False,
    classification_only=False,
    queue_only=False,
    progress=print,
    mode="movement",
    export_classifier=False,
    include_pending=True,
    scan_id=None,
    regions=None,
) -> dict:
    """Run one complete live scan, or a read-only CSV preview."""
    if preview_csv is None:
        db.init_db()
    model = prefilter.load_model()
    return run_stage2(
        preview_csv=preview_csv,
        limit=limit,
        progress=progress,
        mode=mode,
        model=model,
        process_gemini=not classification_only and (preview_csv is None or pass2),
        queue_only=queue_only,
        export_classifier=export_classifier,
        include_pending=include_pending,
        scan_id=scan_id,
        regions=regions,
    )


def run_scan_fetch_phase(
    scan_id: str,
    progress=print,
    regions: list[dict] | None = None,
) -> dict:
    """Fetch and classify new headlines, queueing candidates without Gemini."""
    return run_full(
        classification_only=True,
        progress=progress,
        mode="movement",
        include_pending=False,
        scan_id=scan_id,
        regions=regions,
    )


def run_scan_extraction_phase(scan_id: str, progress=print) -> dict:
    """Extract only pending rows associated with this scan."""
    return run_full(
        queue_only=True,
        progress=progress,
        mode="movement",
        scan_id=scan_id,
    )


def run(
    progress_callback=None,
    limit=None,
    mode="movement",
    export_classifier=False,
) -> dict:
    """Dashboard-compatible full scan with optional progress updates."""
    def progress(message=""):
        print(message)
        if progress_callback:
            first = next(
                (line.strip() for line in str(message).splitlines() if line.strip()),
                "",
            )
            if first:
                progress_callback(first[:120])

    return run_full(
        limit=limit,
        progress=progress,
        mode=mode,
        export_classifier=export_classifier,
    )


def main(argv=None) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("news", "movement"), default="movement")
    parser.add_argument("--preview-csv", help="score a CSV without database writes")
    parser.add_argument("--limit", type=int, help="limit candidates processed this run")
    parser.add_argument(
        "--queue-only",
        action="store_true",
        help="process pending candidates without fetching RSS",
    )
    parser.add_argument(
        "--classification-only",
        action="store_true",
        help="score and log candidates without sending them to Gemini",
    )
    parser.add_argument(
        "--export-classifier",
        action="store_true",
        help="write classifier decisions to a local CSV in exports/",
    )
    parser.add_argument(
        "--reevaluate-pending",
        action="store_true",
        help="back up the database and clean up unresolved leadership classifications",
    )
    args = parser.parse_args(argv)
    if args.reevaluate_pending:
        reevaluate_pending(progress=print)
        return
    run_full(
        preview_csv=args.preview_csv,
        limit=args.limit,
        progress=print,
        mode=args.mode,
        queue_only=args.queue_only,
        classification_only=args.classification_only,
        export_classifier=args.export_classifier,
    )


if __name__ == "__main__":
    main()
