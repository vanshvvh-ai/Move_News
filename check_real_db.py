"""
check_real_db.py  -  READ ONLY.
Looks for leftovers of test data inside your real database, and prints its size.
It opens the file in read-only mode, so it cannot change anything.

    python check_real_db.py            (checks alip.db in this folder)
    python check_real_db.py path\\to\\other.db
"""
import sqlite3
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "alip.db"
c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)

FAKE_HOSTS = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "x", "y", "z", "et", "hd", "ain", "s",
              "bl", "etv", "ec", "aw", "acn", "mint", "tr", "q", "n", "site-a", "site-b"]
FAKE_URL_LIKES = [f"https://{h}.com/%" for h in FAKE_HOSTS] + ["%news.test%", "%pub.test%"]
FAKE_NAMES = ["Zed Sharma", "Sharma Zed", "Hartwell", "Jonas Hartwell", "Mira Patel", "Leo Grant", "Pat Quinn",
              "Jane Roe", "Aaron Colt", "Top Mover", "Mid Mover", "Solo High", "Solo Low", "Ann Lee", "Bo Chen",
              "Cy Day", "Eve Fox", "Gus Hall", "Hal Ivy", "Real Person", "Person Real"]
FAKE_COMPANIES = ["Air Test", "Beta Air", "Zeta Air", "Air One", "Air Two", "Air Three", "Air Four", "Real Air"]


def rows(sql, *args):
    return c.execute(sql, args).fetchall()


def url_clause(col):
    return " OR ".join(f"{col} LIKE ?" for _ in FAKE_URL_LIKES)


print(f"Database: {path}")
try:
    print("schema version:", rows("PRAGMA user_version")[0][0])
except sqlite3.Error as e:
    print("cannot read:", e)
    sys.exit(1)
for t in ("moves", "move_sources", "news", "news_sources", "processed_items", "pending_articles"):
    try:
        print(f"  {t:<17}{rows(f'SELECT COUNT(*) FROM {t}')[0][0]}")
    except sqlite3.Error:
        print(f"  {t:<17}(table not there)")

print("\nLEFTOVERS OF TEST DATA (should all be 0):")
total = 0
checks = [
    ("moves", f"SELECT id, executive_name, company, source_url FROM moves WHERE executive_name IN ({','.join('?'*len(FAKE_NAMES))}) "
              f"OR company IN ({','.join('?'*len(FAKE_COMPANIES))}) OR {url_clause('source_url')}",
     FAKE_NAMES + FAKE_COMPANIES + FAKE_URL_LIKES),
    ("move_sources", f"SELECT id, move_id, source_url FROM move_sources WHERE {url_clause('source_url')}", FAKE_URL_LIKES),
    ("news", f"SELECT id, title, source_url FROM news WHERE {url_clause('source_url')}", FAKE_URL_LIKES),
    ("pending_articles", f"SELECT content_hash, headline, url FROM pending_articles WHERE content_hash IN ('h1','h2') "
                         f"OR {url_clause('url')}", FAKE_URL_LIKES),
]
for table, sql, params in checks:
    try:
        found = rows(sql, *params)
    except sqlite3.Error:
        continue
    total += len(found)
    print(f"  {table:<17}{len(found)}")
    for r in found[:5]:
        print("      ", r)
print("\n" + ("CLEAN: no test data found." if total == 0 else
              f"FOUND {total} suspicious row(s): some test is writing into this database."))