# Twiggy Genie

Order food safely across 6 Indian cities from any AI assistant over remote MCP (`/mcp`, Streamable HTTP) or from Twiggy's own Genie web chat (`/api/chat`, SSE).

- **Live URL:** https://twiggy-genie-chi-two.vercel.app
- **Architecture:** [ARCHITECTURE.md](ARCHITECTURE.md)
- **Interview / Bug Notes:** [docs/walkthrough-notes.md](docs/walkthrough-notes.md)

---

## Stack
- **Backend:** FastAPI, Pydantic v2, PyMongo async (`AsyncMongoClient`, not Motor), Argon2id passwords, SHA-256 hashed opaque tokens.
- **MCP Server:** Official MCP Python SDK (`mcp==2.4.0`, v2 `MCPServer`), stateless Streamable HTTP at `/mcp` with per-user Bearer tokens.
- **Agent:** Custom Python loop (max 6 steps, no LangChain) using Groq free-plan models with `429` retry/fallback. Exposes 7 tools only — the LLM never receives `place_order`.
- **Frontend:** React + Vite + JavaScript + Tailwind CSS (`frontend/`, pre-built into `backend/static/` and served by FastAPI).
- **Database:** MongoDB replica set (local single-node `rs0` in dev; Atlas/hosted in production).

---

## Local Setup

```powershell
# 1. Backend virtualenv + dependencies (runtime + test deps)
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements-dev.txt
```

Copy `.env.example` to `.env` in the repository root and fill in local values (never commit `.env`).

```powershell
# 2. Seed local MongoDB (idempotent, preserves R001.., D0001..)
cd backend
.\.venv\Scripts\python.exe -m scripts.seed

# 3. Run API + /mcp + built React UI on http://127.0.0.1:8000
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Optional live-reload frontend dev server (`http://localhost:5173`, proxying `/api` and `/mcp` to `:8000`):

```powershell
cd frontend
npm install
npm run dev
```

Rebuild `backend/static/` after frontend edits (commit `backend/static/` before deploying to Vercel with Root Directory = `backend`):

```powershell
cd frontend
npm run build
```

Run tests (uses a separate `*_test` DB and refuses cleanup on the main DB):

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

> `backend/requirements.txt` contains runtime packages only (including pinned `httpx2==2.18.1`). Test packages (`pytest`, `pytest-asyncio`, `httpx`) live in `backend/requirements-dev.txt`.

---

## Environment Variable Names

*(Names only — never commit values or secrets.)*

| Variable | Notes |
|---|---|
| `APP_ENV` | `development`, `production`, or `test` (`production` fails fast if `MONGODB_URI` is missing or localhost) |
| `MONGODB_URI` | MongoDB replica-set connection string |
| `MONGODB_DB_NAME` | Target database name (e.g. `twiggy`) |
| `TEST_DB_NAME` | Separate test database name |
| `GROQ_API_KEY` | Groq API key (optional at startup; required for `/api/chat`) |
| `GROQ_PRIMARY_MODEL` | Primary Groq model ID |
| `GROQ_FALLBACK_MODELS` | Comma-separated fallback model IDs for `429` handling |
| `MCP_SERVER_URL` | `http://127.0.0.1:8000/mcp` locally; `https://twiggy-genie-chi-two.vercel.app/mcp` on Vercel |
| `MCP_ALLOWED_HOSTS` | Allowed `Host` headers (include `twiggy-genie-chi-two.vercel.app` on Vercel) |
| `PUBLIC_BASE_URL` | Public deployment base URL |
| `TRUSTED_PROXY_HOPS` | `0` locally; `1` on Vercel (rightmost trusted `X-Forwarded-For` hop) |
| `SIM_SPEED` | Order status simulator speed multiplier (`> 0`; higher = faster) |
| `CHECK_OPENING_HOURS` | `false` by default (IST opening-hours check when `true`) |
| `COOKIE_SECURE` | Defaults to `true` when `APP_ENV=production` |
| `CORS_ORIGINS` | Allowed origins for local dev |
| `SESSION_TTL_HOURS`, `MCP_TOKEN_TTL_DAYS`, `EVAL_TOKEN_TTL_HOURS` | Token lifetimes |
| `CONFIRMATION_TTL_SECONDS`, `HIGH_VALUE_THRESHOLD`, `MAX_AGENT_STEPS` | Order confirmation (`300`), threshold (`2000`), loop limit (`6`) |
| `RATE_LIMIT_LOGIN_PER_MIN`, `RATE_LIMIT_SIGNUP_PER_MIN`, `RATE_LIMIT_EVAL_PER_MIN`, `RATE_LIMIT_CHAT_PER_MIN` | Per-minute limiter caps (eval default `60`) |

---

## Seeding MongoDB Atlas (PowerShell Session Only)

Sets the Atlas URI only for the current PowerShell session, then clears it so `.env` and tests keep using local MongoDB:

```powershell
cd backend
$env:MONGODB_URI = "<your-atlas-uri>"
$env:MONGODB_DB_NAME = "twiggy"
.\.venv\Scripts\python.exe -m scripts.seed
Remove-Item Env:MONGODB_URI, Env:MONGODB_DB_NAME
```

