"""
pipeline_v2.py
--------------
New scan path.
    Stage 2:  fetch -> filters -> Pass 1 triage -> work queue
    Stage 3a: work queue -> download articles -> Pass 2 -> save moves / news

main.py is NOT changed; the old pipeline keeps working exactly as before.

    python pipeline_v2.py
        LIVE. Everything above, writing to the database.

    python pipeline_v2.py --triage-only
        LIVE, but stop after Pass 1 (the Stage 2 behaviour).

    python pipeline_v2.py --queue-only
        LIVE, skip fetching and Pass 1; just work through the queue.

    python pipeline_v2.py --preview-csv exports\\sheet_2026-10-23_103026.csv --limit 10 --pass2
        PREVIEW: Pass 1 on headlines from an old CSV, then download + Pass 2,
        printing the JSON. NOTHING is written to the database. Without --pass2
        only Pass 1 runs. Costs about 2 Gemini calls for 10 headlines.

    --limit N caps how many headlines are triaged and how many articles are read.
"""

import argparse
import concurrent.futures
import csv
import json
import os
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from alip import config
from alip.ai import extract
from alip.database import db, dedupe_keys
from alip.core import triage
from sources import article_fetcher, google_news

# from .. import config
# from ..ai import extract
# from ..database import db, dedupe_keys
# from . import triage
# from sources import article_fetcher, google_news

EXPORT_DIR = os.fspath(Path(__file__).resolve().parents[2] / "exports")
PASS2_LIMIT = 30          # most articles read per run (protects a free Gemini quota)
MAX_ATTEMPTS = 3          # initial download plus two additional temporary-failure retries
ARTICLE_CONCURRENCY = 4   # articles downloaded at the same time


# --------------------------------------------------------------- Stage 2

def _published_at(url: str):
    """Publication time Google News gave us for this URL (None for CSV previews / unknown)."""
    getter = getattr(google_news, "get_published_at", None)
    return getter(url) if getter else None

def collect_new_headlines(progress=print) -> tuple[int, list[str]]:
    """Fetch headlines, dedupe canonical URLs, and filter processed or queued articles."""
    all_lines, seen_urls = [], set()
    pairs = [(q, r) for q in config.GOOGLE_NEWS_QUERIES for r in config.GOOGLE_NEWS_REGIONS]

    def _fetch_one(pair):
        q, r = pair
        return q, r, google_news.fetch_headlines(q, r)

    with concurrent.futures.ThreadPoolExecutor(max_workers=config.FETCH_CONCURRENCY) as ex:
        futures = [ex.submit(_fetch_one, p) for p in pairs]
        for done, fut in enumerate(concurrent.futures.as_completed(futures), 1):
            q, r, lines = fut.result()
            progress(f"Scanning Google News ({q}, {r['gl']}) [{done}/{len(pairs)}]  "
                     f"{len(lines)} headlines")
            for line in lines:
                url = line.rsplit(" | ", 1)[-1]
                canonical = dedupe_keys.canonical_url(url)
                if canonical not in seen_urls:
                    seen_urls.add(canonical)
                    all_lines.append(line)

    def is_new(line: str) -> bool:
        url = line.rsplit(" | ", 1)[-1]
        return not (
            db.is_already_processed(db.hash_article_url(url))
            or db.is_already_processed(db.hash_content(line))
            or db.is_pending_url(url)
        )

    new_lines = [line for line in all_lines if is_new(line)]
    return len(all_lines), new_lines


def read_csv_lines(path: str) -> list[str]:
    """Headlines from an old audit CSV, as 'title | url' lines (news rows only)."""
    lines, seen = [], set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if (row.get("source_type") or "news") != "news":
                continue
            title = (row.get("headline_or_post_text") or "").strip()
            url = (row.get("url") or "").strip()
            canonical = dedupe_keys.canonical_url(url)
            if title and url and canonical not in seen:
                seen.add(canonical)
                lines.append(f"{title} | {url}")
    return lines


