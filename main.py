"""
main.py
-------
Orchestration only. This file should never grow business logic — if you
find yourself writing a regex, a prompt string, or a URL format here, that
code belongs in one of the other files instead.

Gemini call budget per run: 2 calls total (1 for all new headlines batched
together, 1 for all new LinkedIn posts batched together) — regardless of
how many queries/posts exist. This is what keeps you under the free-tier
daily request quota.

The database (db.py) adds a layer on top of that: headlines/posts already
sent to Gemini on a previous run are skipped entirely, so re-running this
script doesn't re-spend quota re-analyzing the same content twice.

Run:
    python main.py
"""

import concurrent.futures

from alip import config
from alip.database import db
from alip.core import utils
from alip.ai.ai_client import (
    extract_moves_from_headlines,
    extract_moves_from_linkedin_batch,
    GeminiExtractionError,
)
from sources import google_news, linkedin
from exporters import slack, sheets, audit_log


# def _save_move_normalized(move) -> bool:
#     """
#     Normalize company (and name casing) before saving, so "XYZ Corp" and
#     "XYZ Corporation" are recognized as the same entity by the database's
#     UNIQUE(executive_name, company) constraint, not treated as two
#     different companies.
#     """
#     move.company = utils.normalize_company(move.company).title()
#     move.executive_name = utils.normalize_name(move.executive_name).title()
#     return db.save_move(move)

def _save_move_normalized(move) -> bool:
    """
    Matching now happens by KEY inside db.save_move(), so name and company are
    kept exactly as written (only extra spaces are tidied). This stops
    "CAA" turning into "Caa" and "ECS Group" into "Ecs Group".
    """
    move.company = " ".join(move.company.split())
    move.executive_name = " ".join(move.executive_name.split())
    return db.save_move(move)

def _notify(msg: str, progress_callback=None) -> None:
    """Print to terminal as always, and additionally push to a live UI
    callback if one was provided (e.g. app.py's Streamlit status box)."""
    print(msg)
    if progress_callback:
        progress_callback(msg)


