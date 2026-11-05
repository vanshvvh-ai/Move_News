"""
exporters/audit_log.py
-----------------------
Writes a full audit trail CSV every run: every headline/post that was
actually sent to Gemini this run, whether it became a move or was
rejected, and if rejected, why (or at least, that it was). Lets you spot-
check whether Gemini is missing real leadership moves versus correctly
filtering noise.

One timestamped file per run in exports/ — never overwrites, never grows
into one unmanageable file.
"""

import csv
from datetime import datetime
from pathlib import Path

EXPORT_DIR = Path(__file__).resolve().parents[1] / "exports"


def _split_headline(headline: str) -> tuple[str, str]:
    """Headlines are stored as 'title | url' — split them back apart."""
    if " | " in headline:
        title, url = headline.rsplit(" | ", 1)
        return title.strip(), url.strip()
    return headline.strip(), ""


def write_audit_csv(
    news_headlines: list[str],
    news_moves: list,
    linkedin_posts: list[dict],
    linkedin_moves: list,
) -> str:
    """
    Writes exports/audit_<timestamp>.csv covering every headline and
    LinkedIn post processed this run. Returns the filepath written.
    """
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    filepath = EXPORT_DIR / f"sheet_{timestamp}.csv"

    # Build a lookup of URL -> move, so we can tell which headlines/posts
    # actually produced a saved move.
    news_moves_by_url = {m.source_url: m for m in news_moves}
    linkedin_moves_by_url = {m.source_url: m for m in linkedin_moves}

    with filepath.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "source_type", "headline_or_post_text", "url", "status",
            "extracted_name", "extracted_role", "extracted_company", "confidence",
        ])

        for headline in news_headlines:
            title, url = _split_headline(headline)
            move = news_moves_by_url.get(url)
            if move:
                writer.writerow(["news", title, url, "EXTRACTED",
                                  move.executive_name, move.new_role,
                                  move.company, move.confidence])
            else:
                writer.writerow(["news", title, url, "REJECTED_BY_GEMINI",
                                  "", "", "", ""])

        for post in linkedin_posts:
            move = linkedin_moves_by_url.get(post["url"])
            if move:
                writer.writerow(["linkedin", post["text"], post["url"], "EXTRACTED",
                                  move.executive_name, move.new_role,
                                  move.company, move.confidence])
            else:
                writer.writerow(["linkedin", post["text"], post["url"],
                                  "REJECTED_BY_GEMINI", "", "", "", ""])

    return str(filepath)
