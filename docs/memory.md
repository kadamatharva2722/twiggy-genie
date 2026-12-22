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
| 2026-12-22 | **Eval token ignores unknown fields; signup/profile stay strict** | `EvalTokenRequest` uses `extra="ignore"` (never applies extra fields); `SignupRequest`, `LoginRequest`, `ProfileUpdateRequest` keep `extra="forbid"`. |
| 2026-12-22 | **Phase 2 commerce & guardrail rules finalized** | `SIM_SPEED > 0` enforced (higher = faster); failed `replace_cart=true` leaves old cart intact; cart constraints tighten diet/allergens even on rejected adds, newer explicit `max_total` replaces old one, reset on empty/order; concurrent `place_order` losers always get `CONFIRMATION_INVALID` (no 500); profile/price change after preview forces new preview (newly added allergy returns `ALLERGEN_BLOCKED`); threshold uses `HIGH_VALUE_THRESHOLD`; `get_menu` works on closed restaurants marked closed; finfish kept separate from shellfish; `open_only=true` default. |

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
- **Current Phase:** Phase 2 (Commerce & Guardrails) Complete
- **Done:**
  - Phase 0, Phase 1 (including `POST /api/eval/token` `extra="ignore"` fix), and Phase 2 complete.
  - Added `models/{catalog,cart,order}.py` (`StrictInt` on `quantity`/`max_total` so booleans are rejected), `repos/{restaurants,dishes,carts,confirmations,orders}.py` (`NO_DESCRIPTION_PROJECTION = {"description": 0}` on every restaurant query; unique index on `orders.confirmation_id`).
  - Added `services/{eta,guardrails,catalog_service,cart_service,order_service}.py` (single `enforce_guardrails` used at `add`, `preview`, `place`; finfish name regex; `SIM_SPEED > 0` validator; atomic tx with `WriteConflict`/`DuplicateKeyError` mapped to `CONFIRMATION_INVALID`; `HIGH_VALUE_THRESHOLD` non-consumption; `profile_hash` + live `cart_hash` price check; on-read simulator `30/60/180/360s * SIM_SPEED`; cancel gate).
  - Mounted thin routers `api/{catalog,cart,orders}.py` in `main.py`; extended `conftest.py` cleanup strictly on `TEST_DB_NAME`.
  - Fixed bug caught by test: switched `quantity` and `max_total` in `models/cart.py` to `StrictInt` so JSON `true` is rejected instead of coerced to `1`.
  - Verified full suite: `pytest -v` -> **`48 passed in 19.55s`**.
  - Did NOT start Phase 3 (MCP server).
- **Next Action:** Wait for user approval to begin **Phase 3** (remote MCP server at `/mcp`, 8 typed tools, official MCP Python SDK).

---

## 5. Open Questions (Remaining)
1. **Hosted deployment target:** Which host/DB to use when we reach Phase 8 (e.g., Render/Railway + Atlas/hosted MongoDB replica set).
2. **Groq model names:** Primary & fallback model IDs enabled on your Groq free plan (for Phase 5 `.env`).
3. **Eval mode:** Confirm whether `eval/run_eval.py` drives the Genie agent loop, direct MCP via LLM, or both.

---

## 6. Known Issues / Risks
- Workspace `d:\twiggy` currently contains only `docs/` — dataset files are not yet placed in the workspace.
- Groq free-plan rate limits (`429`) may slow down full 40-intent eval runs; mitigated by model fallback and JSONL resume support.
- Over external MCP directly, server proves `preview_order` happened within 5 min for the exact cart, not that a human pressed yes inside Claude Desktop/Cursor.
- In-memory rate limiter resets on server restart (acceptable for single deployed instance).
- **Resolved Phase 0 mismatches:** `ARCHITECTURE.md` updated to `backend/data/`, `GET /api/health` returning `{"status","db"}` only, `eval/` kept singular, `phases.md` revised to 2-day plan, local `rs0` MongoDB documented.
- **Minor pytest warning:** `pytest-asyncio` notes `asyncio_default_fixture_loop_scope` is unset (defaults to function scope cleanly; harmless).
- **Sandbox note:** On Windows, Python `asyncio` loopback self-pipe sockets hang inside the standard sandbox, so `pytest` and MongoDB/server probes run outside the sandbox.
