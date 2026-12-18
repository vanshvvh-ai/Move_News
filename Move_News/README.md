# Move News

Move News scans Google News RSS results, removes previously processed URLs,
downloads shortlisted articles, and uses the Scikit-learn prefilter to route
them before Gemini extraction. `movement` mode sends leadership-change
candidates to Gemini; `news` mode processes general aviation news.

## Setup

Use Python 3.10 or newer and a PostgreSQL database. From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `GEMINI_API_KEY` and `DATABASE_URL` in `.env`. The example URL targets a
local PostgreSQL database named `Scraper`; `DATABASE_SCHEMA` defaults to
`public`. The pipeline initializes its tables on startup.

## Run

```powershell
python main.py --mode movement
python main.py --mode news
```

When `--mode` is omitted, an interactive terminal prompts for a mode; a
non-interactive run defaults to `movement`. Use `--limit N` to cap candidates.
Database persistence is part of a normal run. No Slack, Sheets, or classifier
CSV export runs automatically; add `--export-classifier` to write a local
classifier-decision CSV under `exports/`.

## REST API

Install dependencies with `python -m pip install -r requirements.txt`, then
start the API from the repository root:

```powershell
python -m uvicorn alip.api.app:app --host 127.0.0.1 --port 8000
```

Set `FRONTEND_ORIGINS` to a comma-separated list of allowed browser origins.
Set `API_KEY` to require `X-API-Key` on API requests; if it is blank, the
placeholder authentication check is disabled. The API supports movement scans,
today's movements, movement summaries, and paginated movement history. Scan
creation only fetches/classifies/queues candidates; Gemini runs only after
`POST /api/scans/{scan_id}/extract` with `{"mode":"movements"}`.

The API persists scan state in `scan_runs` and ties queued rows to a scan in
`scan_run_pending`. It exposes configured regions at `GET /api/regions`;
`POST /api/scans` accepts an optional `{"regions":["US"]}` body (omitted,
empty, or `"all"` selects every configured region). A scan can be stopped with
`POST /api/scans/{scan_id}/stop`. Scan responses include selected `regions`,
`counts.skipped_old_articles`, and a durable `failed_extractions` list.

The RSS recency window remains six days. Downloaded pages are also checked
against their original publication date; `MAX_ARTICLE_AGE_DAYS` defaults to
30. If a valid, non-future date is found, it replaces the RSS date. Pages that
are not downloaded (including pre-score values below
`SCIKIT_PRE_SCRAPE_THRESHOLD`), blocked pages, and fallback-only rows cannot
be checked this way. Missing,
unparseable, or future dates are treated as unknown and are not rejected.
Stopped scans retain saved movements and remove their unfinished linked
pending rows without marking them processed, allowing rediscovery on a later
scan. Failed extraction records remain attached to their scan even if pending
rows are subsequently removed.

Run the backend mocked smoke checks with
`python -m unittest discover -v`.

The trained prefilter artifact is packaged at
`alip/model/artifacts/prefilter.joblib`. Local-only `tests/`, `exporters/`,
`experiments/`, generated exports, and credentials are excluded from Git.
