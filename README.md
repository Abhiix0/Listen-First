# MARGARET — Care Training Simulation

A five-screen browser simulation for care-worker training. The learner talks
with Margaret, a fictional 82-year-old care-home resident with mild memory
difficulties who is reluctant to shower. Success is measured by communication,
consent and dignity — never by whether Margaret agrees to shower.

See `docs/technical-blueprint.md` for architecture and
`docs/phase-roadmap.md` for the build plan.

## Repository layout

```
backend/   FastAPI application (Python, uv-managed)
frontend/  Vite + React + TypeScript shell
docs/      Blueprint, API contract, character policy, roadmap
```

## Prerequisites

- Python 3.11+ (project is pinned to CPython 3.13 in `backend/.python-version`)
- [uv](https://docs.astral.sh/uv/) 0.11+
- Node.js 20+ and npm 11+

No API key is required for the foundation test suite; all tests run offline
against an injected fake AI adapter.

## Backend

```powershell
cd backend
uv sync --group dev      # install runtime + dev dependencies (creates .venv)
uv run pytest            # run the test suite (49 tests)
```

Run the API server locally:

```powershell
cd backend
uv run uvicorn app.main:app --port 8000
# health check: http://127.0.0.1:8000/api/v1/health
# interactive docs: http://127.0.0.1:8000/docs
```

Environment configuration lives in `backend/.env` (copy from
`backend/.env.example`). `GEMINI_API_KEY` is optional in the current phase;
the application runs with the fake AI adapter when it is absent.

## Frontend

```powershell
cd frontend
npm install
npm run build     # tsc --noEmit && vite build
npm run test      # vitest run
npm run dev       # dev server on http://localhost:5173 (proxies /api to :8000)
```

## Dependency note: `httpx2`

The resolved dependency tree installs `httpx2` (the current maintained fork of
`httpx`, pulled in transitively by `google-genai`) rather than the legacy
`httpx` package. `httpx2` exposes the identical API under the module name
`httpx2` and provides `alias_httpx()` to register the `httpx` module name.
`backend/tests/conftest.py` calls `alias_httpx()` before any other import so
that standard `import httpx` code continues to work unchanged.

## Single-worker caveat

The backend stores all sessions in process memory with one Uvicorn worker.
Restarting the process discards every session. A persistent store is
explicitly out of scope for this prototype; see
`docs/technical-blueprint.md` §13.