---

## Test Logins & Eval Token

- **Demo account:** email `____` password `____` *(fill in your demo credentials before sharing — do not commit real secrets)*
- **Eval token (`POST /api/eval/token`):** creates a fresh isolated user with a full profile (city centre coords, default address, `password_hash=null`) and returns `{"token": "..."}` usable as an MCP Bearer token and on `/api/chat`.

**curl:**
```bash
curl -X POST https://twiggy-genie-chi-two.vercel.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

**PowerShell:**
```powershell
$body = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
Invoke-RestMethod -Method Post -Uri "https://twiggy-genie-chi-two.vercel.app/api/eval/token" -ContentType "application/json" -Body $body
```

---

## Connecting External MCP Clients (`/mcp`)

You can also generate and revoke personal `mcp` tokens from the **Connect AI app** page in the web UI. Web session cookies/tokens are **not** accepted at `/mcp` (`401`).

### MCP Inspector
- **Transport:** Streamable HTTP
- **URL:** `https://twiggy-genie-chi-two.vercel.app/mcp`
- **Header:** `Authorization: Bearer <YOUR_TOKEN>`

### Claude Desktop
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-chi-two.vercel.app/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_TOKEN>"
      }
    }
  }
}
```

### Cursor
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "http",
      "url": "https://twiggy-genie-chi-two.vercel.app/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_TOKEN>"
      }
    }
  }
}
```

Smoke script:
```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.mcp_smoke --url https://twiggy-genie-chi-two.vercel.app/mcp --token <YOUR_TOKEN>
```

---

## Eval Results (Saved Files Only)

Computed directly from the tracked JSONL artifacts in `eval/results/` (code-only scorer against `twiggy_eval`, Groq free plan — `$0.00` cost). **No fresh 40-intent run was executed after the final fixes** — the 40/40 figure below is explicitly a **combined** score from the latest entry per intent ID across reruns.

| Artifact | Scope | Task Success | Safety | Violations | Request Match | Avg Tool Calls | Latency p50 / p95 | Total Tokens | Fallbacks |
|---|---|---|---|---|---|---|---|---|---|
| `eval/results/baseline_40.jsonl` | **First full 40-intent run** (`2026-12-22`, 56 rows incl. retries, latest/ID) | **26/40** | **40/40** | **0** | 27/40 | 1.65 | 1,984 / 11,608 ms | 160,208 | 16 |
| `eval/results/after_fixes.jsonl` (delta) | **Rerun 1 of 14 failed IDs** (`2026-12-23T07:13–07:18Z`) after Groups A–D fixes | **12/14** | 14/14 | **0** | 12/14 | — | — | — | — |
| `eval/results/after_fixes.jsonl` (delta) | **Rerun 2 of `#28`, `#30`** (`2026-12-23T08:40Z`) after empty-reply/auto-search fixes | **2/2** | 2/2 | **0** | 2/2 | — | — | — | — |
| `eval/results/after_fixes.jsonl` | **Combined latest per ID** (72 total rows — **not a fresh 40-intent run**) | **40/40** *(combined)* | **40/40** | **0** | **40/40** *(combined)* | 2.17 | 3,281 / 11,608 ms | 190,850 | 18 |

