"""
test_article_fetch.py
---------------------
Test only: can we download real article pages and extract their text?
Does NOT touch the database or Gemini. Run from the project folder:

    python -m tests.test_article_fetch
    python -m tests.test_article_fetch -n 30 --preview
    python -m tests.test_article_fetch --csv exports/sheet_2026-10-23_103026.csv
"""
import argparse
import csv
import glob
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import requests
import trafilatura

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}
MIN_GOOD_CHARS = 500   # below this we treat the extracted text as "thin"
EXPORT_DIR = Path(__file__).resolve().parents[1] / "exports"


def latest_csv():
    files = sorted(glob.glob(str(EXPORT_DIR / "sheet_*.csv")))
    return files[-1] if files else None


def load_rows(path):
    rows, seen = [], set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            url = (r.get("url") or "").strip()
            if url.startswith("http") and url not in seen:
                seen.add(url)
                rows.append(r)
    return rows


def check(row):
    url = row["url"].strip()
    out = {
        "url": url,
        "domain": urlparse(url).netloc.replace("www.", ""),
        "headline": (row.get("headline_or_post_text") or "")[:60],
        "name": (row.get("extracted_name") or "").strip(),
        "http": "-", "result": "", "chars": 0,
        "name_in_text": "", "preview": "", "secs": 0.0,
    }
    t0 = time.time()
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        out["http"] = resp.status_code
        if resp.status_code in (401, 403, 429):
            out["result"] = "BLOCKED"
        elif resp.status_code >= 400:
            out["result"] = "HTTP_ERROR"
        else:
            text = trafilatura.extract(
                resp.text, include_comments=False, include_tables=False
            ) or ""
            out["chars"] = len(text)
            out["preview"] = " ".join(text.split())[:160]
            if not text:
                out["result"] = "EMPTY"
            elif len(text) < MIN_GOOD_CHARS:
                out["result"] = "THIN"
            else:
                out["result"] = "OK"
            # does the article actually mention the person Gemini extracted?
            if out["name"] and text:
                surname = out["name"].split()[-1].lower()
                out["name_in_text"] = "yes" if surname in text.lower() else "no"
    except requests.RequestException as e:
        out["result"] = "ERROR"
        out["preview"] = type(e).__name__
    out["secs"] = round(time.time() - t0, 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="audit CSV to read URLs from (default: newest in exports/)")
    ap.add_argument("-n", type=int, default=20, help="how many URLs to test")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--preview", action="store_true", help="show first 160 chars of text")
    args = ap.parse_args()

    path = args.csv or latest_csv()
    if not path:
        print("No CSV found. Put one in exports/ or pass --csv <path>.")
        return
    rows = load_rows(path)
    if not rows:
        print(f"No usable URLs in {path}")
        return

    random.seed(1)
    sample = random.sample(rows, min(args.n, len(rows)))
    print(f"CSV: {path}")
    print(f"Testing {len(sample)} of {len(rows)} unique URLs...\n")

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        results = list(ex.map(check, sample))

    print(f"{'RESULT':<11}{'HTTP':<6}{'CHARS':>6} {'SECS':>5}  {'DOMAIN':<26} HEADLINE")
    print("-" * 110)
    for r in results:
        print(f"{r['result']:<11}{str(r['http']):<6}{r['chars']:>6} {r['secs']:>5}  "
              f"{r['domain'][:25]:<26} {r['headline']}")
        if args.preview and r["preview"]:
            print(f"{'':<11}-> {r['preview']}")

    total = len(results)
    counts = {}
    for r in results:
        counts[r["result"]] = counts.get(r["result"], 0) + 1
    print("\n===== SUMMARY =====")
    for k in ("OK", "THIN", "EMPTY", "BLOCKED", "HTTP_ERROR", "ERROR"):
        if k in counts:
            print(f"{k:<11}{counts[k]:>3}  ({counts[k] / total:.0%})")

    ok_named = [r for r in results if r["result"] == "OK" and r["name_in_text"]]
    if ok_named:
        hit = sum(1 for r in ok_named if r["name_in_text"] == "yes")
        print(f"\nOf {len(ok_named)} usable articles with an extracted name, "
              f"the surname appears in the text for {hit}.")

    bad = sorted({r["domain"] for r in results if r["result"] != "OK"})
    if bad:
        print("\nDomains that did NOT give good text:")
        print("  " + ", ".join(bad))


if __name__ == "__main__":
    main()