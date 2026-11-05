import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""
stage1_check.py
---------------
Checks the new db.py + dedupe_keys.py on a COPY of your database.
Your real alip.db is never modified. No Gemini, no internet, no pydantic.

    python -m tests.stage1_check                 (uses alip.db in the current folder)
    python -m tests.stage1_check path\\to\\other.db
"""
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

from alip.database import db

SRC = sys.argv[1] if len(sys.argv) > 1 else "alip.db"
TEST_DIR = tempfile.TemporaryDirectory(prefix="alip-stage1-")
TEST = os.path.join(TEST_DIR.name, "alip_stage1_test.db")

results = []


def check(label, ok, detail=""):
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"   ({detail})" if detail else ""))


def q(sql, *args):
    c = sqlite3.connect(TEST)
    c.row_factory = sqlite3.Row
    rows = c.execute(sql, args).fetchall()
    c.close()
    return rows


def move(name, role, company, url, conf="high", **kw):
    return NS(executive_name=name, new_role=role, company=company,
              source_url=url, confidence=conf, **kw)


def age_row(move_id, days):
    c = sqlite3.connect(TEST)
    old = (datetime.now() - timedelta(days=days)).isoformat()
    c.execute("UPDATE moves SET discovered_at=? WHERE id=?", (old, move_id))
    c.commit()
    c.close()


# ---------------------------------------------------------------- migration
print("\n1. MIGRATION of a copy of", SRC)
if os.path.exists(SRC):
    shutil.copy2(SRC, TEST)
    db.DB_PATH = TEST
    before = q("SELECT * FROM moves ORDER BY id")
    pending_before = q("SELECT content_hash, attempts FROM pending_articles ORDER BY content_hash") \
        if q("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pending_articles'") else []
    version_before = q("PRAGMA user_version")[0][0]
    has_moves = bool(q("SELECT 1 FROM sqlite_master WHERE type='table' AND name='moves'"))
    db.init_db()
    after = q("SELECT * FROM moves ORDER BY id")
    check("row count unchanged", len(before) == len(after), f"{len(before)} -> {len(after)}")
    check("ids and names preserved",
          [(r["id"], r["executive_name"], r["company"]) for r in before] ==
          [(r["id"], r["executive_name"], r["company"]) for r in after])
    check("user_version is 3", q("PRAGMA user_version")[0][0] == 3)
    backup = (TEST + ".bak_before_v3" if version_before == 2 else
              TEST + ".bak_before_v2" if version_before == 1 else
              TEST + ".bak_before_v1" if version_before == 0 and has_moves else None)
    check("backup written when a schema migration is required",
          backup is None or os.path.exists(backup))
    check("every old row has a source link",
          q("""SELECT COUNT(*) c FROM moves m
               WHERE NOT EXISTS (
                   SELECT 1 FROM move_sources s
                   WHERE s.move_id=m.id AND s.source_url=m.source_url
               )""")[0]["c"] == 0)
    db.init_db()
    check("running init_db twice changes nothing", len(q("SELECT * FROM moves")) == len(before))
    check("processed_items untouched",
          q("SELECT COUNT(*) c FROM processed_items")[0]["c"] ==
          sqlite3.connect(SRC).execute("SELECT COUNT(*) FROM processed_items").fetchone()[0])
    check("pending rows and legacy attempt values preserved during retry migration",
          [(r["content_hash"], r["attempts"]) for r in pending_before] ==
          [(r["content_hash"], r["attempts"]) for r in
           q("SELECT content_hash, attempts FROM pending_articles ORDER BY content_hash")])
    check("new download retry fields start independently of legacy attempts",
          all(r["download_attempts"] == 0 and r["download_state"] == "pending"
              for r in q("SELECT * FROM pending_articles")))

    original = q("SELECT id, source_url FROM moves ORDER BY id LIMIT 1")
    if original:
        c = sqlite3.connect(TEST)
        c.execute("DELETE FROM move_sources WHERE move_id=? AND source_url=?",
                  (original[0]["id"], original[0]["source_url"]))
        c.commit()
        c.close()
        db.init_db()
        check("init_db backfills a missing original move source",
              q("SELECT COUNT(*) c FROM move_sources WHERE move_id=? AND source_url=?",
                original[0]["id"], original[0]["source_url"])[0]["c"] == 1)
        db.init_db()
        check("source backfill is idempotent",
              q("SELECT COUNT(*) c FROM move_sources WHERE move_id=? AND source_url=?",
                original[0]["id"], original[0]["source_url"])[0]["c"] == 1)
else:
    print("  (no", SRC, "found - skipping, testing on a fresh database instead)")
    db.DB_PATH = TEST
    db.init_db()
    check("fresh database created", q("PRAGMA user_version")[0][0] == 3)

# ------------------------------------------------------------- duplicates
print("\n2. DUPLICATES already sitting in your data (report only)")
pairs = db.find_probable_duplicates()
print(f"  {len(pairs)} probable duplicate pair(s):")
for a, b in pairs[:15]:
    print(f"    #{a['id']} {a['executive_name']} / {a['company']}   <->   "
          f"#{b['id']} {b['executive_name']} / {b['company']}")

# ---------------------------------------------------------------- scenarios
print("\n3. SAVE SCENARIOS (new rows are added to the test copy)")
base = len(q("SELECT * FROM moves"))

r1 = db.save_move(move("Zed Sharma", "CEO", "IndiGo", "https://a.com/1"))
r2 = db.save_move(move("Sharma Zed", "Chief Executive", "InterGlobe Aviation", "https://b.com/2",
                       previous_role="COO"))
rows = q("SELECT * FROM moves WHERE name_key = 'sharma zed'")
check("reordered name + company alias = one row", r1 and not r2 and len(rows) == 1)
check("merge filled previous_role from 2nd article", rows[0]["previous_role"] == "COO")
check("both article links kept",
      q("SELECT COUNT(*) c FROM move_sources WHERE move_id=?", rows[0]["id"])[0]["c"] == 2)

# r3 = db.save_move(move("Dover", "MD, Legislative Affairs", "Caa", "https://c.com/3"))
# r4 = db.save_move(move("Josh Dover", "Managing Director", "Cargo Airline Association",
#                        "https://d.com/4"))
# rows = q("SELECT * FROM moves WHERE name_key LIKE '%dover%'")
# check("surname-only + acronym company merges into one row", r3 and not r4 and len(rows) == 1)
# check("name upgraded to the fuller one", rows[0]["executive_name"] == "Josh Dover")
# check("company upgraded to the spelled-out one",
#       rows[0]["company"] == "Cargo Airline Association")
# check("fuzzy merge is flagged for review", rows[0]["needs_review"] == 1)

r3 = db.save_move(move("Hartwell", "MD, Legislative Affairs", "Qpa", "https://c.com/3"))
r4 = db.save_move(move("Jonas Hartwell", "Managing Director", "Quartz Pilots Association",
                       "https://d.com/4"))
rows = q("SELECT * FROM moves WHERE name_key LIKE '%hartwell%'")
check("surname-only + acronym company merges into one row", r3 and not r4 and len(rows) == 1)
check("name upgraded to the fuller one", rows[0]["executive_name"] == "Jonas Hartwell")
check("company upgraded to the spelled-out one",
      rows[0]["company"] == "Quartz Pilots Association")
check("fuzzy merge is flagged for review", rows[0]["needs_review"] == 1)

r5 = db.save_move(move("Mira Patel", "CEO", "Air India", "https://e.com/5"))
r6 = db.save_move(move("Mira Patel", "CEO", "Air India Express", "https://f.com/6"))
check("Air India vs Air India Express stay separate", r5 and r6)

r7 = db.save_move(move("Leo Grant", "CEO", "Zeta Air", "https://g.com/7", change_type="appointment"))
r8 = db.save_move(move("Leo Grant", "", "Zeta Air", "https://h.com/8", change_type="departure"))
check("same person+company, different change_type = new row", r7 and r8)

lid = q("SELECT id FROM moves WHERE name_key='grant leo' AND change_type='appointment'")[0]["id"]
age_row(lid, 120)
r9 = db.save_move(move("Leo Grant", "CEO", "Zeta Air", "https://i.com/9", change_type="appointment"))
check("same event type 120 days later = new row", r9)

r10 = db.save_move(move("Kumar", "CFO", "Beta Air", "https://j.com/10", conf="low"))
row = q("SELECT * FROM moves WHERE company='Beta Air'")[0]
check("single-word name is flagged for review", row["needs_review"] == 1)

check("rows added = new events only (8 expected)", len(q("SELECT * FROM moves")) - base == 8,
      f"{len(q('SELECT * FROM moves')) - base} added")

# --------------------------------------------------------------------- news
print("\n4. NEWS")
n1 = db.save_news(NS(title="FedEx Reveals Heritage Livery 777F as Memphis Hub Takes Founder's Name",
                     category="cargo", summary="s", source_name="A", source_url="https://n.com/1"))
n2 = db.save_news(NS(title="FedEx Debuts Retro 777F at Renamed Memphis Hub",
                     category="cargo", summary="s", source_name="B", source_url="https://n.com/2"))
n3 = db.save_news(NS(title="FedEx Debuts Retro 777F at Renamed Memphis Hub",
                     category="cargo", summary="s", source_name="B", source_url="https://n.com/2"))
n4 = db.save_news(NS(title="Southwest On-Time Performance Drops After Boarding Changes",
                     category="airlines", summary="s", source_name="C", source_url="https://n.com/3"))
check("same story, 2nd outlet: link attached, no new row", n1 and not n2)
check("exact same URL again: ignored", not n3)
check("different story: new row", n4)
check("story keeps both outlet links",
      q("""SELECT COUNT(*) c FROM news_sources
           WHERE news_id=(SELECT id FROM news WHERE source_url='https://n.com/1')""")[0]["c"] == 2)

# -------------------------------------------------------------- transactions
print("\n5. TRANSACTION ROLLBACK")
conn = sqlite3.connect(TEST)
conn.execute(
    """CREATE TRIGGER fail_move_source BEFORE INSERT ON move_sources
       WHEN NEW.source_url='https://rollback.test/move'
       BEGIN SELECT RAISE(ABORT, 'forced source failure'); END"""
)
conn.commit()
conn.close()
move_failed = False
try:
    db.save_move(move("Rollback Check", "CEO", "Rollback Air", "https://rollback.test/move"))
except sqlite3.IntegrityError:
    move_failed = True
conn = sqlite3.connect(TEST)
conn.execute("DROP TRIGGER fail_move_source")
conn.commit()
conn.close()
check("failed movement source association rolls back the move",
      move_failed and q("SELECT COUNT(*) c FROM moves WHERE source_url=?",
                        "https://rollback.test/move")[0]["c"] == 0)

conn = sqlite3.connect(TEST)
conn.execute(
    """CREATE TRIGGER fail_news_source BEFORE INSERT ON news_sources
       WHEN NEW.source_url='https://rollback.test/news'
       BEGIN SELECT RAISE(ABORT, 'forced source failure'); END"""
)
conn.commit()
conn.close()
news_failed = False
try:
    db.save_news(NS(title="Rollback Check News", category="test",
                    source_url="https://rollback.test/news"))
except sqlite3.IntegrityError:
    news_failed = True
conn = sqlite3.connect(TEST)
conn.execute("DROP TRIGGER fail_news_source")
conn.commit()
conn.close()
check("failed news source association rolls back the news row",
      news_failed and q("SELECT COUNT(*) c FROM news WHERE source_url=?",
                        "https://rollback.test/news")[0]["c"] == 0)

# -------------------------------------------------------- source backfill
print("\n6. SOURCE ASSOCIATION BACKFILL")
c = sqlite3.connect(TEST)
c.execute(
    """INSERT INTO news
       (title, category, source_url, discovered_at)
       VALUES (?, ?, ?, ?)""",
    ("Legacy backfill story", "migration_test", "https://legacy.test/story",
     datetime.now().isoformat()),
)
legacy_news_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
c.commit()
c.close()
db.init_db()
check("news source link restored from the existing record",
      q("SELECT COUNT(*) c FROM news_sources WHERE news_id=? AND source_url=?",
        legacy_news_id, "https://legacy.test/story")[0]["c"] == 1)
db.init_db()
check("news source backfill does not duplicate associations",
      q("SELECT COUNT(*) c FROM news_sources WHERE news_id=?",
        legacy_news_id)[0]["c"] == 1)

# -------------------------------------------------------------------- queue
print("\n7. WORK QUEUE")
conn = sqlite3.connect(TEST)
conn.execute("DELETE FROM pending_articles")
conn.commit()
conn.close()
db.add_pending("rollback-hash", "Rollback item", "https://q.com/rollback", None, "news")
conn = sqlite3.connect(TEST)
conn.execute(
    """CREATE TRIGGER fail_processed_insert BEFORE INSERT ON processed_items
       WHEN NEW.content_hash='rollback-hash'
       BEGIN SELECT RAISE(ABORT, 'forced completion failure'); END"""
)
conn.commit()
conn.close()
completion_failed = False
try:
    db.complete_pending(["rollback-hash"])
except sqlite3.IntegrityError:
    completion_failed = True
conn = sqlite3.connect(TEST)
conn.execute("DROP TRIGGER fail_processed_insert")
conn.commit()
conn.close()
check("failed completion keeps both queue and processed state unchanged",
      completion_failed
      and q("SELECT COUNT(*) c FROM pending_articles WHERE content_hash='rollback-hash'")[0]["c"] == 1
      and q("SELECT COUNT(*) c FROM processed_items WHERE content_hash='rollback-hash'")[0]["c"] == 0)
conn = sqlite3.connect(TEST)
conn.execute("DELETE FROM pending_articles")
conn.commit()
conn.close()
db.add_pending("h1", "Headline one", "https://q.com/1", None, "movement")
db.add_pending("h2", "Headline two", "https://q.com/2", None, "news", "mro")
db.add_pending("h1", "Headline one", "https://q.com/1", None, "movement")
db.add_pending("h3", "Headline one with a tracking URL", "https://q.com/1?utm_source=test", None,
               "movement")
check("duplicate hash not queued twice", len(db.get_pending(10)) == 2)
for _ in range(3):
    db.record_download_failure("h1", 3)
check("download-exhausted item remains queued for fallback",
      [r["content_hash"] for r in db.get_pending(10)] == ["h1", "h2"]
      and q("SELECT download_attempts FROM pending_articles WHERE content_hash='h1'")[0][0] == 3
      and q("SELECT download_state FROM pending_articles WHERE content_hash='h1'")[0][0] == "fallback")
check("download exhaustion does not mark the article completed",
      q("SELECT COUNT(*) c FROM processed_items WHERE content_hash='h1'")[0]["c"] == 0)
db.remove_pending(["h2"])
check("completed item removed",
      q("SELECT COUNT(*) c FROM pending_articles WHERE content_hash='h2'")[0]["c"] == 0
      and q("SELECT COUNT(*) c FROM pending_articles WHERE content_hash='h1'")[0]["c"] == 1)

print(f"\n{sum(results)}/{len(results)} checks passed.")
print("Your real", SRC, "was not modified; the temporary database is removed.")
TEST_DIR.cleanup()
