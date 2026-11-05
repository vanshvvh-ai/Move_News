"""
db.py
-----
SQLite persistence.

  moves             every leadership move found (one row per EVENT)
  move_sources      every article that reported a move (many per move)
  news              non-movement news items
  news_sources      every article that reported a news item
  processed_items   fingerprints already evaluated by Pass 1 or completed in Pass 2
  pending_articles  work queue: headlines worth reading, article not yet read

Duplicate handling for moves: instead of UNIQUE(name, company) on exact text,
two records are the same event when they have the same change_type, were found
within MERGE_WINDOW_DAYS of each other, and the person and company match by
KEY (see dedupe_keys.py). Same person + same company later with a different
change_type, or long after the window, becomes a new row.

No external dependencies beyond the standard library and dedupe_keys.py.
"""

import hashlib
import os
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from . import dedupe_keys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_configured_db_path = os.environ.get("ALIP_DB")
if _configured_db_path:
    _db_path = Path(_configured_db_path)
    DB_PATH = str(_db_path if _db_path.is_absolute() else PROJECT_ROOT / _db_path)
else:
    DB_PATH = str(PROJECT_ROOT / "alip.db")
SCHEMA_VERSION = 3

MERGE_WINDOW_DAYS = 90        # same person+company+change_type inside this = same event
NEWS_DUP_WINDOW_DAYS = 7      # same-story check looks back this far

_CONF_RANK = {"low": 0, "medium": 1, "high": 2}
_QUALITY_RANK = {"good": 3, "thin": 2, "wrong_page": 1, "missing": 0}


def get_connection() -> sqlite3.Connection:
    """Open a connection to the database file (creates it if it doesn't exist)."""
    return sqlite3.connect(DB_PATH)


# --------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------
_MOVES_V1 = """
CREATE TABLE {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    executive_name TEXT NOT NULL COLLATE NOCASE,
    new_role TEXT NOT NULL,
    company TEXT NOT NULL COLLATE NOCASE,
    source_url TEXT NOT NULL,
    confidence TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    name_key TEXT NOT NULL,
    company_key TEXT NOT NULL,
    change_type TEXT NOT NULL DEFAULT 'appointment',
    previous_role TEXT,
    previous_company TEXT,
    predecessor TEXT,
    effective_date TEXT,
    summary TEXT,
    source_name TEXT,
    published_at TEXT,
    text_quality TEXT,
    needs_review INTEGER NOT NULL DEFAULT 0
)
"""

_OTHER_TABLES_V1 = [
    """CREATE TABLE IF NOT EXISTS move_sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        move_id INTEGER NOT NULL,
        source_url TEXT NOT NULL,
        source_name TEXT,
        added_at TEXT NOT NULL,
        UNIQUE(move_id, source_url)
    )""",
    """CREATE TABLE IF NOT EXISTS news (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        summary TEXT,
        source_name TEXT,
        source_url TEXT NOT NULL UNIQUE,
        published_at TEXT,
        text_quality TEXT,
        discovered_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS news_sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        news_id INTEGER NOT NULL,
        source_url TEXT NOT NULL,
        source_name TEXT,
        added_at TEXT NOT NULL,
        UNIQUE(news_id, source_url)
    )""",
    """CREATE TABLE IF NOT EXISTS pending_articles (
        content_hash TEXT PRIMARY KEY,
        headline TEXT NOT NULL,
        url TEXT NOT NULL,
        published_at TEXT,
        kind TEXT NOT NULL,
        category TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_moves_company_change ON moves(company_key, change_type)",
    "CREATE INDEX IF NOT EXISTS idx_news_category ON news(category, discovered_at)",
]


def _table_exists(conn, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def init_db() -> None:
    """
    Create or upgrade the database. Safe to call every run.
    An existing pre-v1 database is upgraded in place after an automatic
    backup copy is written next to it (alip.db.bak_before_v1).
    """
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS processed_items (
            content_hash TEXT PRIMARY KEY,
            processed_at TEXT NOT NULL
        )
    """)
    conn.commit()

    version = conn.execute("PRAGMA user_version").fetchone()[0]
    has_moves = _table_exists(conn, "moves")
    has_pending_articles = _table_exists(conn, "pending_articles")
    if version < 2:
        if not _table_exists(conn, "moves"):
            conn.execute(_MOVES_V1.format(name="moves"))
        elif version == 0:
            conn.close()
            _backup_before_migration("bak_before_v1")
            conn = get_connection()
            _migrate_moves_to_v1(conn)
        else:                              # version 1 -> 2: one extra column, nothing removed
            conn.close()
            _backup_before_migration("bak_before_v2")
            conn = get_connection()
            _add_column_if_missing(conn, "moves", "predecessor", "TEXT")

    for stmt in _OTHER_TABLES_V1:
        conn.execute(stmt)
    if version < 2:
        conn.execute("PRAGMA user_version = 2")
    conn.commit()

    if version < 3:
        if has_pending_articles or has_moves:
            conn.close()
            _backup_before_migration("bak_before_v3")
            conn = get_connection()
        _add_column_if_missing(conn, "pending_articles", "download_attempts",
                               "INTEGER NOT NULL DEFAULT 0")
        _add_column_if_missing(conn, "pending_articles", "download_state",
                               "TEXT NOT NULL DEFAULT 'pending'")
        conn.execute("PRAGMA user_version = 3")
        conn.commit()

    if _has_missing_source_links(conn):
        conn.close()
        _backup_before_migration("bak_before_source_backfill")
        conn = get_connection()
        _backfill_source_links(conn)
    conn.close()


