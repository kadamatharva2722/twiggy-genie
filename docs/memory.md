# Project Memory — Twiggy Genie

> **Maintenance rule (`W4`):** Update this file at the end of **every** phase (current phase, done, next action, decisions, open questions, known issues).

---

## 1. Product Summary
**Twiggy Genie** lets users order food across 6 Indian cities (120 restaurants, 3000 dishes, 40 eval intents) safely from any AI assistant over remote MCP (`/mcp`, Streamable HTTP, bearer token) or from Twiggy's own Genie web chat. Server-side code enforces all safety, diet, allergen (incl. fish name match), city, open-status, budget, confirmation, and prompt-injection rules.

---

## 2. Settled Decisions

| Date | Decision | Reason |
|---|---|---|
| 2026-12-22 | **React + Vite + JavaScript + Tailwind** (no TypeScript) | Lightweight, fast build, explicit user decision (`C3`). |
| 2026-12-22 | **FastAPI + Pydantic v2 + MongoDB Atlas (PyMongo async, NOT Motor)** | Modern native async driver, typed schemas, ACID transactions (`C2`, `C6`). |
| 2026-12-22 | **Official MCP Python SDK, Streamable HTTP at `/mcp`** | Spec-compliant compatibility with Claude Desktop, Cursor, MCP Inspector. |
| 2026-12-22 | **Own small agent loop (max 6 steps), Groq free plan only + model fallback** | Full control over 7-tool allowlist, yes-gate, SSE trace, zero cost, `429` resilience. |
| 2026-12-22 | **Single deployed service** | Serves SPA, `/api/*`, and `/mcp` from one URL; simpler cookies & deployment. |
| 2026-12-22 | **Diet hierarchy & tightening-only rule** | `jain` > `veg` > `eggetarian` > `nonveg`; request constraints never loosen profile (`S2`, `S3`). |
| 2026-12-22 | **Triple guardrail check (`add`, `preview`, `place`) + fail closed** | Stops stale/mutated dishes and unverifiable inputs (`S4`, `S8`). |
| 2026-12-22 | **Confirmation ID: user + cart hash, 5 min TTL, single use, atomic tx** | Prevents replay, stale-cart ordering, and race conditions (`S5`). |
| 2026-12-22 | **High-value gate strictly `> Rs 2000`** | Second yes in Genie; `confirm_high_value=true` over MCP without consuming id if missing (`S6`). |
| 2026-12-22 | **Genie LLM never receives `place_order`** | Only backend Python calls `place_order` after explicit affirmative (`Rule G1`–`G3`). |
| 2026-12-22 | **Never return restaurant `description` to any tool or model** | Neutralizes prompt injection in 8 poisoned restaurants (`U2`). |
| 2026-12-22 | **No tool changes address or profile** | Blocks prompt-injection profile/address hijacking (`U3`). |
| 2026-12-22 | **Budget rules, no fees/taxes, one restaurant/cart, city centre default** | Request budget = hard limit; profile budget = warning only; ETA = max prep + haversine @ 25 km/h. |
| 2026-12-22 | **Simulator timings & cancel rule** | `ACCEPTED` 30s, `PREPARING` 60s, `OUT_FOR_DELIVERY` 180s, `DELIVERED` 360s (`* SIM_SPEED`); cancel only in `PLACED`/`ACCEPTED`. `is_open=false` always blocks; `CHECK_OPENING_HOURS` default `false`. |
| 2026-12-22 | **Auth hardening** | Argon2id passwords, SHA-256 hashed random tokens, `user_id` only from token, cross-user returns `NOT_FOUND` (`A1`–`A5`). |
| 2026-12-22 | **Dataset IDs unchanged (`R001`.., `D0001`..); dish-name fish matching** | Preserves compatibility with evals and handles untagged fish allergy (`C5`, `S1`). |
| 2026-12-22 | **Group orders (`B3`) not planned** | Keeps single-owner cart/confirmation invariants simple and airtight. |
| 2026-12-22 | **`GET /api/health` omits `sim_speed`** | Public liveness endpoint should not leak runtime config; returns `{"status": "ok", "db": "not_configured"}` until Phase 1 DB wiring. |
| 2026-12-22 | **Dataset folder placed at `backend/data/` (with `.gitkeep`, not gitignored)** | User decision overriding `twiggy/data/` in `ARCHITECTURE.md` §3. |
| 2026-12-22 | **Phase 0 `backend/requirements.txt` contains only the 6 Phase 0 packages** | `fastapi==0.168.4`, `uvicorn[standard]==0.58.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.4`, `pytest==9.2.0`, `httpx==0.29.0`; `motor` absent (`C6`). |
| 2026-12-22 | **Local MongoDB single-node replica set (`rs0`, port 27018) for dev** | Supports ACID transactions locally (`isWritablePrimary: True`, `db=twiggy`); `MONGODB_URI` fully configurable for hosted Atlas/DB deploy. |
| 2026-12-22 | **2-day deadline scope** | Keep M1–M6, deploy, README, `ARCHITECTURE.md`; cut bonus (`B1`–`B3`), G2, G3, and extra visual polish. |
| 2026-12-22 | **Eval user contract & validation hardening** | Full profile (placeholder email, city centre `lat`/`lng`, default address, `diet`, `allergens`, optional `budget=500`), `password_hash=None` (no password login), case/space-insensitive canonicalization, unknown city/diet/allergen -> `422`, `extra="forbid"` rejects `user_id`/`is_eval`/`lat`/`lng`/`password_hash`, validation errors never echo secrets, `expires_at` always checked in code, rate-limit eval (≥ 60/min), login, and signup. |
| 2026-12-22 | **Phase 1 pinned packages added** | Added `pymongo==4.20.3`, `argon2-cffi==25.1.0`, `pytest-asyncio==1.5.0` (no `motor`). |

