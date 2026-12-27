# Architecture — Twiggy Genie

This document describes the **implemented** architecture of Twiggy Genie as it exists in the repository (single deployed Vercel Python/FastAPI service serving the REST API, remote stateless MCP server, and pre-built React SPA).

---

## 1. System Overview

```mermaid
flowchart LR
    Browser["React SPA (backend/static)"]
    ExtMCP["Claude Desktop / Cursor / MCP Inspector"]
    Eval["Eval Harness (eval/run_eval.py)"]

    subgraph Service["Single FastAPI Service (backend/app/main.py)"]
        SPA["SPA Fallback (non-/api, /mcp, /docs, /assets)"]
        REST["REST API (/api/*)"]
        MCP["MCP Streamable HTTP (/mcp, stateless)"]
        Agent["Genie Agent Loop (7 tools only)"]
        Services["Domain Services & Guardrails"]
        Repos["PyMongo Async Repositories"]
    end

    Groq["Groq Free API (primary + fallback models)"]
    Mongo["MongoDB Replica Set (local rs0 / Atlas)"]

    Browser --> SPA
    Browser --> REST
    ExtMCP --> MCP
    Eval --> REST
    Eval --> MCP
    REST --> Agent
    REST --> Services
    MCP --> Services
    Agent --> Groq
    Agent --> MCP
    Services --> Repos
    Repos --> Mongo
```

- **Key architectural invariant:** All safety, diet, allergen, city, open-status, budget, confirmation, and lifecycle rules live **exclusively** in `backend/app/services/`. REST routes, MCP tools, and the Genie loop are thin adapters over those services.
- **No Motor, no LangChain, no TypeScript:** Uses `pymongo.AsyncMongoClient`, a custom Python tool loop (`backend/app/agent/`), and React + Vite + JavaScript + Tailwind (`frontend/`).

---

## 2. Repository Layout (Actual)

```text
backend/
  pyproject.toml            # requires-python >=3.12; [tool.vercel] entrypoint = "app.main:app"
  vercel.json               # excludeFiles: {tests/**,data/**,scripts/**,.pytest_cache/**}
  requirements.txt          # runtime-only pinned deps (incl. httpx2==2.18.1)
  requirements-dev.txt      # pytest, pytest-asyncio, httpx
  app/
    main.py                 # FastAPI app, lifespan (DB + MCP session_manager), /mcp Route, SPA fallback
    config.py               # Pydantic Settings (root .env resolved relative to file), prod startup guard
    db.py                   # AsyncMongoClient (tz_aware=True), ping, ensure_indexes()
    errors.py               # ErrorCode enum, AppError, secret-safe 422 validation handler
    security.py             # Argon2id password hashing, SHA-256 opaque tokens, HttpOnly cookie helpers
    rate_limit.py           # In-memory sliding-window limiter (60s window; per serverless instance)
    api/
      deps.py               # get_client_ip (TRUSTED_PROXY_HOPS), cookie/bearer auth dependencies
      health.py             # GET /api/health -> {"status","db"} only
      auth.py               # signup, login, logout, me, list/create/revoke MCP tokens
      profile.py            # GET/PATCH /api/profile
      eval_token.py         # POST /api/eval/token
      catalog.py            # GET /api/restaurants, /{id}, /{id}/menu
      cart.py               # GET/DELETE /api/cart, POST/PATCH/DELETE items, POST preview
      orders.py             # GET/POST /api/orders, GET /{id}, POST /{id}/cancel
      chat.py               # POST /api/chat (SSE), GET/DELETE /api/conversations
    models/                 # auth.py, catalog.py, cart.py, order.py, chat.py (strict Pydantic v2)
    repos/                  # users, tokens, cities, restaurants, dishes, carts, confirmations, orders, conversations
    services/
      auth_service.py       # signup, login, logout, eval user creation, MCP token lifecycle
      profile_service.py    # get/update profile (recomputes city-centre coords if city changed)
      eta.py                # haversine distance @ 25 km/h + math.ceil(prep + travel)
      guardrails.py         # single enforce_guardrails(), diet matrix, finfish regex, hashes
      catalog_service.py    # search_restaurants, get_restaurant_detail, get_menu (no descriptions)
      cart_service.py       # view_cart, add_to_cart (persists tightened constraints), remove, clear
      order_service.py      # preview_order, transactional place_order, on-read simulator, cancel
    mcp_server/
      schemas.py            # canonical recovery hints per ErrorCode
      server.py             # TwiggyMCPServer(MCPServer), McpBearerAuthMiddleware, 8 tools
    agent/
      confirm.py            # strict affirmative detector (incl. "haan"), rejects mixed edits
      constraints.py        # extracts diet, known/unchecked allergies (incl. <allergen>-free), budget, spice, ETA
      llm_client.py         # GroqLLMClient (429 retry + fallback; catches APIError safely)
      mcp_client.py         # AGENT_ALLOWED_TOOLS (7 tools, never place_order), compact results
      prompts.py            # compact system prompt (scope, untrusted data, atomic swap, inline SUGGESTIONS)
      suggestions.py        # parses/validates inline SUGGESTIONS line, strips **bold** markdown
      swap.py               # resolves target item + finds safe similar replacement (same-rest first)
      multi_order.py        # conflict buttons, "Order both, one by one", next_order swap, "preview my order"
      loop.py               # stream_chat_turn (SSE incl. next_order + suggestions, yes-gate, OUT_OF_SCOPE, swap)
  data/                     # 120 restaurants, 3000 dishes, 40 intents (excluded from Vercel bundle)
  scripts/
    seed.py                 # idempotent DB seeder preserving R001.., D0001..
    mcp_smoke.py            # end-to-end smoke script against any /mcp URL
  static/                   # pre-built Vite output (index.html + assets/*), committed for Vercel
  tests/                    # 95 pytest tests (conftest enforces separate *_test DB)
frontend/
  vite.config.js            # build.outDir = "../backend/static"; proxies /api and /mcp in dev
  src/
    App.jsx, main.jsx, index.css
    lib/                    # api.js (cookie auth, no localStorage), sse.js, constants.js
    components/             # AppShell, BrandMark, ToolTrace, PreviewCard, CartPanel, OrderStatusPanel, StatusBanner
    pages/                  # LoginPage, SignupPage, ChatPage, ProfilePage, ConnectPage
eval/
  run_eval.py               # code-only scorer against twiggy_eval, --ids, --resume, dedupe latest
  results/                  # baseline_40.jsonl, after_fixes.jsonl
Dockerfile / .dockerignore  # kept for optional container deploys (copies backend/static)
```

