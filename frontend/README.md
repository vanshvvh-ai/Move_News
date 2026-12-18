# Move News frontend

Separate React + Vite + TypeScript frontend for the FastAPI service in the
sibling `Move_News` folder. This app uses Tailwind CSS and shadcn-style
accessible primitives (Radix Dialog, table, pagination, badges, skeletons and
Sonner notifications).

## Setup and run

From `Scraper/frontend`:

```powershell
Copy-Item .env.example .env
npm install
npm run gen:types
npm run dev
```

Set `VITE_API_URL` and, when the backend requires it, `VITE_API_KEY` in `.env`.
The development server is available at `http://localhost:5173`.

The browser exposes every `VITE_*` value to users. Treat `VITE_API_KEY` as
visible client configuration, not a secret; use it only for local/internal
development. Do not put a privileged production credential in this frontend.

The backend's `Move_News/.env` must allow the Vite origin:

```dotenv
FRONTEND_ORIGINS=http://localhost:5173
```

Configure that value in the backend environment yourself; this frontend does
not modify backend files. For backend setup, install its dependencies and run
the API from `Scraper/Move_News`:

```powershell
python -m uvicorn alip.api.app:app --host 127.0.0.1 --port 8000
```

`npm run gen:types` pulls the OpenAPI schemas from
`http://127.0.0.1:8000/openapi.json` into `src/api/types.ts`. If the API is
offline during initial setup, the checked-in types are hand-written against
`Move_News/alip/api/schemas.py` and include a regeneration TODO.

## Recreate the project scaffold

These are the initial scaffold/install commands; they are not needed for a
normal run:

```powershell
cd ..
npm create vite@latest frontend -- --template react-ts
cd frontend
npm install
npm install @tanstack/react-query @tanstack/react-table @radix-ui/react-dialog class-variance-authority clsx date-fns date-fns-tz lucide-react sonner tailwind-merge
npm install -D tailwindcss postcss autoprefixer openapi-typescript
npx tailwindcss init -p
npx shadcn@latest init
npx shadcn@latest add button input badge dialog table skeleton pagination sonner
```

This project includes locally-owned shadcn-style UI primitives in
`src/components/ui`; the CLI commands above are only an alternative when
recreating a fresh scaffold.

## Product flow

- Start a headline scan and monitor its status and counts.
- Once the scan is fetched, choose movement extraction.
- Review movements by discovery date, open the summary/source dialog, or use
  paginated history with date, company, and text filters.
- Date-only and timestamp values display in Asia/Kolkata; unparseable text
  dates remain unchanged.