def run(progress_callback=None) -> dict:
    """
    progress_callback: optional function(str) -> None, called at each
    stage with a short status message. Used by app.py to show live scan
    progress instead of a static spinner. Terminal use (python main.py)
    doesn't need to pass this — plain print() output still happens either way.
    """
    db.init_db()
    _notify("ALIP — scanning for aviation leadership moves...\n", progress_callback)

    all_moves = []

    # -------------------------------------------------------------------
    # 1. Background monitor
    # -------------------------------------------------------------------
    _notify("[1/2] Background monitor (Google News RSS + Gemini)", progress_callback)
    all_headlines = []
    seen_urls = set()

    query_region_pairs = [
        (query, region)
        for query in config.GOOGLE_NEWS_QUERIES
        for region in config.GOOGLE_NEWS_REGIONS
    ]

    def _fetch_one(pair):
        query, region = pair
        return query, region, google_news.fetch_headlines(query, region)

    # Run multiple fetches AT THE SAME TIME instead of one after another —
    # this is the main fix for the ~1 hour runtime. Each fetch is mostly
    # network wait time, so overlapping several of them cuts real wall-clock
    # time substantially without doing any more actual work than before.
    with concurrent.futures.ThreadPoolExecutor(max_workers=config.FETCH_CONCURRENCY) as executor:
        futures = [executor.submit(_fetch_one, pair) for pair in query_region_pairs]
        completed = 0
        for future in concurrent.futures.as_completed(futures):
            query, region, headlines = future.result()
            completed += 1
            _notify(f"Scanning Google News ({query}, {region['gl']}) "
                     f"[{completed}/{len(query_region_pairs)}]", progress_callback)
            print(f"  '{query}' [{region['gl']}]: {len(headlines)} headlines")
            for headline in headlines:
                # Same article can surface in multiple regional editions —
                # dedupe by URL so it isn't sent to Gemini multiple times.
                url = headline.rsplit(" | ", 1)[-1]
                if url not in seen_urls:
                    seen_urls.add(url)
                    all_headlines.append(headline)

    # Keep only headlines we haven't sent to Gemini before
    new_headlines = []
    for headline in all_headlines:
        h = db.hash_content(headline)
        if not db.is_already_processed(h):
            new_headlines.append(headline)

    print(f"  {len(new_headlines)} of {len(all_headlines)} headlines are new")

    _notify(f"Extracting leadership moves with Gemini ({len(new_headlines)} headlines)...",
            progress_callback)
    try:
        new_news_moves = extract_moves_from_headlines(new_headlines)
        news_extraction_succeeded = True
    except GeminiExtractionError as e:
        print(f"  [warn] Gemini extraction genuinely failed (after retries) — these "
              f"{len(new_headlines)} headline(s) will NOT be marked processed, so they'll "
              f"be retried next run instead of being silently lost: {e}")
        new_news_moves = []
        news_extraction_succeeded = False

    if new_headlines and news_extraction_succeeded and not new_news_moves:
        # Gemini genuinely evaluated these and rejected all of them. Print
        # the actual headlines so we can tell whether that's correct
        # (genuinely no leadership news today) or the prompt being too strict.
        print("    [debug] 0 moves extracted from these new headlines:")
        for h in new_headlines:
            print(f"    [debug]   - {h}")

    # Only mark these as "processed" if extraction actually succeeded — a
    # failed API call means they were never really evaluated, so they need
    # to remain eligible for retry next run instead of being lost forever.
    if news_extraction_succeeded:
        for headline in new_headlines:
            db.mark_processed(db.hash_content(headline))

    # save_move() returns False if this (executive_name, company) already
    # exists — e.g. a DIFFERENT headline describing the SAME real-world
    # appointment. Only keep truly new ones for display/export.
    genuinely_new_news_moves = [m for m in new_news_moves if _save_move_normalized(m)]
    all_moves.extend(genuinely_new_news_moves)

    # -------------------------------------------------------------------
    # 2. Hyper-fresh tracker (LinkedIn)
    # -------------------------------------------------------------------
    _notify("\n[2/2] Hyper-fresh tracker (LinkedIn)", progress_callback)
    discovered_urls = linkedin.discover_posts()
    print(f"  Discovered {len(discovered_urls)} LinkedIn post(s) via search.")

    manual_urls: list[str] = [
        # "https://www.linkedin.com/posts/example-post-slug",
    ]
    all_urls = list(set(discovered_urls + manual_urls))

    # Keep only URLs we haven't processed before
    new_urls = []
    for url in all_urls:
        h = db.hash_content(url)
        if not db.is_already_processed(h):
            new_urls.append(url)

    print(f"  {len(new_urls)} of {len(all_urls)} LinkedIn posts are new")

    if new_urls:
        _notify(f"Scanning LinkedIn ({len(new_urls)} post(s))...", progress_callback)
    scraped_posts = [linkedin.scrape_post_text(url) for url in new_urls]

    if scraped_posts:
        _notify("Extracting leadership moves from LinkedIn posts with Gemini...",
                progress_callback)
    try:
        new_linkedin_moves = extract_moves_from_linkedin_batch(scraped_posts)
        linkedin_extraction_succeeded = True
    except GeminiExtractionError as e:
        print(f"  [warn] Gemini LinkedIn extraction genuinely failed (after retries) — these "
              f"{len(new_urls)} post(s) will NOT be marked processed: {e}")
        new_linkedin_moves = []
        linkedin_extraction_succeeded = False

    if linkedin_extraction_succeeded:
        for url in new_urls:
            db.mark_processed(db.hash_content(url))

    genuinely_new_linkedin_moves = [m for m in new_linkedin_moves if _save_move_normalized(m)]
    all_moves.extend(genuinely_new_linkedin_moves)

    # -------------------------------------------------------------------
    # Dedupe + cap (in-memory, for THIS run's console/export output)
    # -------------------------------------------------------------------
    seen_keys = set()
    deduped = []
    for m in all_moves:
        key = (m.executive_name.strip().lower(), m.company.strip().lower())
        if key not in seen_keys:
            seen_keys.add(key)
            deduped.append(m)
    final_moves = deduped[:config.MAX_FINAL_RESULTS]

    print(f"\nFound {len(final_moves)} NEW candidate move(s) this run "
          f"(capped at {config.MAX_FINAL_RESULTS}).\n")
    for i, m in enumerate(final_moves, 1):
        print(f"{i}. {m.executive_name} -> {m.new_role} @ {m.company} "
              f"[{m.confidence}]\n   {m.source_url}")

    _notify("Exporting results...", progress_callback)
    audit_path = audit_log.write_audit_csv(
        news_headlines=new_headlines,
        news_moves=new_news_moves,
        linkedin_posts=scraped_posts,
        linkedin_moves=new_linkedin_moves,
    )
    print(f"  [ok] Full headline audit written to {audit_path}")
    slack.export(final_moves)
    sheets.export(final_moves)

    
    # Scan ka chhota report — API isi se manager ko bata payegi ki kya hua.
    warnings = []
    if not news_extraction_succeeded:
        warnings.append("Gemini Failed on new headlines — those headlines will try again in next scan.")
    if not linkedin_extraction_succeeded:
        warnings.append("Gemini Failed on LinkedIn posts — those posts will try again in next scan.")

    return {
        "headlines_fetched": len(all_headlines),
        "headlines_new": len(new_headlines),
        "linkedin_posts_new": len(new_urls),
        "new_moves_count": len(final_moves),
        "new_moves": [m.model_dump() for m in final_moves],
        "audit_file": audit_path,
        "warnings": warnings,
    }



if __name__ == "__main__":
    run()

    