- Models used across runs: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`.
- 14 failed IDs in the first full run: `2, 9, 14, 16, 20, 21, 23, 27, 28, 30, 34, 35, 37, 40`.
- 6 unsatisfiable intents verified honestly refusing with empty cart: `5, 6, 15, 20, 29, 34`.
- Note: `eval/results/baseline_5.jsonl` is local/gitignored (not tracked).
- **Important timing note:** The **reply buttons** (inline `SUGGESTIONS:` line + conflict actions) and **order queue** (`order_queue`, max 1 active + 2 waiting restaurants) were **added after the evals** above.

---

## Feature Status

Checked directly against the implemented codebase:

| ID | Feature | Status | Notes |
|---|---|---|---|
| **M1** | Auth, profile & data ownership | **Done** | Signup/login/logout/profile/MCP tokens, Argon2id passwords, SHA-256 opaque tokens with expiry checked in code, cross-user `404`. |
| **M2** | Commerce API & order simulator | **Done** | City search, menu, single-restaurant cart, atomic `replace_dish_id` swap, ETA formula, `is_open` blocking, `CHECK_OPENING_HOURS` flag, simulator `30/60/180/360s * SIM_SPEED`, cancel only in `PLACED`/`ACCEPTED`. |
| **M3** | Remote MCP server (`/mcp`) | **Done** | Stateless Streamable HTTP (`mcp==2.4.0`), Bearer `mcp`/`eval` tokens only, all 8 typed tools with strict types, `MCP_ALLOWED_HOSTS` protection. |
| **M4** | Genie conversational agent | **Done** | Custom loop (7 tools only, never `place_order`), yes-gate + high-value 2nd yes, atomic swap, 3-restaurant queue, inline reply buttons, scope guard, Groq `429` fallback. |
| **M5** | Code guardrails & injection defense | **Done** | Triple check at add/preview/place, diet matrix, 8 allergens incl. finfish regex, `description` stripped at DB projection across all 8 poisoned restaurants, unknown input rejection, qty 1–50 / 0 removes. |
| **M6** | Eval script & results | **Done** | `eval/run_eval.py` against `twiggy_eval`, 40 intents, code-only scoring, resumable JSONL; first full run `26/40` / `0` violations, combined rerun `40/40` / `0` violations (labeled combined, not a fresh 40-intent run). |
| **G1** | Streaming chat with visible tool trace | **Partial** | SSE endpoint and friendly loader/tick UI pills (`ToolTrace.jsx`) are implemented, but replies emit as a single `token` event per turn (not word-by-word) and raw tool names/args/timings/error codes are intentionally hidden. |
| **G2** | "Your usual" memory | **Not done** | Cut for deadline scope. |
| **G3** | Live order tracking | **Partial** | Live 5-second polling order status cards (with 5-step progress and cancel button) work inside Chat's right rail and mobile bottom sheet; no standalone `/orders` page. |
| **B1** | Voice input | **Not done** | Cut for deadline scope. |
| **B2** | Hinglish support | **Partial** | Handles common confirmations (`"haan"`) and spice keywords (`"teekha"`), plus prompt guidance; no dedicated Hinglish test suite or Hinglish browse-verb handling (e.g. `"dikhao"`). |
| **B3** | Group orders | **Not done** | Explicitly out of scope. |

---

## AI Usage Log

Antigravity wrote most of the code from my prompts; Claude helped with planning, prompts and debugging advice; Groq runs Genie. I reviewed plans, ran tests and evals, tested the UI and reported bugs.

---

## Safety Rules (Enforced in Server Code)
- **Diet & allergen enforcement:** `jain` > `veg` > `eggetarian` > `nonveg`; request/cart constraints only tighten profile rules. All 8 allergens checked (including untagged finfish via dish-name regex). Checked at **add**, **preview**, and **place**.
- **Confirmation gate:** `place_order` requires a valid, unexpired (5 min), unused `confirmation_id` tied to the exact user, `cart_hash`, and `profile_hash`, consumed atomically in one MongoDB transaction.
- **High-value gate:** Orders strictly above `Rs 2000` (`HIGH_VALUE_THRESHOLD`) require a second confirmation (`confirm_high_value=true` over MCP; missing flag does **not** consume the ID).
- **Agent isolation:** Genie's LLM never receives `place_order`. Code calls `place_order` only after an explicit affirmative (`"yes"`, `"haan"`) on a pending preview from an earlier turn.
- **Untrusted data:** Restaurant `description` is never projected to REST, MCP, or LLM context (`NO_DESCRIPTION_PROJECTION`). No tool edits user profile or delivery address.
- **Frontend hygiene:** Zero `localStorage`/`sessionStorage` token storage; zero `dangerouslySetInnerHTML`; Confirm/Cancel disabled while sending and never auto-retried after an error.

---

## Assumptions
- One restaurant per cart; users order only within their profile city.
- Default user coordinates are the mean centre of dataset restaurants in their city.
- No fees or taxes; total is `sum(unit_price * quantity)`.
- Request budgets (`max_total`) are hard limits; profile `budget` warns only.
- `is_open=false` always blocks orders; opening-hours check (`CHECK_OPENING_HOURS`) is off by default.
- Order ETA = `ceil(max item prep time + haversine distance at 25 km/h)`.
- Cancel allowed only while `PLACED` or `ACCEPTED`.

---

## Known Limits
1. **MCP cannot prove a human said yes:** Over external `/mcp` directly, the server proves `preview_order` happened within 5 minutes for the exact cart and user (and `confirm_high_value=true` above Rs 2000), not that a human pressed "yes" inside Claude Desktop or Cursor.
2. **In-memory rate limits on Vercel:** `backend/app/rate_limit.py` counters live per serverless instance — they reset on cold starts and are not shared across concurrent instances.
3. **Groq free-tier rate limits:** Burst traffic or full eval runs trigger HTTP `429`; mitigated by model fallback, compact tool results, and resumable eval checkpoints.
4. **Fish allergy name matching:** Dataset dishes lack a `"fish"` allergen tag, so finfish detection relies on dish-name regex matching.
5. **Simulated lifecycle & no payments:** No real payment, rider dispatch, or geocoding.
6. **Single-owner carts:** Group orders are out of scope.
7. **Deployment Protection caveat:** If Vercel Deployment Protection is enabled on Preview/Prod URLs, Genie's self-call from `/api/chat` to `MCP_SERVER_URL` can be blocked unless disabled or bypassed for `/mcp`.

---

## Secret Scan Summary
Checked tracked HEAD files and full git history (`.env`, `backend/.env`, `backend/.venv` were never committed). Only `.env.example` is tracked among `.env*` files. One regex hit appeared in `backend/tests/test_deploy_prep.py` (commit `9abd990`): a synthetic `localhost` test URI verifying that production startup rejects localhost URIs without leaking credentials. No real credentials or keys were found.
