"""
view_db.py
----------
Quick inspection tool — run this anytime to see everything currently
stored in alip.db without needing a GUI tool.

Run:
    python view_db.py
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from alip.database import db

def main():
    moves = db.get_all_moves()
    print(f"=== {len(moves)} total move(s) in database ===\n")
    for row in moves:
        print(f"[{row['discovered_at']}] {row['executive_name']} -> "
              f"{row['new_role']} @ {row['company']} ({row['confidence']})")
        print(f"    {row['source_url']}\n")

    conn = db.get_connection()
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS count FROM processed_articles"
        ).fetchone()["count"]
    finally:
        conn.close()
    print(f"=== {count} headline/post(s) marked as processed (won't be re-sent to Gemini) ===")

if __name__ == "__main__":
    main()
