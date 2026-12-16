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

The trained prefilter artifact is packaged at
`alip/model/artifacts/prefilter.joblib`. Local-only `tests/`, `exporters/`,
`experiments/`, generated exports, and credentials are excluded from Git.
