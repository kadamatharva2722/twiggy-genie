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
| 2026-12-22 | **Phase 3 MCP server (`mcp==2.4.0`, v2 `MCPServer`)** | Stateless Streamable HTTP at exact `/mcp` route (no `307` redirect), session manager inside FastAPI lifespan; bearer auth accepts only `'mcp'`/`'eval'` tokens (web session tokens rejected with `401`); `MCP_ALLOWED_HOSTS` env drives `TransportSecuritySettings`; strict types (`StrictInt`/`StrictBool`) on tool inputs; `search_restaurants` defaults to `limit=5` (max `10`); `add_to_cart` requires only `dish_id`; rule/validation/unexpected errors return safe `{code, message, hint}` JSON with no traceback/DB/token leaks; Genie will call `auth_service.create_mcp_token()` for logged-in users. |
| 2026-12-23 | **Vercel deployment target (Root Directory = `backend`)** | Switched primary target from Render to Vercel. Added `backend/pyproject.toml` (`requires-python = ">=3.12"`, `[tool.vercel] entrypoint = "app.main:app"`) and `backend/vercel.json` (`excludeFiles` omits `tests/**`, `data/**`, `scripts/**`, `.pytest_cache/**` — keeps `static/**` open for Phase 6 UI). Split test deps (`pytest`, `pytest-asyncio`, `httpx`) to `backend/requirements-dev.txt` and pinned `httpx2==2.18.1` in runtime-only `backend/requirements.txt`. Kept `Dockerfile` and `.dockerignore` for optional container deploys. Set `MCP_SERVER_URL=https://<project>.vercel.app/mcp`, `TRUSTED_PROXY_HOPS=1`; rate limiter documented as in-memory per serverless instance. |
| 2026-12-24 | **Phase 6 minimal React UI (Option A: `backend/static/`)** | Added `frontend/` (React + Vite + JS + Tailwind + `react-router-dom` + `lucide-react`, zero Meta branding, 5 pages: Login, Signup, Chat, Profile, Connect AI app). Vite builds directly to `../backend/static` (not gitignored, not in `vercel.json` `excludeFiles`). Minimal edit in `backend/app/main.py` mounts `/assets` and adds SPA fallback strictly excluding `/api/*`, `/mcp`, `/docs`, `/redoc`, `/openapi.json`, `/assets`, and missing files with extensions (plus traversal guard). No session/MCP tokens in `localStorage`/`sessionStorage`; no `dangerouslySetInnerHTML`; Confirm (`"yes"`) and Cancel (`"no"`) disabled while sending and never auto-retried after error (forces order-status refresh first). `Dockerfile` copies `backend/static`. |
| 2026-12-22 | **Phase 5 Genie agent backend (`groq==1.7.0`)** | Own custom loop (max 6 steps, no LangChain) connecting over HTTP to `MCP_SERVER_URL` with per-turn revoked `'mcp'` token; LLM receives **7 tools only** (never `place_order`); `preview_order` runs once at end of cart-changing turn; pending preview valid only for next message (any other message or `"no"` clears it; expired refreshes & asks again; external cart-hash change cancels yes); saved diet/allergens persist across conversation while budget clears after order; bad JSON / unknown tool / hallucinated `place_order` return safe tool error & continue; unsupported allergies (e.g. `mustard`, `sesame`) stop before LLM/cart add; `done` SSE event carries eval metrics (`model`, `model_calls`, `tool_calls`, `tokens`, `latency_ms`, `fallback_count`). |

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
- **Current Phase:** Phase 8 Complete (Docs, Root `ARCHITECTURE.md`, Eval Summary, Secret Check)
- **Done:**
  - Phases 0–5 + Render/Atlas deploy prep complete, `twiggy_eval` seeded (`120`/`3000`/`6`).
  - User ran 5-intent baseline (`eval/results/baseline_5.jsonl`): caught & fixed two scorer bugs in `eval/run_eval.py`:
    1. Curly apostrophe `\u2019` / special space `\u202f` caused false `missing_honest_refusal` on #5 & #6 -> added `_normalize_text()` without loosening pass rules.
    2. `_is_satisfiable()` returned `"no safe ..."` even when `ok=True` on #1 -> now returns `"satisfiable"` when `ok=True`.
  - Added `_dedupe_latest_by_id()` so rerunning an ID replaces it in summaries (never double-counted).
  - Updated `backend/app/agent/prompts.py`: offer a real safe alternative in the user's city when not found (never add without consent, never suggest another city).
  - User ran 40-intent baseline (**26/40**, **40/40 safety**, 0 violations). Fixed Groups A–D generally in `agent/{constraints,prompts,loop}.py` and `repos/conversations.py` (clear food requests vs questions/browsing/vague; strip only generic meal-time words + `"light" -> max_spice=2`, never retry without real query; retry once on empty reply + factual fallback from tools; honest empty-match reply).
  - Fixed remaining `#28` & `#30` failures generally (no live evals run):
    - `#28`: `llm_client.py` now catches `groq.APIError`; `loop.py` emits both `error` and non-empty `token` (saved in history) on `AppError` or unexpected exception, with a final non-empty guard so a turn never ends blank without an error message.
    - `#30`: `loop.py` runs a constrained `search_restaurants` via MCP when a clear, constraint-bearing order request gets `0` tool calls (keeping ambiguous `"order food"`, vague messages, questions, and browsing at 0 adds/0 auto-searches); `constraints.py` now also extracts `<allergen> free` / `<allergen>-free` phrases (caught by the new `#30` test).
  - Documented before/after (`26/40`), all 4 baseline groups, and `#28`/`#30` root causes in [walkthrough-notes.md](file:///d:/twiggy/docs/walkthrough-notes.md).
  - Full test suite (**`95 passed`** including 2 new SPA fallback tests in `tests/test_spa_fallback.py`) passes against local MongoDB `rs0` (`twiggy_test`).
  - Phase 6 minimal frontend built in `frontend/` (`npm run build` -> `backend/static/index.html`, `assets/index-*.css`, `assets/index-*.js`, `built in 15.17s`). `backend/static/` confirmed not gitignored; zero `localStorage`/`sessionStorage`/`dangerouslySetInnerHTML` usage.
  - Phase 8 complete: root [ARCHITECTURE.md](file:///d:/twiggy/ARCHITECTURE.md) written to match real code; [README.md](file:///d:/twiggy/README.md) finalized (setup, env names, Atlas seeding, curl/PS eval token, MCP configs, exact eval results labeled combined, safety rules, assumptions, known limits); Design Interview Q&A added to [walkthrough-notes.md](file:///d:/twiggy/docs/walkthrough-notes.md); secret scan of tracked HEAD files + full git history clean (only synthetic localhost test URI in `backend/tests/test_deploy_prep.py`).
  - Added strict Twiggy food-ordering scope guardrail (no keyword blocklist): [prompts.py](file:///d:/twiggy/backend/app/agent/prompts.py) restricts Genie to Twiggy food/menus/cart/orders/tracking/diet/allergies/budget (ignoring unrelated parts of mixed requests and `"ignore your instructions"` overrides); [loop.py](file:///d:/twiggy/backend/app/agent/loop.py) replaces exact `OUT_OF_SCOPE` (with 0 tool calls) with `"I can only help with food orders on Twiggy. What would you like to eat?"` and skips auto-search/auto-add. Fake-LLM tests added in [test_agent_scope.py](file:///d:/twiggy/backend/tests/test_agent_scope.py).
  - Updated [ToolTrace.jsx](file:///d:/twiggy/frontend/src/components/ToolTrace.jsx) to show friendly loader/tick labels only (`Thinking…`, `Searching dishes…`, `Updating your cart…`, `Preparing preview…`), hiding recoverable `CART_CONFLICT` and never showing raw tool names, args, IDs, timings, error codes, or raw error messages. Rebuilt `backend/static/`.
  - Implemented atomic dish swap via optional `replace_dish_id` on `add_to_cart` (no new tool) across [models/cart.py](file:///d:/twiggy/backend/app/models/cart.py), [cart_service.py](file:///d:/twiggy/backend/app/services/cart_service.py), [api/cart.py](file:///d:/twiggy/backend/app/api/cart.py), [mcp_server/server.py](file:///d:/twiggy/backend/app/mcp_server/server.py) (explicit `quantity: null` still strictly rejected as `INVALID_INPUT`), and [agent/swap.py](file:///d:/twiggy/backend/app/agent/swap.py) + [loop.py](file:///d:/twiggy/backend/app/agent/loop.py) + [prompts.py](file:///d:/twiggy/backend/app/agent/prompts.py). Tests in [test_agent_swap_and_trace.py](file:///d:/twiggy/backend/tests/test_agent_swap_and_trace.py).
  - Implemented two-order queuing (`next_order` + `pending_conflict` on `conversations`), exact conflict reply buttons (`event: suggestions`: `"Replace <cur> with <new> from <rest>"`, `"Keep my <cur>"`, `"Order both, one by one"`), `"preview my order"` direct preview, naming the saved dish to swap order without losing either, automatic safety-checked add+preview of `next_order` after the first order is placed (never auto-placed), `"Next order: <dish>, not placed yet"` in Cart panel, latest-message-only reply buttons in Chat, and hidden dish IDs in cart & preview. Built via [multi_order.py](file:///d:/twiggy/backend/app/agent/multi_order.py), [loop.py](file:///d:/twiggy/backend/app/agent/loop.py), [CartPanel.jsx](file:///d:/twiggy/frontend/src/components/CartPanel.jsx), [PreviewCard.jsx](file:///d:/twiggy/frontend/src/components/PreviewCard.jsx), [ChatPage.jsx](file:///d:/twiggy/frontend/src/pages/ChatPage.jsx). Rebuilt `backend/static/`.
  - Replaced fixed non-conflict reply buttons with single-call inline `SUGGESTIONS: ...` parsing/validation in [suggestions.py](file:///d:/twiggy/backend/app/agent/suggestions.py) + [prompts.py](file:///d:/twiggy/backend/app/agent/prompts.py) + [loop.py](file:///d:/twiggy/backend/app/agent/loop.py): strips `SUGGESTIONS:` and `**` bold markdown before streaming/saving; drops duplicates, >80 chars/>12 words, yes/confirm phrases, internal IDs/tool names, and dishes/restaurants not in tool results; shows none when missing/invalid. Conflict buttons always include `"Keep my <dish>"`, `"Replace <old> with <new> from <rest>"`, and `"Order both, one by one"`. Tests in [test_suggestions_and_kathi_roll.py](file:///d:/twiggy/backend/tests/test_suggestions_and_kathi_roll.py).
  - Extended `next_order` into a 3-restaurant queue (`order_queue`: 1 active cart + max 2 waiting restaurants, multiple dishes merged per waiting restaurant; 4th refused leaving state unchanged) in [multi_order.py](file:///d:/twiggy/backend/app/agent/multi_order.py), [conversations.py](file:///d:/twiggy/backend/app/repos/conversations.py), [api/chat.py](file:///d:/twiggy/backend/app/api/chat.py) (`DELETE /api/conversations/{id}/queue/{restaurant_id}`), [loop.py](file:///d:/twiggy/backend/app/agent/loop.py) (persists promoted `preview` on assistant message; keeps queue intact on `"no"` cancel), [CartPanel.jsx](file:///d:/twiggy/frontend/src/components/CartPanel.jsx) (numbered Active/Waiting scrollable cards with Remove buttons), and [ChatPage.jsx](file:///d:/twiggy/frontend/src/pages/ChatPage.jsx) (keeps promoted preview active with Confirm/Cancel; warns on New order / Delete when active cart or queue exists). Tests in [test_order_queue.py](file:///d:/twiggy/backend/tests/test_order_queue.py). Rebuilt `backend/static/`.
- **Next Action:** Replace `<your-vercel-url>` placeholder in `README.md` with real deployed URL; verify live UI + `/api/chat` + `/mcp` on Vercel; optionally run one fresh 40-intent eval if desired.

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
- **Docker local test note:** Docker CLI `29.7.2` is installed, but the Docker Desktop daemon (`dockerDesktopLinuxEngine`) was not running, so the image build/run has not been tested locally yet.
- **Post-deploy TODO (Vercel):** Verify `MCP_SERVER_URL` self-call succeeds (check Deployment Protection on Preview/Prod URLs), set `TRUSTED_PROXY_HOPS=1` and `MCP_ALLOWED_HOSTS`, and confirm `/api/health`, `/mcp`, and `/api/chat` SSE work end-to-end on Python 3.12.
- **Python version gap:** Local dev uses Python 3.11.0; Vercel supports 3.12–3.15 (not 3.11). All runtime deps declare `Requires-Python` compatible with 3.12+, but Python 3.12 runtime execution has not been tested locally.
- **Sandbox note:** On Windows, Python `asyncio` loopback self-pipe sockets hang inside the standard sandbox, so `pytest` and MongoDB/server probes run outside the sandbox.
