# ALIP Project Layout

## Application entrypoints

- `main.py` runs the legacy pipeline.
- `pipeline_v2.py` runs the Pass 1 / queue / Pass 2 CLI.
- `app.py` provides the Streamlit dashboard.
- `api.py` provides the FastAPI application.
- Root compatibility modules preserve the imports used by older scripts and
  the legacy entrypoint; implementation code lives under `alip/`.

## Implementation packages

- `alip/core/`: pipeline orchestration, triage, and shared workflow helpers.
- `alip/ai/`: Gemini client, extraction, prompts, and data models.
- `alip/database/`: SQLite persistence, deduplication helpers, and DB viewer.
- `sources/`: Google News, LinkedIn, and article fetching integrations.
- `exporters/`: audit, Sheets, and Slack exports.

Internal imports use the package layout. Root compatibility modules alias the
package modules (rather than copying their names), so existing imports and
module-level settings such as `db.DB_PATH` keep working.

## Runtime data and configuration

- `.env.example` documents variables; the actual `.env` remains at the root.
- The default database is the project-root `alip.db`.
- `ALIP_DB` overrides the database. Absolute paths are used directly;
  relative paths resolve from the project root.
- Generated CSVs are written to the project-root `exports/` directory.
- Database and export paths do not depend on the command's current directory.

## Offline stage checks

Run all stage checks from a temporary working directory with the project root
on `PYTHONPATH`. Do not pass a production database to Stage 1. The command in
[README.md](../README.md#tests) uses a temporary `ALIP_DB` and keeps generated
files out of the project.

`tests.test_article_fetch` and `tests.test_article_summary` are manual tools
that may access the network or Gemini.