# def _backup_before_migration() -> None:
#     if os.path.exists(DB_PATH):
#         backup = DB_PATH + ".bak_before_v1"
#         if not os.path.exists(backup):
#             shutil.copy2(DB_PATH, backup)
def _backup_before_migration(suffix: str = "bak_before_v1") -> None:
    if os.path.exists(DB_PATH):
        backup = DB_PATH + "." + suffix
        if not os.path.exists(backup):
            shutil.copy2(DB_PATH, backup)


def _add_column_if_missing(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        conn.commit()


def _has_missing_source_links(conn: sqlite3.Connection) -> bool:
    for parent, sources, parent_id, source_id in (
        ("moves", "move_sources", "id", "move_id"),
        ("news", "news_sources", "id", "news_id"),
    ):
        if conn.execute(
            f"""SELECT 1 FROM {parent} p
                WHERE COALESCE(p.source_url, '') <> ''
                  AND NOT EXISTS (
                      SELECT 1 FROM {sources} s
                      WHERE s.{source_id} = p.{parent_id}
                        AND s.source_url = p.source_url
                  )
                LIMIT 1"""
        ).fetchone():
            return True
    return False


def _backfill_source_links(conn: sqlite3.Connection) -> None:
    """Restore each record's original source association without duplicating links."""
    conn.execute("BEGIN")
    try:
        conn.execute(
            """INSERT OR IGNORE INTO move_sources
               (move_id, source_url, source_name, added_at)
               SELECT m.id, m.source_url, m.source_name, m.discovered_at
               FROM moves m
               WHERE COALESCE(m.source_url, '') <> ''
                 AND NOT EXISTS (
                     SELECT 1 FROM move_sources s
                     WHERE s.move_id = m.id AND s.source_url = m.source_url
                 )"""
        )
        conn.execute(
            """INSERT OR IGNORE INTO news_sources
               (news_id, source_url, source_name, added_at)
               SELECT n.id, n.source_url, n.source_name, n.discovered_at
               FROM news n
               WHERE COALESCE(n.source_url, '') <> ''
                 AND NOT EXISTS (
                     SELECT 1 FROM news_sources s
                     WHERE s.news_id = n.id AND s.source_url = n.source_url
                 )"""
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise



def _migrate_moves_to_v1(conn: sqlite3.Connection) -> None:
    """
    Rebuild `moves` without UNIQUE(executive_name, company) and with the new
    columns. All rows and their ids are kept. Runs inside one transaction:
    if anything fails, nothing changes.
    """
    conn.isolation_level = None          # we manage the transaction by hand
    conn.row_factory = sqlite3.Row
    conn.execute("BEGIN")
    try:
        conn.execute("DROP TABLE IF EXISTS moves_v1")
        conn.execute(_MOVES_V1.format(name="moves_v1"))
        for r in conn.execute("SELECT * FROM moves ORDER BY id").fetchall():
            nk = dedupe_keys.name_key(r["executive_name"])
            ck = dedupe_keys.company_key(r["company"])
            needs_review = 1 if len(nk.split()) < 2 else 0
            conn.execute(
                """INSERT INTO moves_v1
                   (id, executive_name, new_role, company, source_url, confidence,
                    discovered_at, name_key, company_key, needs_review)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (r["id"], r["executive_name"], r["new_role"], r["company"],
                 r["source_url"], r["confidence"], r["discovered_at"],
                 nk, ck, needs_review),
            )
        conn.execute("DROP TABLE moves")
        conn.execute("ALTER TABLE moves_v1 RENAME TO moves")
        conn.execute("""CREATE TABLE IF NOT EXISTS move_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            move_id INTEGER NOT NULL,
            source_url TEXT NOT NULL,
            source_name TEXT,
            added_at TEXT NOT NULL,
            UNIQUE(move_id, source_url))""")
        conn.execute("""INSERT OR IGNORE INTO move_sources (move_id, source_url, added_at)
                        SELECT id, source_url, discovered_at FROM moves""")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.row_factory = None
        conn.isolation_level = ""


# --------------------------------------------------------------------------
# Headline fingerprints (unchanged behaviour)
# --------------------------------------------------------------------------
def hash_content(text: str) -> str:
    """Turn any string (a headline, a post URL) into a fixed-length fingerprint."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_article_url(url: str) -> str:
    """Fingerprint a source article by its canonical URL, independent of its headline."""
    return hash_content(dedupe_keys.canonical_url(url))


def is_already_processed(content_hash: str) -> bool:
    conn = get_connection()
    row = conn.execute(
        "SELECT 1 FROM processed_items WHERE content_hash = ?", (content_hash,)
    ).fetchone()
    conn.close()
    return row is not None


def is_pending_url(url: str) -> bool:
    """Check pending URLs canonically to cover queue rows created by older versions."""
    canonical = dedupe_keys.canonical_url(url)
    if not canonical:
        return False
    conn = get_connection()
    urls = conn.execute("SELECT url FROM pending_articles").fetchall()
    conn.close()
    return any(dedupe_keys.canonical_url(row[0]) == canonical for row in urls)


def mark_processed(content_hash: str) -> None:
    conn = get_connection()
    conn.execute(
        "INSERT OR IGNORE INTO processed_items (content_hash, processed_at) VALUES (?, ?)",
        (content_hash, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


# --------------------------------------------------------------------------
# Moves
# --------------------------------------------------------------------------
def _find_match(candidates, nk: str, name: str, company: str):
    """Return (row, fuzzy, via_acronym) for the first matching candidate, else None."""
    ck = dedupe_keys.company_key(company)
    for row in candidates:                              # tier 1: exact keys
        if row["name_key"] == nk and row["company_key"] == ck:
            return row, False, False
    for row in candidates:                              # tier 2: partial name + same company
        same, via_acronym = dedupe_keys.same_company(row["company"], company)
        if same and dedupe_keys.names_overlap(row["name_key"], nk):
            return row, True, via_acronym
    return None


def _add_move_source(conn, move_id: int, url: str, source_name) -> None:
    if url:
        conn.execute(
            "INSERT OR IGNORE INTO move_sources (move_id, source_url, source_name, added_at) "
            "VALUES (?,?,?,?)",
            (move_id, url, source_name, datetime.now().isoformat()),
        )


def _merge_into(conn, row, move, nk: str, fuzzy: bool, via_acronym: bool) -> None:
    """Fill gaps in the stored row from the new record. Never overwrites good data."""
    upd = {}

    # fuller name wins ("Dover" -> "Josh Dover")
    if len(nk.split()) > len(row["name_key"].split()) and \
            set(row["name_key"].split()) <= set(nk.split()):
        upd["executive_name"] = move.executive_name
        upd["name_key"] = nk

    # for acronym matches, the spelled-out company is the better value
    if via_acronym and len(move.company) > len(row["company"]):
        upd["company"] = move.company
        upd["company_key"] = dedupe_keys.company_key(move.company)

    # keep the first role unless it was a placeholder
    if (not row["new_role"] or row["new_role"].strip().lower() in ("unknown role", "")) \
            and move.new_role:
        upd["new_role"] = move.new_role

    # fill-if-empty fields
    for field in ("previous_role", "previous_company", "predecessor", "effective_date",
                  "summary", "source_name", "published_at"):
        new_val = getattr(move, field, None)
        if new_val and not row[field]:
            upd[field] = new_val
    if "summary" in upd and getattr(move, "text_quality", None):
        upd["text_quality"] = move.text_quality
    elif getattr(move, "text_quality", None) and \
            _QUALITY_RANK.get(move.text_quality, -1) > _QUALITY_RANK.get(row["text_quality"], -1):
        upd["text_quality"] = move.text_quality

    # higher confidence wins
    if _CONF_RANK.get(move.confidence, -1) > _CONF_RANK.get(row["confidence"], -1):
        upd["confidence"] = move.confidence

    # a fuzzy merge is a guess: flag it so a person can check
    if fuzzy:
        upd["needs_review"] = 1

    if upd:
        sets = ", ".join(f"{k} = ?" for k in upd)
        conn.execute(f"UPDATE moves SET {sets} WHERE id = ?", (*upd.values(), row["id"]))


def save_move(move) -> bool:
    """
    Save a leadership move. Returns True if a NEW row was created, False if it
    was merged into an existing event (so callers such as Slack alerts only
    fire for genuinely new moves). Every call records the article link.
    """
    nk = dedupe_keys.name_key(move.executive_name)
    ck = dedupe_keys.company_key(move.company)
    change_type = (getattr(move, "change_type", None) or "appointment").strip().lower()
    source_name = getattr(move, "source_name", None)

    conn = get_connection()
    conn.row_factory = sqlite3.Row
    try:
        cutoff = (datetime.now() - timedelta(days=MERGE_WINDOW_DAYS)).isoformat()
        candidates = conn.execute(
            "SELECT * FROM moves WHERE change_type = ? AND discovered_at >= ?",
            (change_type, cutoff),
        ).fetchall()

        found = _find_match(candidates, nk, move.executive_name, move.company)
        if found:
            row, fuzzy, via_acronym = found
            _merge_into(conn, row, move, nk, fuzzy, via_acronym)
            _add_move_source(conn, row["id"], move.source_url, source_name)
            conn.commit()
            return False

        needs_review = 1 if len(nk.split()) < 2 else 0
        cur = conn.execute(
            """INSERT INTO moves
               (executive_name, new_role, company, source_url, confidence, discovered_at,
                name_key, company_key, change_type, previous_role, previous_company, predecessor,
                effective_date, summary, source_name, published_at, text_quality, needs_review)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                move.executive_name, move.new_role or "", move.company, move.source_url,
                move.confidence, datetime.now().isoformat(), nk, ck, change_type,
                getattr(move, "previous_role", None), getattr(move, "previous_company", None), getattr(move, "predecessor", None),
                getattr(move, "effective_date", None), getattr(move, "summary", None),
                source_name, getattr(move, "published_at", None),
                getattr(move, "text_quality", None), needs_review,
            ),
        )
        _add_move_source(conn, cur.lastrowid, move.source_url, source_name)
        conn.commit()
        return True
    finally:
        conn.close()


def get_all_moves() -> list[sqlite3.Row]:
    """Return every move ever recorded, newest first."""
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM moves ORDER BY discovered_at DESC").fetchall()
    conn.close()
    return rows


def search_moves(search: str = "", company: str = "", confidence: str = "", limit: int = 100) -> list[dict]:
    """
    Moves ki list nikaalo, optional filters ke saath.
      search     -> naam, role ya company mein kahin bhi ye text mile
      company    -> sirf is company ki moves
      confidence -> "high", "medium" ya "low"
      limit      -> maximum kitni rows wapas deni hain
    Newest pehle aati hain.
    """
    query = "SELECT * FROM moves WHERE 1=1"
    params = []

    if search:
        query += " AND (executive_name LIKE ? OR new_role LIKE ? OR company LIKE ?)"
        like = f"%{search}%"
        params += [like, like, like]

    if company:
        query += " AND company LIKE ?"
        params.append(f"%{company}%")

    if confidence:
        query += " AND LOWER(confidence) = ?"
        params.append(confidence.lower())

    query += " ORDER BY discovered_at DESC LIMIT ?"
    params.append(limit)

    conn = get_connection()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_stats() -> dict:
    conn = get_connection()
    total = conn.execute("SELECT COUNT(*) FROM moves").fetchone()[0]
    high = conn.execute(
        "SELECT COUNT(*) FROM moves WHERE LOWER(confidence) = 'high'"
    ).fetchone()[0]
    cutoff = (datetime.now() - timedelta(hours=24)).isoformat()
    last_24h = conn.execute(
        "SELECT COUNT(*) FROM moves WHERE discovered_at >= ?", (cutoff,)
    ).fetchone()[0]
    conn.close()
    return {"total_moves": total, "found_last_24h": last_24h, "high_confidence": high}


def find_probable_duplicates() -> list[tuple]:
    """
    Report-only: pairs of existing moves that the matching rules consider the
    same event. Nothing is changed. Use it to review old data and to decide
    what to add to COMPANY_ALIASES.
    """
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM moves ORDER BY id").fetchall()
    conn.close()
    pairs = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if a["change_type"] != b["change_type"]:
                continue
            same, _ = dedupe_keys.same_company(a["company"], b["company"])
            if same and dedupe_keys.names_overlap(a["name_key"], b["name_key"]):
                pairs.append((a, b))
    return pairs


# --------------------------------------------------------------------------
# News
# --------------------------------------------------------------------------
def _add_news_source(conn: sqlite3.Connection, news_id: int, url: str,
                     source_name, added_at: str) -> None:
    if url:
        conn.execute(
            "INSERT OR IGNORE INTO news_sources (news_id, source_url, source_name, added_at) "
            "VALUES (?,?,?,?)", (news_id, url, source_name, added_at),
        )


def save_news(item) -> bool:
    """
    Save a news item. Returns True if a new row was created. If the URL is
    already stored, or a very similar story in the same category was stored
    in the last NEWS_DUP_WINDOW_DAYS, the link is attached to the existing
    story and False is returned.
    """
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    try:
        source_name = getattr(item, "source_name", None)
        now = datetime.now().isoformat()

        same_url = conn.execute("SELECT id FROM news WHERE source_url = ?",
                                (item.source_url,)).fetchone()
        if same_url:
            _add_news_source(conn, same_url["id"], item.source_url, source_name, now)
            conn.commit()
            return False

        cutoff = (datetime.now() - timedelta(days=NEWS_DUP_WINDOW_DAYS)).isoformat()
        recent = conn.execute(
            "SELECT id, title FROM news WHERE category = ? AND discovered_at >= ?",
            (item.category, cutoff),
        ).fetchall()
        for r in recent:
            if dedupe_keys.same_story(r["title"], item.title):
                _add_news_source(conn, r["id"], item.source_url, source_name, now)
                conn.commit()
                return False

        cur = conn.execute(
            """INSERT INTO news
               (title, category, summary, source_name, source_url, published_at,
                text_quality, discovered_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (item.title, item.category, getattr(item, "summary", None), source_name,
             item.source_url, getattr(item, "published_at", None),
             getattr(item, "text_quality", None), now),
        )
        _add_news_source(conn, cur.lastrowid, item.source_url, source_name, now)
        conn.commit()
        return True
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Work queue: headlines worth reading whose article has not been read yet
# --------------------------------------------------------------------------
def add_pending(content_hash: str, headline: str, url: str, published_at,
                kind: str, category=None) -> None:
    conn = get_connection()
    canonical = dedupe_keys.canonical_url(url)
    try:
        conn.execute("BEGIN IMMEDIATE")
        if canonical and any(
            dedupe_keys.canonical_url(row[0]) == canonical
            for row in conn.execute("SELECT url FROM pending_articles").fetchall()
        ):
            conn.commit()
            return
        conn.execute(
            """INSERT OR IGNORE INTO pending_articles
               (content_hash, headline, url, published_at, kind, category, attempts,
                download_attempts, download_state, created_at)
               VALUES (?,?,?,?,?,?,0,0,'pending',?)""",
            (content_hash, headline, canonical, published_at, kind, category,
             datetime.now().isoformat()),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_pending(limit: int, max_attempts: int = 3) -> list[sqlite3.Row]:
    """Return queued items oldest first, including entries using headline-only fallback."""
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM pending_articles ORDER BY created_at LIMIT ?",
            (limit,),
        ).fetchall()
        return rows
    finally:
        conn.close()


def record_download_failure(content_hash: str, max_attempts: int,
                            permanent: bool = False) -> tuple[int, bool]:
    """Record one failed download and persist when only headline fallback remains."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """UPDATE pending_articles
               SET download_attempts = download_attempts + 1,
                   download_state = CASE
                       WHEN ? OR download_attempts + 1 >= ? THEN 'fallback'
                       ELSE 'pending'
                   END
               WHERE content_hash = ?""",
            (int(permanent), max_attempts, content_hash),
        )
        row = conn.execute(
            """SELECT download_attempts, download_state
               FROM pending_articles WHERE content_hash = ?""",
            (content_hash,),
        ).fetchone()
        conn.commit()
        if row is None:
            return 0, bool(permanent)
        return row[0], row[1] == "fallback"
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def bump_attempts(content_hashes: list[str], max_attempts: int = 3) -> None:
    """Compatibility helper for legacy callers; retry budgets use download_attempts."""
    conn = get_connection()
    try:
        conn.executemany(
            """UPDATE pending_articles
               SET download_attempts = download_attempts + 1,
                   attempts = attempts + 1,
                   download_state = CASE
                       WHEN download_attempts + 1 >= ? THEN 'fallback'
                       ELSE download_state
                   END
               WHERE content_hash = ?""",
            [(max_attempts, h) for h in content_hashes],
        )
        conn.commit()
    finally:
        conn.close()


def remove_pending(content_hashes: list[str]) -> None:
    conn = get_connection()
    conn.executemany("DELETE FROM pending_articles WHERE content_hash = ?",
                     [(h,) for h in content_hashes])
    conn.commit()
    conn.close()


def _complete_pending_rows(conn: sqlite3.Connection, content_hashes: list[str]) -> None:
    now = datetime.now().isoformat()
    conn.executemany(
        "INSERT OR IGNORE INTO processed_items (content_hash, processed_at) VALUES (?, ?)",
        [(content_hash, now) for content_hash in content_hashes],
    )
    conn.executemany(
        "DELETE FROM pending_articles WHERE content_hash = ?",
        [(content_hash,) for content_hash in content_hashes],
    )


def complete_pending(content_hashes: list[str]) -> None:
    """Atomically mark queue items processed and remove them from pending."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        _complete_pending_rows(conn, content_hashes)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

# def search_moves(search: str = "", company: str = "", confidence: str = "", limit: int = 100) -> list[dict]:
#     """
#     Moves ki list nikaalo, optional filters ke saath.
#       search     -> naam, role ya company mein kahin bhi ye text mile
#       company    -> sirf is company ki moves
#       confidence -> "high", "medium" ya "low"
#       limit      -> maximum kitni rows wapas deni hain
#     Newest pehle aati hain.
#     """
#     query = "SELECT * FROM moves WHERE 1=1"
#     params = []

#     if search:
#         query += " AND (executive_name LIKE ? OR new_role LIKE ? OR company LIKE ?)"
#         like = f"%{search}%"
#         params += [like, like, like]

#     if company:
#         query += " AND company LIKE ?"
#         params.append(f"%{company}%")

#     if confidence:
#         query += " AND LOWER(confidence) = ?"
#         params.append(confidence.lower())

#     query += " ORDER BY discovered_at DESC LIMIT ?"
#     params.append(limit)

#     conn = get_connection()
#     conn.row_factory = sqlite3.Row
#     rows = conn.execute(query, params).fetchall()
#     conn.close()
#     return [dict(r) for r in rows]


# def get_stats() -> dict:
#     conn = get_connection()
#     total = conn.execute("SELECT COUNT(*) FROM moves").fetchone()[0]
#     high = conn.execute(
#         "SELECT COUNT(*) FROM moves WHERE LOWER(confidence) = 'high'"
#     ).fetchone()[0]
#     cutoff = (datetime.now() - timedelta(hours=24)).isoformat()
#     last_24h = conn.execute(
#         "SELECT COUNT(*) FROM moves WHERE discovered_at >= ?", (cutoff,)
#     ).fetchone()[0]
#     conn.close()
#     return {"total_moves": total, "found_last_24h": last_24h, "high_confidence": high}