---

## 3. Data Model & Indexes (`backend/app/db.py`)

| Collection | Key Fields | Indexes |
|---|---|---|
| `users` | `_id`, `email`, `name`, `password_hash` (`null` for eval users), `city`, `address`, `lat`, `lng`, `diet`, `allergens`, `budget`, `is_eval`, `created_at`, `updated_at` | unique `(email)`; `(is_eval, created_at)` |
| `tokens` | `_id`, `user_id`, `token_hash` (SHA-256), `kind` (`session \| mcp \| eval`), `label`, `created_at`, `expires_at`, `revoked_at` | unique `(token_hash)`; `(user_id, kind)`; TTL `(expires_at, 0)` *(always checked in code too)* |
| `cities` | `_id` (canonical city name), `lat`, `lng` (mean centre of dataset restaurants in that city) | `_id` |
| `restaurants` | `_id` (`R001`..), `name`, `city`, `cuisine`, `description` *(never projected out)*, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band` | `(city, is_open, rating desc)`; `(city, cuisine)` |
| `dishes` | `_id` (`D0001`..), `restaurant_id`, `name`, `veg_type`, `jain_friendly`, `spice_level`, `allergens`, `price`, `prep_minutes`, `rating` | `(restaurant_id, price)`; `(restaurant_id, veg_type, jain_friendly)`; `(allergens)`; `(spice_level, price)` |
| `carts` | `_id`, `user_id`, `restaurant_id`, `items` (`[{dish_id, quantity}]`), `constraints` (`{diet, exclude_allergens, max_total}`), `updated_at` | unique `(user_id)` |
| `confirmations` | `_id` (`cfm_...`), `user_id`, `restaurant_id`, `cart_hash`, `profile_hash`, `total`, `requires_high_value_confirmation`, `constraints`, `created_at`, `expires_at`, `used_at` | `(user_id, used_at, expires_at)`; TTL `(expires_at, 3600)` |
| `orders` | `_id` (`ORD-...`), `user_id`, `restaurant_id`, `restaurant_name`, `city`, `delivery_address`, `items`, `total`, `eta_minutes`, `confirmation_id`, `high_value_confirmed`, `placed_at`, `cancelled_at`, `cancel_reason` | `(user_id, placed_at desc)`; unique `(confirmation_id)` |
| `conversations` | `_id`, `user_id`, `title`, `messages`, `saved_constraints`, `pending_confirmation`, `created_at`, `updated_at` | `(user_id, updated_at desc)` |

Every restaurant query applies `NO_DESCRIPTION_PROJECTION = {"description": 0}` so the 8 poisoned dataset descriptions never reach API responses, MCP outputs, or the LLM.

---

## 4. Auth & Isolation

- **Passwords:** Argon2id (`argon2-cffi`). Eval users have `password_hash = None` and cannot log in with a password.
- **Tokens:** Random opaque tokens stored as SHA-256 hashes only (`kind` is `session`, `mcp`, or `eval`). `expires_at` and `revoked_at` are always enforced in code (not trusting TTL sweep latency).
- **Web session:** `HttpOnly`, `SameSite=Lax`, `Secure` (in production) cookie `twiggy_session` — never stored in `localStorage` or `sessionStorage`.
- **MCP auth (`/mcp`):** `McpBearerAuthMiddleware` accepts **only** active `mcp` or `eval` Bearer tokens; missing, invalid, expired, revoked, or `session` tokens return `401`.
- **Identity & ownership:** `user_id` comes strictly from the verified token/cookie. Every user-owned query filters by `user_id`; cross-user access returns `NOT_FOUND` (`404`).
- **Validation hygiene:** Signup/login/profile/cart/order request models use `extra="forbid"`. `EvalTokenRequest` uses `extra="ignore"` (never applies extra fields). `RequestValidationError` strips `input` and `ctx` so passwords/tokens never echo.

---

## 5. REST API Surface

| Method | Path | Auth | Notes |
|---|---|---|---|
| `GET` | `/api/health` | Public | Returns `{"status": "ok", "db": "ok"}` (or `503` degraded). No runtime config leaked. |
| `POST` | `/api/auth/signup` | Public (rate-limited) | Creates user, sets session cookie. |
| `POST` | `/api/auth/login` | Public (rate-limited) | Verifies Argon2id password, sets session cookie. |
| `POST` | `/api/auth/logout` | Cookie | Revokes session token, clears cookie. |
| `GET` | `/api/auth/me` | Cookie or Bearer | Returns current user profile. |
| `GET/POST/DELETE` | `/api/auth/tokens[/{id}]` | Cookie | Lists, creates (returns raw token once), revokes personal `mcp` tokens. |
| `GET/PATCH` | `/api/profile` | Cookie (GET allows Bearer) | Updates name, city, address, diet, allergens, soft budget. |
| `POST` | `/api/eval/token` | Public (rate-limited, ≥60/m) | Creates fresh eval user + returns `{"token": "..."}`. Unknown fields ignored. |
| `GET` | `/api/restaurants` | Cookie or Bearer | City-scoped search (no descriptions; `open_only=true` default; strict `min_rating`). |
| `GET` | `/api/restaurants/{id}` | Cookie or Bearer | Restaurant detail without description. |
| `GET` | `/api/restaurants/{id}/menu` | Cookie or Bearer | Safe dishes; closed restaurants still return marked closed. |
| `GET/DELETE` | `/api/cart` | Cookie or Bearer | View or clear cart (resets cart constraints). |
| `POST/PATCH/DELETE` | `/api/cart/items[/{dish_id}]` | Cookie or Bearer | Strict int quantities (1–50; 0 removes with `mode="set"`). |
| `POST` | `/api/cart/preview` | Cookie or Bearer | Re-checks guardrails, creates 5-min `confirmation_id`. |
| `GET/POST` | `/api/orders` | Cookie or Bearer | List orders (computed status) or place order with `confirmation_id`. |
| `GET` | `/api/orders/{id}` | Cookie or Bearer | Track single order (owner-only). |
| `POST` | `/api/orders/{id}/cancel` | Cookie or Bearer | Allowed only while `PLACED` or `ACCEPTED`. |
| `POST` | `/api/chat` | Cookie or Bearer (rate-limited) | SSE stream (`token`, `tool_start`, `tool_end`, `cart`, `preview`, `order`, `error`, `done`). Validates `conversation_id` ownership before streaming. |
| `GET/DELETE` | `/api/conversations[/{id}]` | Cookie or Bearer | Private per-user conversation history (incl. `order_queue`). |
| `DELETE` | `/api/conversations/{id}/queue/{restaurant_id}` | Cookie or Bearer | Removes a waiting restaurant from the conversation's queue (owner-only). |
| `GET` | `/mcp` (`POST`/`DELETE`) | Bearer (`mcp`/`eval`) | Exact route (no `307` redirect). Stateless Streamable HTTP MCP server. |
| `GET` | `/{full_path:path}` | Public | SPA fallback (`backend/static/index.html`); **never** catches `/api/*`, `/mcp`, `/docs`, `/redoc`, `/openapi.json`, `/assets/*`, missing files with extensions, or traversal paths (returns JSON `404`). |

---

## 6. Remote MCP Server (`backend/app/mcp_server/server.py`)

- **SDK & Transport:** `mcp==2.4.0` (`MCPServer`), mounted at exact `/mcp` with `stateless_http=True` and DNS-rebinding `Host` protection driven by `MCP_ALLOWED_HOSTS` (each entry auto-allows both bare host and `host:*`).
- **Lifespan:** `app/main.py` enters `mcp_server.session_manager.run()` once in FastAPI's top-level `lifespan`.
- **Safe errors:** `TwiggyMCPServer._handle_call_tool` returns `{code, message, hint}` JSON errors for domain errors, validation errors (field names only, never echoing values), unknown tools, and unexpected exceptions (traceback logged server-side only).
- **8 tools (strict types via `StrictInt` / `StrictBool`):**

| Tool | Required Args | Key Optional Args & Defaults |
|---|---|---|
| `search_restaurants` | *(none)* | `query`, `cuisine`, `diet`, `max_price`, `min_rating`, `max_eta`, `min_spice`, `max_spice`, `exclude_allergens`, `open_only=true`, `limit=5` (max `10`) |
| `get_menu` | `restaurant_id` | `diet`, `exclude_allergens`, `max_price`, `min_spice`, `max_spice`, `query` |
| `add_to_cart` | `dish_id` | `quantity` (defaults to `1`, or inherits replaced dish qty; explicit `null` rejected), `mode="add"`, `replace_cart=false`, `replace_dish_id`, `diet`, `exclude_allergens`, `max_total` |
| `view_cart` | *(none)* | — |
| `preview_order` | *(none)* | `diet`, `exclude_allergens`, `max_total` |
| `place_order` | `confirmation_id` | `confirm_high_value=false` |
| `track_order` | *(none)* | `order_id` |
| `cancel_order` | `order_id` | `reason` |

Error codes: `ALLERGEN_BLOCKED`, `DIET_BLOCKED`, `RESTAURANT_CLOSED`, `OUT_OF_CITY`, `BUDGET_EXCEEDED`, `CART_CONFLICT`, `CONFIRMATION_INVALID`, `HIGH_VALUE_CONFIRMATION_REQUIRED`, `NOT_FOUND`, `CANCEL_NOT_ALLOWED`, `INVALID_INPUT`, `UNAUTHENTICATED`, `RATE_LIMITED`, `CONFLICT`, `INTERNAL_ERROR`.

---

## 7. Guardrails & Confirmation (`guardrails.py`, `order_service.py`)

- **Diet rank:** `jain` (3) > `veg` (2) > `eggetarian` (1) > `nonveg` (0). Request/cart constraints can only tighten profile rules. Tightened diet/allergen constraints persist on the cart even if an add is rejected, and reset when the cart is emptied or ordered.
- **Allergens:** `peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish`, `fish`. Finfish is matched by dish-name word-boundary regex (`FISH_NAME_REGEX`); prawn/shrimp/crab/lobster remain `shellfish`.
- **Single `enforce_guardrails()` check runs at `add_to_cart`, `preview_order`, and `place_order`:**
  1. Unknown/missing safety values fail closed (`INVALID_INPUT`).
  2. Restaurant must be in user's city (`OUT_OF_CITY`).
  3. Restaurant must be open (`is_open=false` always blocks; `CHECK_OPENING_HOURS` optional, IST `+05:30`).
  4. Diet check (`DIET_BLOCKED`) and allergen check including finfish regex (`ALLERGEN_BLOCKED`).
  5. Hard request `max_total` (`BUDGET_EXCEEDED`); profile `budget` emits a non-blocking warning only.
- **Atomic `place_order` transaction:**
  1. Validates `confirmation_id` belongs to user, unused, unexpired (`expires_at > now` in code).
  2. Verifies live `cart_hash` and `profile_hash` still match preview (detects price changes, cart edits, or newly added allergies).
  3. Re-runs `enforce_guardrails()`.
  4. If `total > HIGH_VALUE_THRESHOLD` (2000) and `not confirm_high_value`: rejects with `HIGH_VALUE_CONFIRMATION_REQUIRED` **without consuming** `confirmation_id`.
  5. Atomically updates `confirmations` (`used_at: None` -> `now`), inserts `orders`, deletes `carts` inside one MongoDB transaction. Concurrent losers map `WriteConflict` / `DuplicateKeyError` to `CONFIRMATION_INVALID` (never `500`).
- **ETA:** `ceil(max(item.prep_minutes) + (haversine_km / 25.0) * 60.0)`.
- **Order simulator (computed on read):** `elapsed = (now - placed_at) * SIM_SPEED`: `<30s` `PLACED`, `<60s` `ACCEPTED`, `<180s` `PREPARING`, `<360s` `OUT_FOR_DELIVERY`, `>=360s` `DELIVERED`. Cancel allowed only in `PLACED`/`ACCEPTED`.

---

## 8. Genie Agent Loop (`backend/app/agent/`)

- Connects to `/mcp` over HTTP (`MCP_SERVER_URL`) with a short-lived per-turn `'mcp'` token revoked in `finally`.
- **LLM allowlist:** 7 tools only (`place_order` is never passed to the model; hallucinated calls return a safe tool error).
- **Turn flow:**
  1. If `pending_confirmation` exists from an **earlier** turn and `is_clear_yes(message)` is true: verifies live `cart_hash` and `expires_at` (refreshes preview instead of ordering if changed/expired), enforces second `"yes"` above `HIGH_VALUE_THRESHOLD`, then **Python code** calls `place_order` via `/mcp`.
  2. Any other message (including `"no"` or `"yes but make it two"`) clears `pending_confirmation`.
  3. Deterministic constraint extraction (`constraints.py`): parses diet, known allergens (including `<allergen> free` / `<allergen>-free`), unchecked allergies (stops immediately before LLM/add, e.g. `mustard`), hard budget, `spicy` → `min_spice=3`, `light` → `max_spice=2`, and `max_eta_minutes`.
  4. Loop runs up to `MAX_AGENT_STEPS` (6), forcing `inject_constraints()` on every tool call (stripping only generic words like `dinner`/`lunch`/`food`, never real dish names) and checking `min_spice`/`max_eta` before `add_to_cart`.
  5. Clear order requests with concrete constraints and `0` tool calls trigger a constrained `search_restaurants`; clear order requests with search matches but no cart add trigger one safe `add_to_cart`. `preview_order` runs **once** at the end of a cart-changing turn.
  6. Empty replies retry once, then fall back to real tool data. `AppError` / `groq.APIError` / unexpected exceptions emit both `event: error` and a non-empty `event: token` (persisted in history) so no turn ever ends blank.

---

## 9. Deployment & Environment Variables

**Primary target:** Vercel (Root Directory = `backend`), Python `>=3.12`, entrypoint `app.main:app`, pre-built React SPA committed at `backend/static/`. Optional `Dockerfile` + `.dockerignore` are kept for container deploys.

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development \| production \| test` (`production` fails fast if `MONGODB_URI` is missing/localhost) |
| `MONGODB_URI` | MongoDB replica-set connection string (never logged) |
| `MONGODB_DB_NAME` | Database name |
| `TEST_DB_NAME` | Dedicated test DB (`conftest.py` refuses cleanup on main DB) |
| `GROQ_API_KEY` | Groq API key (optional at startup; required for `/api/chat`) |
| `GROQ_PRIMARY_MODEL` | Primary Groq model ID |
| `GROQ_FALLBACK_MODELS` | Comma-separated fallback Groq model IDs |
| `MCP_SERVER_URL` | `/mcp` URL used by Genie (`https://<project>.vercel.app/mcp` on Vercel) |
| `MCP_ALLOWED_HOSTS` | Allowed `Host` headers for MCP DNS-rebinding check |
| `PUBLIC_BASE_URL` | Base URL metadata |
| `TRUSTED_PROXY_HOPS` | Rightmost `X-Forwarded-For` hops (`1` on Vercel, `0` locally) |
| `SIM_SPEED` | Order simulator multiplier (`> 0`) |
| `CHECK_OPENING_HOURS` | Optional IST opening-hours enforcement (`false` default) |
| `COOKIE_SECURE`, `CORS_ORIGINS` | Cookie security flag and dev CORS origins |
| `SESSION_TTL_HOURS`, `MCP_TOKEN_TTL_DAYS`, `EVAL_TOKEN_TTL_HOURS`, `CONFIRMATION_TTL_SECONDS`, `HIGH_VALUE_THRESHOLD`, `MAX_AGENT_STEPS` | Lifetimes and thresholds |
| `RATE_LIMIT_LOGIN_PER_MIN`, `RATE_LIMIT_SIGNUP_PER_MIN`, `RATE_LIMIT_EVAL_PER_MIN`, `RATE_LIMIT_CHAT_PER_MIN` | Per-minute limiter caps (eval default `60`) |

---

## 10. Trade-offs

| Decision | Why We Chose It | What We Gave Up |
|---|---|---|
| **Own agent loop vs LangChain** | Full control over the 7-tool allowlist (physically excluding `place_order`), deterministic `yes` gate, single-call `SUGGESTIONS:` stripping, constraint injection, Groq `429` fallback, and easy debugging in ~1 file. | Re-implemented small loop plumbing (tool-call dispatch, history trimming, retries) instead of reusing framework adapters. |
| **MongoDB transactions** | Atomic `place_order` consumes `confirmation_id`, inserts `orders`, and clears `carts` together — eliminating double-order race conditions and partial writes (losers cleanly receive `CONFIRMATION_INVALID`). | Requires a replica set (local `rs0` in dev or Atlas in production) and careful conflict retry/error mapping. |
| **One restaurant per cart + waiting queue** | Keeps ETA, delivery address, restaurant-open checks, `cart_hash`, and single-use `confirmation_id` simple and airtight while still letting users ask for up to 3 restaurants (1 active + 2 waiting) placed one by one with a fresh preview and `yes` each time. | Cannot check out multiple restaurants in a single payment/click; waiting entries must be re-validated when promoted. |
| **Opaque hashed tokens vs OAuth** | Fast, revocable per-user tokens (`secrets.token_urlsafe` + SHA-256 hash) work immediately in Claude Desktop, Cursor, MCP Inspector, and `POST /api/eval/token` without standing up a full OAuth authorization server. | External MCP clients must paste a static Bearer token manually; no automatic OAuth consent UI or fine-grained refresh-token dance. |
| **In-memory rate limits on Vercel** | Zero extra infrastructure or paid Redis dependency for a single-project free-tier deployment. | Counters live per serverless instance, reset on cold starts, and do not coordinate across concurrent instances. |

---

## 11. Known Limits

1. **External MCP cannot prove human consent:** Over `/mcp` directly, the server proves `preview_order` occurred within 5 minutes for the exact cart and user (and `confirm_high_value=true` above Rs 2000), not that a human clicked "yes" inside Claude Desktop or Cursor. Inside Genie web chat, Python enforces turn-by-turn confirmation.
2. **In-memory rate limits on Vercel:** `rate_limit.py` stores sliding-window counters per serverless instance — they reset on cold starts and are not shared across concurrent instances.
3. **Groq free-tier rate limits:** Burst traffic and eval runs trigger HTTP `429`; mitigated by model fallback, compact tool results, and resumable JSONL checkpoints.
4. **Fish allergy name matching:** Dataset dishes lack a `"fish"` allergen tag, so finfish detection relies on `FISH_NAME_REGEX`.
5. **Simulated lifecycle & city-centre defaults:** No payments, real dispatch, or geocoding; travel time uses haversine distance at 25 km/h.
6. **Single-owner carts only:** Group orders are out of scope.