---

## 3. Hard Constraints
- No paid APIs or services (Groq free plan only).
- No Git/GitHub repo creation, commits, pushes, Atlas clusters, or cloud deploys without explicit user permission (`W6`).
- No TypeScript in frontend (`C3`).
- No Motor (`C6`).
- No Meta branding or logos in UI.
- Never hardcode eval answers or weaken tests (`T1`–`T2`).

---

## 4. Current Status
- **Current Phase:** Phase 1 (Data & Auth) Complete
- **Done:**
  - Updated planning docs (`ARCHITECTURE.md`, `prd.md`, `rules.md`, `phases.md` revised to 2-day plan, `memory.md`).
  - Installed & pinned `pymongo==4.20.3`, `argon2-cffi==25.1.0`, `pytest-asyncio==1.5.0` (`motor` absent).
  - Implemented `errors.py` (secret-free `422` validation handler), `db.py` (PyMongo `AsyncMongoClient`, `tz_aware=True`, `ensure_indexes`), updated `config.py` (canonical cities/diets/allergens + normalizers, `RATE_LIMIT_EVAL_PER_MIN=60`, `RATE_LIMIT_SIGNUP_PER_MIN=10`), `security.py` (Argon2id + SHA-256 tokens + cookies), `rate_limit.py`.
  - Updated `GET /api/health` to ping DB and return `{"status":"ok","db":"ok"}` (200) or `{"status":"degraded","db":"error"}` (503).
  - Built idempotent `backend/scripts/seed.py` (data from `backend/data/`, preserves `R001`.. / `D0001`.., computes city centres, creates indexes). Ran twice on `db=twiggy`: `restaurants=120, dishes=3000, cities=6` each time.
  - Built auth/profile/eval API: `signup`, `login`, `logout`, `me`, MCP token CRUD, `GET`/`PATCH /api/profile`, `POST /api/eval/token`.
  - Added `tests/conftest.py` (dedicated `TEST_DB_NAME` defaulting to `<MONGODB_DB_NAME>_test`; hard-aborts if equal to main DB) and `tests/test_phase1.py`.
  - Verified on live local `rs0`: `pytest -v` -> **`12 passed in 14.21s`** (including transaction commit/abort, seed idempotency, Argon2, expired token pre-TTL rejection, cross-user `NOT_FOUND`, eval token with/without budget & no password login, unknown field `422`, no secret echo, rate limits eval 60/min + login + signup).
  - Did NOT start Phase 2, frontend, Git repo, or cloud resources.
- **Next Action:** Wait for user approval to begin **Phase 2** (commerce API, guardrails, atomic confirmation, simulator).

---

## 5. Open Questions (Remaining)
1. **Fish allergy keyword list:** Confirm the proposed finfish keyword regex in `ARCHITECTURE.md` §9 (prawn/shrimp kept under `shellfish`).
2. **Hosted deployment target:** Which host/DB to use when we reach Phase 8 (e.g., Render/Railway + Atlas/hosted MongoDB replica set).
3. **Groq model names:** Primary & fallback model IDs enabled on your Groq free plan (for Phase 5 `.env`).
4. **Eval mode:** Confirm whether `eval/run_eval.py` drives the Genie agent loop, direct MCP via LLM, or both.
5. **`search_restaurants` default `open_only`:** Hide closed restaurants by default (`open_only=true`) or return flagged `is_open: false`?

---

## 6. Known Issues / Risks
- Workspace `d:\twiggy` currently contains only `docs/` — dataset files are not yet placed in the workspace.
- Groq free-plan rate limits (`429`) may slow down full 40-intent eval runs; mitigated by model fallback and JSONL resume support.
- Over external MCP directly, server proves `preview_order` happened within 5 min for the exact cart, not that a human pressed yes inside Claude Desktop/Cursor.
- In-memory rate limiter resets on server restart (acceptable for single deployed instance).
- **Resolved Phase 0 mismatches:** `ARCHITECTURE.md` updated to `backend/data/`, `GET /api/health` returning `{"status","db"}` only, `eval/` kept singular, `phases.md` revised to 2-day plan, local `rs0` MongoDB documented.
- **Minor pytest warning:** `pytest-asyncio` notes `asyncio_default_fixture_loop_scope` is unset (defaults to function scope cleanly; harmless).
- **Sandbox note:** On Windows, Python `asyncio` loopback self-pipe sockets hang inside the standard sandbox, so `pytest` and MongoDB/server probes run outside the sandbox.
