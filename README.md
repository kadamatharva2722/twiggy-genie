# Twiggy Genie

Order food safely across 6 Indian cities from any AI assistant over remote MCP (`/mcp`, Streamable HTTP) or from Twiggy's Genie web chat (`/api/chat`, SSE).

## Stack
- **Backend:** FastAPI, Pydantic v2, PyMongo async (`AsyncMongoClient`, not Motor), Argon2id passwords, SHA-256 hashed opaque tokens.
- **MCP Server:** Official MCP Python SDK (`mcp==2.4.0`, v2 `MCPServer`), stateless Streamable HTTP at `/mcp` with per-user Bearer tokens.
- **Agent:** Custom Python loop (max 6 steps, no LangChain) using Groq free-plan models with `429` retry/fallback. Exposes 7 tools only — the LLM never receives `place_order`.
- **Database:** MongoDB replica set (local `rs0` for dev, Atlas/hosted for production).
- **Frontend:** React + Vite + JavaScript + Tailwind CSS (`frontend/`, built into `backend/static/` and served by FastAPI).

## Local Development Setup

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements-dev.txt   # includes runtime deps + pytest/pytest-asyncio/httpx
```

Copy `.env.example` to `.env` in the repository root and fill in your local values (never commit `.env`).

Seed local MongoDB (idempotent, preserves dataset IDs `R001`.. and `D0001`..):

```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.seed
```

Run the API + `/mcp` + built UI server:

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend local dev (optional, with live reload and `/api` + `/mcp` proxy to `127.0.0.1:8000`):

```powershell
cd frontend
npm install
npm run dev
```

Build the frontend into `backend/static/` (served from the same FastAPI/Vercel project with Root Directory = `backend`):

```powershell
cd frontend
npm run build
```

Then open `http://127.0.0.1:8000` (single-server mode) or `http://localhost:5173` (Vite dev mode).

Run the test suite (uses a separate `*_test` database and refuses cleanup on the main DB):

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

> **Runtime vs dev dependencies:** `backend/requirements.txt` contains runtime packages only (including pinned `httpx2==2.18.1`, used by `app/agent/mcp_client.py`). Test packages (`pytest`, `pytest-asyncio`, `httpx`) live in `backend/requirements-dev.txt`.

## Deploying the Backend to Vercel

Set **Root Directory** to `backend` in your Vercel project settings.

- **Entrypoint:** `app.main:app` (configured in `backend/pyproject.toml` via `[tool.vercel] entrypoint = "app.main:app"`).
- **Python version:** `>=3.12` (Vercel supports Python 3.12 default, 3.13, 3.14, 3.15; local dev is 3.11, and all runtime dependencies support 3.12+).
- **Bundle exclusions:** `backend/vercel.json` excludes `tests/**`, `data/**`, `scripts/**`, and `.pytest_cache/**` via `excludeFiles` (`backend/app/` never reads `backend/data/` at runtime).
- **MCP & lifespan:** `/mcp` runs with `stateless_http=True`, and FastAPI's `lifespan` starts `mcp_server.session_manager.run()` once per cold-started instance. Keep teardown lightweight (Vercel enforces a 500 ms shutdown window on `SIGTERM`).

### Required Environment Variables on Vercel

| Variable | Value / Notes |
|---|---|
| `APP_ENV` | `production` (fails fast at startup if `MONGODB_URI` is missing or points to localhost) |
| `MONGODB_URI` | Your hosted MongoDB replica-set / Atlas connection string |
| `MONGODB_DB_NAME` | Target database name (e.g. `twiggy`) |
| `GROQ_API_KEY` | Optional at startup; required for `/api/chat` |
| `GROQ_PRIMARY_MODEL` | Primary Groq model ID |
| `GROQ_FALLBACK_MODELS` | Comma-separated fallback model IDs for `429` handling |
| `MCP_SERVER_URL` | Public HTTPS URL: `https://<your-project>.vercel.app/mcp` (there is no `127.0.0.1:8000` on Vercel) |
| `MCP_ALLOWED_HOSTS` | `<your-project>.vercel.app` (auto-expands to allow bare host and `host:*`) |
| `PUBLIC_BASE_URL` | `https://<your-project>.vercel.app` |
| `TRUSTED_PROXY_HOPS` | `1` (Vercel overwrites `X-Forwarded-For` with the client IP; `parts[-1]` picks the rightmost trusted hop) |
| `SIM_SPEED` | `1.0` (must be `> 0`; higher = faster simulated order statuses) |

### Important Serverless Notes
- **In-memory rate limiting:** `backend/app/rate_limit.py` is **per instance** — counters reset on cold starts and are not shared across concurrent Vercel instances. Use a shared store (e.g. Redis/Upstash) for global enforcement.
- **Deployment Protection & `/mcp`:** If Vercel Deployment Protection is enabled on Preview or Production URLs, Genie's outbound self-call from `/api/chat` to `MCP_SERVER_URL` can be blocked unless protection is disabled or bypassed for `/mcp`.
- **Docker:** `Dockerfile` and `.dockerignore` are kept for optional container-based deployments (`Dockerfile` installs runtime-only `backend/requirements.txt` and copies `backend/static/`).
- **Frontend SPA serving:** `backend/app/main.py` mounts `backend/static/assets` and serves `backend/static/index.html` only for non-reserved routes; `/api/*`, `/mcp`, `/docs`, `/redoc`, `/openapi.json`, and missing asset files still return proper responses / JSON `404`. `backend/static/` is not gitignored and is excluded from `vercel.json`'s `excludeFiles`.

## Seeding MongoDB Atlas from PowerShell

Set the Atlas URI only for the current PowerShell session, seed, then clear it so `.env` and tests keep using local MongoDB:

```powershell
cd backend
$env:MONGODB_URI = "<your-atlas-uri>"
$env:MONGODB_DB_NAME = "twiggy"
.\.venv\Scripts\python.exe -m scripts.seed
Remove-Item Env:MONGODB_URI, Env:MONGODB_DB_NAME
```

## Testing `/mcp`
- Use MCP Inspector (Streamable HTTP) with URL `https://<your-project>.vercel.app/mcp` and header `Authorization: Bearer <token>` (token must be kind `mcp` or `eval`; web session cookies/tokens are rejected with `401`).
- Or run the smoke script locally against any deployed URL:

```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.mcp_smoke --url https://<your-project>.vercel.app/mcp --token <token>
```

## Documentation
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — system design, data model, MCP schemas, guardrails, deployment
- [prd.md](docs/prd.md) — product requirements and eval token contract
- [rules.md](docs/rules.md) — non-negotiable safety, auth, agent, and workflow rules
- [walkthrough-notes.md](docs/walkthrough-notes.md) — real bugs and fixes discovered during testing
- [memory.md](docs/memory.md) — current phase and settled decisions