def _write_csv(prefix: str, fieldnames: list[str], rows: list[dict]) -> str:
    os.makedirs(EXPORT_DIR, exist_ok=True)
    path = os.path.join(EXPORT_DIR, f"{prefix}_{datetime.now():%Y-%m-%d_%H%M%S}.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    return path


def write_review_csv(rows: list[dict]) -> str:
    return _write_csv("triage", ["label", "category", "action", "note", "headline", "url"], rows)


def run_stage2(preview_csv: str | None = None, limit: int | None = None, progress=print) -> dict:
    preview = preview_csv is not None
    if preview:
        lines = read_csv_lines(preview_csv)
        progress(f"PREVIEW: {len(lines)} headlines read from {preview_csv} "
                 f"(nothing will be written to the database)")
        total = len(lines)
    else:
        db.init_db()
        total, lines = collect_new_headlines(progress)
        progress(f"{len(lines)} of {total} headlines are new")

    if limit is not None and len(lines) > limit:
        progress(f"--limit {limit}: triaging the first {limit}; the rest are left for the next run")
        lines = lines[:limit]
    if not lines:
        progress("Nothing to triage.")
        return {"total": total, "triaged": 0, "items": []}

    progress(f"Pass 1: asking Gemini to label {len(lines)} headline(s)...")
    results = triage.triage_headlines(lines)

    counts = {"movement": 0, "news": 0, "unsure": 0, "irrelevant": 0, "failed": 0}
    rows, items = [], []
    for line, res in zip(lines, results):
        title, url = triage.split_line(line)
        if res is None:
            counts["failed"] += 1
            rows.append({"label": "", "category": "", "action": "RETRY_NEXT_RUN",
                         "note": "gemini call failed", "headline": title, "url": url})
            continue
        counts[res["label"]] += 1
        h = db.hash_article_url(url)
        published_at = _published_at(url)
        if res["label"] == "irrelevant":
            action = "SKIPPED_PASS1"
        else:
            action = "QUEUED"
            items.append({"headline": title, "url": url, "label": res["label"],
                          "category": res["category"], "content_hash": h,
                          "published_at": published_at, "attempts": 0})
        if not preview:
            if res["label"] != "irrelevant":
                db.add_pending(h, title, url, published_at, res["label"], res["category"])
            db.mark_processed(h)                           # triaged = evaluated; queue holds the rest
        rows.append({"label": res["label"], "category": res["category"] or "",
                     "action": action if not preview else action + " (preview)",
                     "note": res["note"], "headline": title, "url": url})

    review_path = write_review_csv(rows)

    progress("\nRESULT")
    for k in ("movement", "news", "unsure", "irrelevant", "failed"):
        progress(f"  {k:<11}{counts[k]:>4}")
    skipped = [r for r in rows if r["action"].startswith("SKIPPED")]
    if skipped:
        progress("\nSKIPPED by Pass 1 (read these, a wrong skip is permanent):")
        for r in skipped:
            progress(f"  - {r['headline'][:100]}")
    progress(f"\nFull table with every label: {review_path}")
    return {"total": total, "triaged": len(lines), "items": items, **counts,
            "review_csv": review_path}


# --------------------------------------------------------------- Stage 3a
def _dump(obj) -> dict:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    return dict(obj)


def process_queue(rows: list[dict], write: bool = True, progress=print) -> dict:
    """
    rows: dicts with headline, url, content_hash, published_at, and download state.
    write=True  : saves to the database, removes finished items from the queue,
                  records download failures only. write=False (preview): touches nothing.

    Temporary download failures consume only the download budget; after three failed
    downloads the headline-only fallback is used. Permanent failures use that fallback
    immediately. Pass 2 failures never change download state and remain queued indefinitely.
    """
    zero = {k: 0 for k in ("articles", "movement_saved", "movement_merged", "news_saved",
                           "news_duplicate", "irrelevant", "dropped", "retry", "gave_up")}
    if not rows:
        progress("Nothing in the queue to read.")
        return zero

    download_indexes = [
        i for i, row in enumerate(rows)
        if not (write and row.get("download_state") == "fallback")
    ]
    progress(f"\nPass 2: downloading {len(download_indexes)} of {len(rows)} article(s), "
             f"{ARTICLE_CONCURRENCY} at a time...")
    fetched = article_fetcher.download_all(
        [rows[i]["url"] for i in download_indexes], concurrency=ARTICLE_CONCURRENCY
    )
    fetched_by_index = dict(zip(download_indexes, fetched))
    items = []
    for i, row in enumerate(rows):
        result = fetched_by_index.get(i, {"text": None, "hint": "missing"})
        items.append({
            "headline": row["headline"], "url": row["url"], "text": result["text"],
            "hint": result["hint"], "source_name": extract.source_name_from_title(row["headline"]),
            "published_at": row.get("published_at"),
        })
    hint_counts = Counter(i["hint"] for i in items)
    progress("  downloads: " + ", ".join(f"{k} {v}" for k, v in hint_counts.most_common()))

    deferred, download_attempts = set(), {}
    if write:
        for i, (row, item) in enumerate(zip(rows, items)):
            if i not in fetched_by_index or not row.get("content_hash"):
                continue
            hint = item["hint"]
            if hint == "temporary":
                attempts, fallback = db.record_download_failure(
                    row["content_hash"], MAX_ATTEMPTS
                )
                download_attempts[i] = attempts
                if not fallback:
                    deferred.add(i)
            elif hint not in ("ok", "thin"):
                attempts, _ = db.record_download_failure(
                    row["content_hash"], MAX_ATTEMPTS, permanent=True
                )
                download_attempts[i] = attempts

    if deferred:
        progress(f"  {len(deferred)} article(s) had a temporary download problem; they stay queued for the next run")
    send = [i for i in range(len(rows)) if i not in deferred]

    outcomes: list = [None] * len(rows)
    if send:
        progress(f"Pass 2: asking Gemini to read {len(send)} article(s)...")
        for i, out in zip(send, extract.extract_from_articles([items[i] for i in send])):
            outcomes[i] = out
    for i in deferred:
        outcomes[i] = {"status": "deferred", "movements": [], "news": None,
                       "irrelevant": False, "dropped": [], "notes": []}

    c = dict(zero, articles=len(rows))
    c.update(retry_download=0, retry_gemini=0)
    csv_rows, preview_json, new_moves = [], [], []

    def add_row(action, item, out, move=None, news=None):
        csv_rows.append({
            "action": action, "type": "movement" if move else ("news" if news else ""),
            "headline": item["headline"], "url": item["url"], "text_hint": item["hint"],
            "text_quality": (move.text_quality if move else (news.text_quality if news else "")),
            "executive_name": move.executive_name if move else "",
            "change_type": (move.change_type or "") if move else "",
            "new_role": move.new_role if move else "",
            "company": move.company if move else "",
            "previous_role": (move.previous_role or "") if move else "",
            "previous_company": (move.previous_company or "") if move else "",
            "predecessor": (move.predecessor or "") if move else "",
            "effective_date": (move.effective_date or "") if move else "",
            "confidence": move.confidence if move else "",
            "category": news.category if news else "",
            "summary": (move.summary if move else (news.summary if news else "")) or "",
            "notes": "; ".join(out["notes"]),
        })

    for i, (row, item, out) in enumerate(zip(rows, items, outcomes)):
        tag = "" if write else " (preview)"
        if out["status"] == "deferred":
            tries = download_attempts.get(i, row.get("download_attempts", 0))
            action = f"RETRY_DOWNLOAD {tries}/{MAX_ATTEMPTS}"
            c["retry"] += 1
            c["retry_download"] += 1
            add_row(action + tag, item, out)
        elif out["status"] != "ok":                          # Gemini failure/missing answer: retain unchanged
            action = "RETRY_GEMINI"
            c["retry"] += 1
            c["retry_gemini"] += 1
            add_row(action + tag, item, out)
        else:
            for m in out["movements"]:
                created = db.save_move(m) if write else True
                c["movement_saved" if created else "movement_merged"] += 1
                if created and write:
                    new_moves.append(m)
                add_row(("MOVEMENT_SAVED" if created else "MOVEMENT_MERGED") + tag, item, out, move=m)
            if out["news"]:
                created = db.save_news(out["news"]) if write else True
                c["news_saved" if created else "news_duplicate"] += 1
                add_row(("NEWS_SAVED" if created else "NEWS_DUPLICATE") + tag, item, out, news=out["news"])
            if out["irrelevant"]:
                c["irrelevant"] += 1
                add_row("IRRELEVANT_AFTER_ARTICLE" + tag, item, out)
            for reason in out["dropped"]:
                c["dropped"] += 1
                add_row(f"DROPPED:{reason}" + tag, item, out)
            if write and row.get("content_hash"):
                db.complete_pending([row["content_hash"]])
        preview_json.append({
            "headline": item["headline"], "text_hint": item["hint"], "status": out["status"],
            "movements": [_dump(m) for m in out["movements"]],
            "news": _dump(out["news"]) if out["news"] else None,
            "irrelevant": out["irrelevant"], "dropped": out["dropped"], "notes": out["notes"]})

    path = _write_csv("pass2", ["action", "type", "headline", "url", "text_hint", "text_quality",
                                "executive_name", "change_type", "new_role", "company",
                                "previous_role", "previous_company", "predecessor", "effective_date",
                                "confidence",
                                "category", "summary", "notes"], csv_rows)
    if not write:
        progress("\n===== PASS 2 JSON (preview) =====")
        progress(json.dumps(preview_json, indent=2, ensure_ascii=False))

    progress("\nPASS 2 RESULT")
    for k in ("movement_saved", "movement_merged", "news_saved", "news_duplicate",
              "irrelevant", "dropped", "retry_download", "retry_gemini"):
        progress(f"  {k:<16}{c[k]:>4}")
    progress(f"\nFull table with every result: {path}")
    return {**c, "csv": path, "json": preview_json, "new_moves": new_moves}


def run_full(preview_csv=None, limit=None, pass2=False, triage_only=False,
             queue_only=False, progress=print) -> dict:
    if preview_csv is not None:
        s = run_stage2(preview_csv=preview_csv, limit=limit, progress=progress)
        if pass2 and s.get("items"):
            s["pass2"] = process_queue(s["items"], write=False, progress=progress)
        return s

    db.init_db()
    s = {}
    if not queue_only:
        s = run_stage2(limit=limit, progress=progress)
    if not triage_only:
        cap = min(PASS2_LIMIT, limit) if limit else PASS2_LIMIT
        rows = [dict(r) for r in db.get_pending(cap, MAX_ATTEMPTS)]
        s["pass2"] = process_queue(rows, write=True, progress=progress)
    return s


def run(progress_callback=None, limit=None) -> dict:
    """
    One call = one full real-time scan: fetch -> Pass 1 -> queue -> Pass 2 -> save, then
    Slack and Sheets for the moves that are genuinely new. Same name and argument as
    main.run(), so the dashboard's "Run Scan Now" button can call it directly.
    """
    def progress(msg=""):
        print(msg)
        if progress_callback:
            first = next((l.strip() for l in str(msg).splitlines() if l.strip()), "")
            if first:
                progress_callback(first[:120])

    summary = run_full(limit=limit, progress=progress)
    new_moves = (summary.get("pass2") or {}).get("new_moves", [])
    if not new_moves:
        progress("No new leadership moves this run.")
        return summary
    try:
        from exporters import sheets, slack        # imported here so the offline checks need no Slack setup
        slack.export(new_moves)
        sheets.export(new_moves)
    except Exception as e:                          # a Slack or Sheets problem must never lose a scan
        progress(f"  [warn] notification step failed: {e}")
    return summary


def main(argv=None) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview-csv", help="use headlines from an old audit CSV; no database writes")
    ap.add_argument("--limit", type=int, help="triage at most this many headlines / read at most this many articles")
    ap.add_argument("--pass2", action="store_true", help="in preview mode, also download articles and run Pass 2")
    ap.add_argument("--triage-only", action="store_true", help="live mode: stop after Pass 1")
    ap.add_argument("--queue-only", action="store_true", help="live mode: skip fetching and Pass 1")
    ap.add_argument("--notify", action="store_true", help="live mode: also send new moves to Slack and Sheets")
    a = ap.parse_args(argv)
    if a.notify and not a.preview_csv and not a.triage_only and not a.queue_only:
        run(limit=a.limit)
    else:
        run_full(preview_csv=a.preview_csv, limit=a.limit, pass2=a.pass2,
                 triage_only=a.triage_only, queue_only=a.queue_only)


if __name__ == "__main__":
    main()