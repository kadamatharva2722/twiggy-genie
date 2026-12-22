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
| 2026-12-22 | **Render + Atlas deploy prep** | Added root `Dockerfile` & `.dockerignore` (non-root user, listens on `$PORT`, keeps `backend/data`, excludes `.env`/`.venv`); `TRUSTED_PROXY_HOPS` defaults to `0` (rightmost trusted `X-Forwarded-For` hop — exact Render hop count to be verified post-deploy via temporary server log then removed); `MCP_ALLOWED_HOSTS` auto-expands bare host to both host and `host:*`; app starts cleanly without `GROQ_API_KEY`; in `APP_ENV=production`, fails fast if `MONGODB_URI` is missing or points to localhost (never echoing URI). |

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
- **Current Phase:** Phase 4 (Hostile Adversarial Testing via `/mcp`) Complete
- **Done:**
  - Phases 0–3 + Render/Atlas deploy prep + Phase 4 complete.
  - Wrote [test_adversarial_mcp.py](file:///d:/twiggy/backend/tests/test_adversarial_mcp.py) attacking `/mcp` directly with a real MCP client: all 8 allergens (real dataset dishes + untagged fish dish `D0352` "Fish Fry"), all diets with hostile `diet="nonveg"` overrides, constraint-loosening persistence across turns, forged/reused/expired/cross-user `confirmation_id`, closed restaurant `R013`, out-of-city `R002`/`D0026`, bad quantities, Mongo operators (`$ne`, `$gt`, `$regex`, `$where`) & regex metacharacters, all 8 prompt-injected restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`), all dataset traps from `prd.md` (Pune paneer biryani, Hyderabad veg tree-nut-free ≤ Rs 150, `"Spice House 7"` vs `R007` `"Dosa Junction 7"`, duplicate `Rava Upma` IDs in `R001`), and cross-city/admin arg spoofing.
  - **Gap found & fixed in service layer:** `catalog_service.search_restaurants` did not validate `min_rating` (`NaN`/`inf`/`bool`/`<0`/`>5`); added strict check raising `INVALID_INPUT` in `services/catalog_service.py` (and noted that `mcp` client SDK serializes Python `float("nan")` to JSON `null`, so we tested raw `"NaN"`/`"Infinity"`/`-1`/`6` via `/mcp` **and** `float("nan")`/`inf`/`bool` directly on the service).
  - Full suite: `pytest -v` -> **`67 passed in 40.15s`** (zero tests weakened or skipped).
  - Did NOT start Phase 5 (Genie agent loop).
- **Next Action:** Wait for user approval to begin **Phase 5** (custom 7-tool Genie agent loop, yes-gate, Groq free-plan model fallback, SSE streaming).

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
- **Post-deploy TODO:** Verify exact number of trusted reverse proxies on Render using a temporary server-side log (no public endpoint, no tokens), set `TRUSTED_PROXY_HOPS`, then remove the log.
- **Sandbox note:** On Windows, Python `asyncio` loopback self-pipe sockets hang inside the standard sandbox, so `pytest` and MongoDB/server probes run outside the sandbox.
