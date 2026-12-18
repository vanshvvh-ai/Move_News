# ALIP Project Layout

## Production flow

- `main.py` selects `news` or `movement` mode and runs the Scikit-routed pipeline.
- `alip/core/pipeline_v2.py` orchestrates RSS collection, article download,
  Scikit classification, Gemini extraction, queueing, and persistence.
- `python -m alip.core.pipeline_v2 --reevaluate-pending` backs up the database,
  re-scores unresolved leadership classifications, and retains only candidates
  meeting the Stage-1 threshold for movement processing.

## Implementation packages

- `alip/core/`: pipeline orchestration and workflow helpers.
- `alip/api/`: FastAPI endpoints and request/response schemas for the separate frontend.
- `alip/ai/`: Gemini client, extraction, prompts, and data models.
- `alip/model/`: production Scikit-learn inference, feature transforms, and model artifact.
- `alip/database/`: PostgreSQL persistence, deduplication helpers, and DB viewer.
- `sources/`: Google News RSS and article fetching integrations.

## Runtime data and configuration

- `.env.example` documents variables; the actual `.env` remains at the root.
- `DATABASE_URL` selects the PostgreSQL database; the local `.env` should point
  to the `Scraper` database.
- `DATABASE_SCHEMA` selects the PostgreSQL schema and defaults to `public`.
- `FRONTEND_ORIGINS` is a comma-separated CORS allowlist for the API.
- `API_KEY`, when set, enables the `X-API-Key` placeholder check.
- Classifier CSV output is opt-in with `--export-classifier`; normal scans do
  not run the internal Slack or Sheets exporters.
- `SCIKIT_PRE_SCRAPE_THRESHOLD` configures the Stage-1 download gate (default
  `0.25`). Pending article snippets are stored for later re-evaluation.

## Local-only resources

`tests/`, `exporters/`, `experiments/`, generated exports, local database files,
logs, and credentials are ignored by Git and remain local to the developer.
There is no dashboard, API server, scheduler, or deployment configuration in
this repository; any such services are external to this project.
