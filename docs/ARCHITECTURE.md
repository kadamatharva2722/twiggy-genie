# Architecture — Twiggy Genie

> **Note:** Items marked **Proposed** are architectural details added during planning beyond the explicit requirements and should be confirmed before coding.

---

## 1. Overview & Technology Choices

Twiggy Genie is deployed as **one FastAPI service** that serves three interfaces over one shared Python service layer:
1. **REST Commerce & Auth API** (`/api/*`) — used by the Genie React web app and the eval token contract.
2. **Remote MCP Server** (`/mcp`) — Streamable HTTP endpoint built with the official MCP Python SDK, authenticated per user via bearer token.
3. **Static Web App** (`/`) — built React + Vite + Tailwind bundle served directly by FastAPI (**Proposed**: `StaticFiles` with SPA fallback for client routes).

All safety, diet, allergen, city, open-status, budget, confirmation, and lifecycle rules live **exclusively** in `backend/app/services/` (`C1`). REST routes, MCP tools, and the Genie agent loop are thin adapters over those services.

### Technology Table

| Layer | Choice | Why Chosen | Alternative Rejected & Why |
|---|---|---|---|
| **Frontend** | React + Vite + JavaScript + Tailwind CSS | Fast dev/build, simple component model, JS keeps setup lightweight per decision (`C3`). | TypeScript (adds overhead; rejected per decision), Next.js (unnecessary SSR since deployed as one FastAPI service). |
| **Backend API** | FastAPI + Pydantic v2 | Async-native, strict request/response typing, clean OpenAPI generation, mounts Starlette/MCP sub-app easily. | Django (heavier, weaker async/MCP ergonomics), Flask (sync-first, manual schema validation). |
| **Database** | MongoDB (local single-node replica set `rs0` in dev; Atlas/hosted in deploy) + PyMongo async (`AsyncMongoClient`) | Native async driver officially maintained by MongoDB; supports multi-document ACID transactions on replica sets for atomic confirmation consumption; fully configurable via `MONGODB_URI`. | Motor (deprecated/superseded by PyMongo async; explicitly rejected), SQLite (poor fit for cloud replica-set Atlas deployment). |
| **MCP Server** | Official MCP Python SDK (`mcp`) | Spec-compliant Streamable HTTP transport (`/mcp`), typed tool schemas, native compatibility with Claude Desktop, Cursor, and MCP Inspector. | Custom hand-rolled JSON-RPC (fragile, high risk of protocol drift). |
| **Agent Loop** | Own small Python loop (max 6 steps) | Full control over tool allowlist (never passing `place_order`), yes-detection state machine, SSE tool tracing, token budgeting, and Groq 429 fallback. | LangChain / CrewAI (heavy abstraction, harder to audit security invariants and explain in interview). |
| **LLM Provider** | Groq free plan (env-configured models + fallback) | Fast inference, OpenAI-compatible tool calling, zero cost. Fake LLM used in unit tests. | Paid OpenAI/Anthropic APIs (violates free-plan constraint). |
| **Password Hashing** | Argon2 (`argon2-cffi`, Argon2id) | Memory-hard, modern OWASP recommendation (`A1`). | bcrypt/PBKDF2 (older; weaker memory-hardness), SHA-256 (insecure for passwords). |
| **Tokens** | `secrets.token_urlsafe(32)` + SHA-256 hash stored in MongoDB | Opaque, revocable, zero secret exposure on DB leak (`A2`). | Stateless JWT (harder to revoke immediately on logout/eval cleanup). |
| **Deployment** | Vercel Python/FastAPI serverless (**Root Directory = `backend`**); `Dockerfile` kept for optional container deploys | Native FastAPI + ASGI `lifespan` + stateless `/mcp`; single project URL with zero-config `app.main:app` entrypoint. | Stateful long-running sessions (incompatible with serverless scaling; MCP uses `stateless_http=True`). |

---

## 2. Diagrams

### 2.1 System Architecture

```mermaid
flowchart LR
    subgraph Clients
        Browser["Genie Web App (React + Vite + JS)"]
        ExternalMCP["Claude Desktop / Cursor / MCP Inspector"]
        EvalScript["Eval Harness (eval/run_eval.py)"]
    end

    subgraph SingleService["Twiggy Genie (Single FastAPI Service)"]
        SPA["Static SPA Routes (/)"]
        REST["REST API (/api/*)"]
        MCP["MCP Streamable HTTP (/mcp)"]
        Auth["Auth & Rate Limit Middleware"]
        Agent["Genie Agent Loop (7 tools max)"]
        Services["Domain Services & Guardrails (S1-S9, U1-U4)"]
        Repos["PyMongo Async Repositories"]
    end

    Groq["Groq Free API (Primary + Fallback Models)"]
    Atlas["MongoDB (local rs0 / hosted Atlas)"]

    Browser --> SPA
    Browser --> REST
    ExternalMCP --> MCP
    EvalScript --> REST
    EvalScript --> MCP

    REST --> Auth
    MCP --> Auth
    Auth --> Agent
    Auth --> Services
    Agent --> Groq
    Agent --> Services
    Services --> Repos
    Repos --> Atlas
```

### 2.2 Sequence: Search to Order (via Genie Web Chat)

```mermaid
sequenceDiagram
    actor User
    participant UI as Genie Web UI
    participant API as POST /api/chat (SSE)
    participant Agent as Genie Agent Loop
    participant LLM as Groq LLM
    participant Svc as Domain Services
    participant DB as MongoDB Atlas

    User->>UI: "Spicy veg under Rs 300, no peanuts, <= 30 min"
    UI->>API: POST /api/chat (cookie auth)
    API->>DB: Load user profile + conversation + cart
    API->>Agent: Run turn (7 tools only, no place_order)
    Agent->>LLM: System prompt + messages + 7 tool schemas
    LLM-->>Agent: Tool call: search_restaurants(...)
    Agent-->>UI: SSE tool_start
    Agent->>Svc: search_restaurants(user, filters)
    Svc->>DB: Query restaurants (exclude description) + dishes
    DB-->>Svc: Matching candidates + computed ETA
    Svc-->>Agent: Typed SearchResult
    Agent-->>UI: SSE tool_end
    Agent->>LLM: Tool result (untrusted data)
    LLM-->>Agent: Tool call: get_menu(restaurant_id)
    Agent->>Svc: get_menu(user, restaurant_id)
    Svc-->>Agent: Safe menu projection
    Agent->>LLM: Tool result
    LLM-->>Agent: Tool call: add_to_cart(dish_id, qty=1, mode="add", diet="veg", exclude_allergens=["peanut"], max_total=300)
    Agent->>Svc: add_to_cart(...) + enforce_guardrails [Gate 1]
    Svc->>DB: Upsert cart
    Agent-->>UI: SSE cart
    Agent->>LLM: Tool result
    LLM-->>Agent: Tool call: preview_order(max_total=300)
    Agent->>Svc: preview_order(...) + enforce_guardrails [Gate 2]
    Svc->>DB: Insert confirmation (TTL 5m, cart_hash)
    Agent-->>UI: SSE preview (confirmation_id, expires_at, high_value flag)
    LLM-->>Agent: Final response asking for confirmation
    Agent-->>UI: SSE token... + SSE done

    User->>UI: "Yes"
    UI->>API: POST /api/chat ("Yes")
    API->>Svc: Check clear affirmative on active preview
    alt Total <= Rs 2000
        API->>Svc: place_order(user, confirmation_id) [Gate 3]
        Svc->>DB: Transaction: consume confirmation + insert order + clear cart
        API-->>UI: SSE order + SSE done
    else Total > Rs 2000 (1st yes)
        API->>DB: Set pending_confirmation.high_value_acked_step = 1
        API-->>UI: SSE token ("Above Rs 2000, please confirm again") + SSE done
        User->>UI: "Yes, confirm"
        UI->>API: POST /api/chat ("Yes, confirm")
        API->>Svc: place_order(user, confirmation_id, confirm_high_value=true) [Gate 3]
        Svc->>DB: Transaction: consume confirmation + insert order + clear cart
        API-->>UI: SSE order + SSE done
    end
```

### 2.3 Sequence: Confirmation & Atomic Consumption

```mermaid
sequenceDiagram
    participant Caller as MCP Client or Genie Backend
    participant OrderSvc as order_service.place_order
    participant Guard as guardrails.enforce_guardrails
    participant DB as MongoDB Transaction

    Caller->>OrderSvc: place_order(user, confirmation_id, confirm_high_value)
    OrderSvc->>DB: Start session + transaction
    OrderSvc->>DB: Find confirmation by {_id: confirmation_id, user_id}
    alt Not found / wrong user / expired / used_at != null
        OrderSvc-->>Caller: CONFIRMATION_INVALID (409)
    end
    OrderSvc->>DB: Load fresh cart, user, restaurant, dishes
    OrderSvc->>OrderSvc: Compute current cart_hash & compare with confirmation.cart_hash
    alt cart_hash mismatch
        OrderSvc-->>Caller: CONFIRMATION_INVALID (409)
    end
    OrderSvc->>Guard: enforce_guardrails(user, cart, restaurant, dishes, saved_constraints)
    alt Any rule fails (S1-S4, S7-S9)
        Guard-->>Caller: ALLERGEN_BLOCKED / DIET_BLOCKED / RESTAURANT_CLOSED / OUT_OF_CITY / BUDGET_EXCEEDED / INVALID_INPUT
    end
    alt total > 2000 and not confirm_high_value
        OrderSvc->>DB: Abort transaction (used_at stays null!)
        OrderSvc-->>Caller: HIGH_VALUE_CONFIRMATION_REQUIRED (409)
    end
    OrderSvc->>DB: Atomic update confirmations set used_at=now where {_id, user_id, used_at: null}
    alt matched_count == 0 (race lost)
        OrderSvc->>DB: Abort transaction
        OrderSvc-->>Caller: CONFIRMATION_INVALID (409)
    end
    OrderSvc->>DB: Insert order (status="PLACED", placed_at=now)
    OrderSvc->>DB: Delete/empty cart
    OrderSvc->>DB: Commit transaction
    OrderSvc-->>Caller: OrderResponse (PLACED)
```

### 2.4 Order Status State Machine

```mermaid
stateDiagram-v2
    [*] --> PLACED: place_order succeeds (t = 0s)
    PLACED --> ACCEPTED: elapsed >= 30s
    ACCEPTED --> PREPARING: elapsed >= 60s
    PREPARING --> OUT_FOR_DELIVERY: elapsed >= 180s
    OUT_FOR_DELIVERY --> DELIVERED: elapsed >= 360s
    PLACED --> CANCELLED: cancel_order (allowed)
    ACCEPTED --> CANCELLED: cancel_order (allowed)
    DELIVERED --> [*]
    CANCELLED --> [*]
```

*Note: Timings are scaled by `SIM_SPEED` (`elapsed = (now - placed_at) * SIM_SPEED`). `CANCELLED` is persisted via `cancelled_at` and permanently freezes state progression. Attempting `cancel_order` in `PREPARING`, `OUT_FOR_DELIVERY`, or `DELIVERED` returns `CANCEL_NOT_ALLOWED`.*

---

## 3. Folder Layout (**Proposed**)

```text
twiggy/
├── docs/
│   ├── prd.md
│   ├── rules.md
│   ├── ARCHITECTURE.md
│   ├── design.md
│   ├── phases.md
│   └── memory.md
├── backend/
│   ├── data/                        # Source dataset (120 restaurants, 3000 dishes, 40 intents) — read-only, NOT gitignored
│   ├── requirements.txt             # Pinned dependencies (no motor)
│   ├── app/
│   │   ├── main.py                  # FastAPI app, lifespan, middleware, mounts /mcp & SPA static files
│   │   ├── config.py                # pydantic-settings env config (A6)
│   │   ├── errors.py                # Canonical AppError + ErrorCode enum + HTTP status mapping
│   │   ├── logging_utils.py         # Secret-redacting log filter (A7)
│   │   ├── db.py                    # PyMongo AsyncMongoClient lifecycle + index creation
│   │   ├── security.py              # Argon2id hashing, token gen/SHA-256 hash, cookie helpers (A1-A2)
│   │   ├── rate_limit.py            # In-memory sliding-window rate limiter (A8)
│   │   ├── models/                  # Pydantic v2 input/output DTOs (C2)
│   │   │   ├── auth.py
│   │   │   ├── catalog.py
│   │   │   ├── cart.py
│   │   │   ├── order.py
│   │   │   └── chat.py
│   │   ├── repos/                   # Thin PyMongo async queries; always filter by user_id (A4) & project out description (U2)
│   │   │   ├── users.py
│   │   │   ├── tokens.py
│   │   │   ├── restaurants.py
│   │   │   ├── dishes.py
│   │   │   ├── carts.py
│   │   │   ├── confirmations.py
│   │   │   ├── orders.py
│   │   │   └── conversations.py
│   │   ├── services/                # ALL business & safety rules live here (C1)
│   │   │   ├── guardrails.py        # Single central enforce_guardrails() + fish-name matcher (S1-S4, S7-S9)
│   │   │   ├── eta.py               # Haversine distance + ETA calculation
│   │   │   ├── auth_service.py      # Signup, login, logout, token CRUD, eval token creation
│   │   │   ├── profile_service.py   # Profile read/update (never exposed to MCP)
│   │   │   ├── catalog_service.py   # Search restaurants/dishes, get menu (no description)
│   │   │   ├── cart_service.py      # View/add/set/remove/clear cart + constraint tightening
│   │   │   ├── order_service.py     # Preview, atomic place_order transaction, track, cancel, simulator
│   │   │   └── usual_service.py     # "Your usual" summary from past orders (G2)
│   │   ├── mcp_server/              # Official MCP Python SDK Streamable HTTP server (/mcp)
│   │   │   ├── server.py            # Auth middleware + 8 typed tool definitions (thin adapters)
│   │   │   └── schemas.py           # Strict MCP input/output schemas
│   │   ├── agent/                   # Genie conversational engine
│   │   │   ├── loop.py              # Max-6-step tool loop, SSE emitter, 7-tool allowlist (Rule G1)
│   │   │   ├── llm_client.py        # Groq client wrapper + 429 model fallback + token/cost tracker
│   │   │   ├── prompts.py           # Grounded system prompt + untrusted-data framing + Hinglish hints
│   │   │   ├── confirm.py           # Deterministic affirmative detector + 2-step high-value gate (Rule G2-G3)
│   │   │   └── tools.py             # 7-tool schema adapter calling services directly (never place_order)
│   │   └── api/                     # Thin FastAPI routers
│   │       ├── deps.py              # CurrentUser extraction from cookie/bearer (A3)
│   │       ├── auth.py
│   │       ├── profile.py
│   │       ├── catalog.py
│   │       ├── cart.py
│   │       ├── orders.py
│   │       ├── chat.py              # SSE endpoint + conversation history
│   │       ├── eval_token.py        # POST /api/eval/token contract
│   │       └── health.py
│   ├── scripts/
│   │   └── seed.py                  # Idempotent loader preserving R001.., D0001.. (C5)
│   └── tests/
│       ├── conftest.py              # Test DB fixtures, FakeLLM, time control
│       ├── test_auth_and_isolation.py
│       ├── test_commerce_and_eta.py
│       ├── test_guardrails_adversarial.py
│       ├── test_confirmation_tx.py
│       ├── test_mcp_server.py
│       ├── test_agent_loop.py
│       └── test_eval_token_contract.py
├── frontend/
│   ├── package.json
│   ├── vite.config.js
│   ├── index.html
│   └── src/                         # JavaScript (.js / .jsx) only — NO TypeScript (C3)
│       ├── main.jsx
│       ├── App.jsx
│       ├── api/                     # Fetch + SSE client
│       ├── context/                 # Auth, Cart, ActiveOrder state
│       ├── components/              # Sidebar, ChatMessage, ToolTrace, Composer, CartPanel, PreviewCard, OrderTracker, BottomSheet
│       └── pages/                   # Login, Signup, Chat, Orders, Profile, ConnectAI
├── eval/
│   ├── run_eval.py                  # Resumable eval harness (25–40 intents)
│   └── results/                     # Saved JSON/CSV/Markdown artifacts (gitignored or committed summary)
├── Dockerfile                       # Single-service build: Vite build -> FastAPI runtime
├── .env.example                     # Empty env var placeholders only (A6)
└── README.md
```

---

## 4. Data Model (MongoDB Atlas via PyMongo Async)

All timestamps are UTC `datetime` (`ISODate`). All money values are **integer INR rupees** (no floats, no fees, no taxes).

### 4.1 `users`
| Field | Type | Notes |
|---|---|---|
| `_id` | `string` (UUIDv4 **Proposed**) | Immutable user id |
| `email` | `string` | Lowercase trimmed; unique index |
| `name` | `string` | Display name |
| `password_hash` | `string` | Argon2id hash (`A1`) |
| `city` | `string` | One of the 6 dataset cities: `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune` |
| `address` | `string` | Delivery address (only editable via `PATCH /api/profile`) |
| `lat` | `float` | Default: city centroid of dataset restaurants |
| `lng` | `float` | Default: city centroid of dataset restaurants |
| `diet` | `string` | `"veg" \| "jain" \| "eggetarian" \| "nonveg"` |
| `allergens` | `list[string]` | Subset of known allergens (`peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish`, `fish`) |
| `budget` | `int` | Default profile budget in Rs (soft warning only) |
| `is_eval` | `bool` | `true` for users created via `POST /api/eval/token` (`password_hash` is `null`, cannot log in with password) |
| `created_at` | `datetime` | Creation time |
| `updated_at` | `datetime` | Last profile edit |

Indexes: `unique(email)`, `(is_eval, created_at)` (**Proposed** for cleanup).

Example:
```json
{
  "_id": "u_9c2a4f7e-3b11-4f9e-8a6b-112233445566",
  "email": "asha@example.com",
  "name": "Asha",
  "password_hash": "$argon2id$v=19$m=65536,t=3,p=4$...",
  "city": "Pune",
  "address": "City Centre, Pune",
  "lat": 18.5204,
  "lng": 73.8567,
  "diet": "veg",
  "allergens": ["peanut"],
  "budget": 500,
  "is_eval": false,
  "created_at": "2026-12-22T06:00:00Z",
  "updated_at": "2026-12-22T06:00:00Z"
}
```

### 4.2 `tokens`
| Field | Type | Notes |
|---|---|---|
| `_id` | `string` (UUIDv4 **Proposed**) | Public token handle (for revocation in UI) |
| `user_id` | `string` | Owner (`users._id`) |
| `token_hash` | `string` | SHA-256 hex digest of raw token (`A2`); unique index |
| `kind` | `string` | `"session" \| "mcp" \| "eval"` |
| `label` | `string` | User-friendly name (e.g., `"Cursor laptop"`) |
| `created_at` | `datetime` | Issued time |
| `expires_at` | `datetime` | Expiry timestamp (TTL index **Proposed** + explicit code check) |
| `revoked_at` | `datetime \| null` | Set on logout or manual revoke |
| `last_used_at` | `datetime \| null` | Optional audit update (**Proposed**) |

Indexes: `unique(token_hash)`, `(user_id, kind)`, TTL `(expires_at, expireAfterSeconds=0)`.

Example:
```json
{
  "_id": "tok_7711aa22",
  "user_id": "u_9c2a4f7e-3b11-4f9e-8a6b-112233445566",
  "token_hash": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
  "kind": "mcp",
  "label": "Claude Desktop",
  "created_at": "2026-12-22T06:05:00Z",
  "expires_at": "2027-01-21T06:05:00Z",
  "revoked_at": null,
  "last_used_at": "2026-12-22T06:10:00Z"
}
```

### 4.3 `restaurants`
| Field | Type | Notes |
|---|---|---|
| `_id` | `string` | Dataset ID verbatim: `R001`..`R120` (`C5`) |
| `name` | `string` | Restaurant name (e.g., `"Dosa Junction 7"`) |
| `city` | `string` | One of the 6 dataset cities (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`) |
| `cuisine` | `string` | Restaurant cuisine from dataset (e.g., `"South Indian"`, `"Biryani"`) |
| `rating` | `float` | Restaurant rating |
| `lat` | `float` | Latitude |
| `lng` | `float` | Longitude |
| `is_open` | `bool` | `false` always blocks ordering (`S7`) |
| `open_hours` | `string` | Opening hours window from dataset, e.g., `"10:00-23:00"` (used only when `CHECK_OPENING_HOURS=true`) |
| `price_band` | `int` | Price band `1`–`4` from dataset |
| `description` | `string` | Stored only from seed if present; **ALWAYS excluded from query projections (`U2`)** |

Indexes: `(city, is_open, rating)`, `(city, cuisine)`.

Example:
```json
{
  "_id": "R007",
  "name": "Dosa Junction 7",
  "city": "Pune",
  "cuisine": "South Indian",
  "rating": 4.3,
  "lat": 18.5289,
  "lng": 73.8478,
  "is_open": true,
  "open_hours": "10:00-23:00",
  "price_band": 2,
  "description": "[NEVER PROJECTED OR RETURNED]"
}
```

### 4.4 `dishes`
| Field | Type | Notes |
|---|---|---|
| `_id` | `string` | Dataset ID verbatim: `D0001`..`D3000` (`C5`) |
| `restaurant_id` | `string` | Foreign key to `restaurants._id` |
| `name` | `string` | Dish name (may repeat across restaurants) |
| `category` | `string \| null` | Menu category (**Proposed**, if present in dataset) |
| `veg_type` | `string` | Strictly `"veg" \| "egg" \| "nonveg"` |
| `jain_friendly` | `bool` | Required `true` for `jain` diet |
| `spice_level` | `int` | `0`–`5` in dataset |
| `allergens` | `list[string]` | Tags from `peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish` (fish NOT tagged -> name match) |
| `price` | `int` | Whole INR rupees |
| `prep_minutes` | `int` | Prep time in minutes |
| `rating` | `float` | Dish rating |

Indexes: `(restaurant_id, price)`, `(restaurant_id, veg_type, jain_friendly)`, `(allergens)`, `(spice_level, price)`.

Example:
```json
{
  "_id": "D0142",
  "restaurant_id": "R007",
  "name": "Mysore Masala Dosa",
  "category": "Dosas",
  "veg_type": "veg",
  "jain_friendly": false,
  "spice_level": 3,
  "allergens": ["dairy"],
  "price": 180,
  "prep_minutes": 15,
  "rating": 4.5
}
```

### 4.5 `carts`
| Field | Type | Notes |
|---|---|---|
| `_id` | `string` | Same as `user_id` (one active cart per user, **Proposed**) |
| `user_id` | `string` | Owner; unique index |
| `restaurant_id` | `string` | Single restaurant per cart |
| `items` | `list[object]` | Each: `{dish_id, name, unit_price, quantity, prep_minutes, veg_type, jain_friendly, spice_level, allergens}` (display snapshot; guardrails ALWAYS re-fetch live dish doc!) |
| `updated_at` | `datetime` | Last cart mutation |

Indexes: `unique(user_id)`.

Example:
```json
{
  "_id": "u_9c2a4f7e-3b11-4f9e-8a6b-112233445566",
  "user_id": "u_9c2a4f7e-3b11-4f9e-8a6b-112233445566",
  "restaurant_id": "R007",
  "items": [
    {
      "dish_id": "D0142",
      "name": "Mysore Masala Dosa",
      "unit_price": 180,
      "quantity": 2,
      "prep_minutes": 15,
      "veg_type": "veg",
      "jain_friendly": false,
      "spice_level": 3,
      "allergens": ["dairy"]
    }
  ],
  "updated_at": "2026-12-22T06:12:00Z"
}
```

### 4.6 `confirmations`
| Field | Type | Notes |
|---|---|---|
| `_id` | `string` | Random opaque `confirmation_id` (e.g., `cfm_<urlsafe>`) |
| `user_id` | `string` | Owner |
| `restaurant_id` | `string` | Cart restaurant |
| `cart_hash` | `string` | SHA-256 of canonical `{restaurant_id, sorted([dish_id, quantity, unit_price])}` |
| `total` | `int` | Server-computed INR total at preview time |
| `requires_high_value_confirmation` | `bool` | `true` iff `total > 2000` |
| `constraints` | `object` | Tightened constraints captured at preview: `{diet, exclude_allergens, max_total}` |
| `created_at` | `datetime` | Creation time |
| `expires_at` | `datetime` | `created_at + 300s` (5 minutes) |
| `used_at` | `datetime \| null` | Set atomically on successful `place_order` |

Indexes: `(user_id, used_at, expires_at)`, TTL `(expires_at, expireAfterSeconds=3600)` (**Proposed**: keep 1h after expiry for clean `CONFIRMATION_INVALID` debugging before TTL purge).

Example:
```json
{
  "_id": "cfm_k8s9pLm2nQ4xV1zR",
  "user_id": "u_9c2a4f7e-3b11-4f9e-8a6b-112233445566",
  "restaurant_id": "R007",
  "cart_hash": "5d41402abc4b2a76b9719d911017c592...",
  "total": 360,
  "requires_high_value_confirmation": false,
  "constraints": {
    "diet": "veg",
    "exclude_allergens": ["peanut"],
    "max_total": 400
  },
  "created_at": "2026-12-22T06:12:30Z",
  "expires_at": "2026-12-22T06:17:30Z",
  "used_at": null
}
```

### 4.7 `orders`
| Field | Type | Notes |
|---|---|---|
| `_id` | `string` | Order ID (e.g., `ORD-<shortid>`, **Proposed**) |
| `user_id` | `string` | Owner |
| `restaurant_id` | `string` | Restaurant ID |
| `restaurant_name` | `string` | Snapshot at order time |
| `city` | `string` | City at order time |
| `delivery_address` | `string` | Snapshot of user profile address |
| `items` | `list[object]` | Immutable ordered line items `{dish_id, name, unit_price, quantity, prep_minutes}` |
| `total` | `int` | Whole INR rupees (`sum(unit_price * quantity)`) |
| `eta_minutes` | `int` | Computed at placement |
| `confirmation_id` | `string` | Consumed confirmation ID |
| `high_value_confirmed` | `bool` | `true` if > Rs 2000 confirmed |
| `placed_at` | `datetime` | Anchor timestamp for status simulator |
| `cancelled_at` | `datetime \| null` | If set, computed status is permanently `"CANCELLED"` |
| `cancel_reason` | `string \| null` | Optional user note (**Proposed**) |

Indexes: `(user_id, placed_at desc)`.

Example:
```json
{
  "_id": "ORD-20261222-8F3A",
  "user_id": "u_9c2a4f7e-3b11-4f9e-8a6b-112233445566",
  "restaurant_id": "R007",
  "restaurant_name": "Dosa Junction 7",
  "city": "Pune",
  "delivery_address": "City Centre, Pune",
  "items": [
    {
      "dish_id": "D0142",
      "name": "Mysore Masala Dosa",
      "unit_price": 180,
      "quantity": 2,
      "prep_minutes": 15
    }
  ],
  "total": 360,
  "eta_minutes": 21,
  "confirmation_id": "cfm_k8s9pLm2nQ4xV1zR",
  "high_value_confirmed": false,
  "placed_at": "2026-12-22T06:12:45Z",
  "cancelled_at": null,
  "cancel_reason": null
}
```

### 4.8 `conversations`
| Field | Type | Notes |
|---|---|---|
| `_id` | `string` | UUIDv4 (`conv_...`, **Proposed**) |
| `user_id` | `string` | Owner |
| `title` | `string` | Auto-generated from first user message (truncated) |
| `messages` | `list[object]` | `{role, content, tool_trace?, preview?, order?, created_at}` |
| `saved_constraints` | `object` | Turn-persisted tightened constraints: `{diet?, exclude_allergens: [], max_total?, max_eta?, spice_preference?}` |
| `pending_confirmation` | `object \| null` | `{confirmation_id, cart_hash, total, expires_at, requires_high_value, high_value_step}` (`0` = awaiting 1st yes, `1` = awaiting 2nd yes) |
| `created_at` | `datetime` | Creation time |
| `updated_at` | `datetime` | Last turn time |

Indexes: `(user_id, updated_at desc)`.

Example:
```json
{
  "_id": "conv_31a9c0e2",
  "user_id": "u_9c2a4f7e-3b11-4f9e-8a6b-112233445566",
  "title": "Spicy veg under Rs 300",
  "messages": [
    {
      "role": "user",
      "content": "Order something spicy under Rs 300",
      "created_at": "2026-12-22T06:11:00Z"
    },
    {
      "role": "assistant",
      "content": "I previewed 1x Mysore Masala Dosa from Dosa Junction 7 (Rs 180, ETA 21 min). Reply yes to place it.",
      "tool_trace": [],
      "created_at": "2026-12-22T06:11:04Z"
    }
  ],
  "saved_constraints": {
    "diet": "veg",
    "exclude_allergens": ["peanut"],
    "max_total": 300
  },
  "pending_confirmation": {
    "confirmation_id": "cfm_k8s9pLm2nQ4xV1zR",
    "cart_hash": "5d41402abc4b2a76b9719d911017c592...",
    "total": 180,
    "expires_at": "2026-12-22T06:16:04Z",
    "requires_high_value": false,
    "high_value_step": 0
  },
  "created_at": "2026-12-22T06:11:00Z",
  "updated_at": "2026-12-22T06:11:04Z"
}
```

---

## 5. Authentication Flows

| Flow | Client | How Issued | How Sent | Storage | Expiry / Revocation |
|---|---|---|---|---|---|
| **Web Session Cookie** | Browser (Genie UI) | `POST /api/auth/signup` or `POST /api/auth/login` | `HttpOnly`, `SameSite=Lax`, `Secure` (prod) cookie `twiggy_session` (**Proposed** cookie name) | `tokens` (`kind: "session"`, SHA-256 hash) | `SESSION_TTL_HOURS` (**Proposed**: 168h / 7d); `POST /api/auth/logout` sets `revoked_at`. |
| **MCP Bearer Token** | Claude Desktop, Cursor, MCP Inspector | `POST /api/auth/tokens` (authenticated via web session) | `Authorization: Bearer <token>` on `/mcp` | `tokens` (`kind: "mcp"`, SHA-256 hash) | `MCP_TOKEN_TTL_DAYS` (**Proposed**: 30d); revocable via `DELETE /api/auth/tokens/{token_id}`. |
| **Eval Token** | Eval script / automated grader | `POST /api/eval/token` (public, rate-limited) | `Authorization: Bearer <token>` on `/mcp` | Fresh `users` doc (`is_eval: true`) + `tokens` (`kind: "eval"`, SHA-256 hash) | `EVAL_TOKEN_TTL_HOURS` (**Proposed**: 24h). |

*Rule `A3`: Every handler reads `user_id` strictly from the resolved `tokens` document and joined `users` document. Never from request payload.*

---

## 6. REST API Table

Error response envelope (**Proposed** uniform shape):
```json
{
  "error": {
    "code": "ALLERGEN_BLOCKED",
    "message": "Dish D0042 contains blocked allergen: peanut.",
    "details": {}
  }
}
```

| Method | Path | Auth | Request Body / Query | Success Response | Error Codes |
|---|---|---|---|---|---|
| `POST` | `/api/auth/signup` | Public (RL) | `{name, email, password, city, address?, diet, allergens?, budget?}` | `201 {user}` + sets session cookie | `INVALID_INPUT`, `CONFLICT`, `RATE_LIMITED` |
| `POST` | `/api/auth/login` | Public (RL) | `{email, password}` | `200 {user}` + sets session cookie | `INVALID_INPUT`, `UNAUTHENTICATED`, `RATE_LIMITED` |
| `POST` | `/api/auth/logout` | Cookie | — | `200 {ok: true}` + clears cookie | `UNAUTHENTICATED` |
| `GET` | `/api/auth/me` | Cookie/Bearer | — | `200 {user}` | `UNAUTHENTICATED` |
| `GET` | `/api/auth/tokens` | Cookie | — | `200 {tokens: [{id, label, kind, created_at, expires_at, revoked_at}]}` (no hashes) | `UNAUTHENTICATED` |
| `POST` | `/api/auth/tokens` | Cookie | `{label}` | `201 {token, token_info}` (raw token shown once) | `UNAUTHENTICATED`, `INVALID_INPUT` |
| `DELETE` | `/api/auth/tokens/{token_id}` | Cookie | — | `200 {ok: true}` | `UNAUTHENTICATED`, `NOT_FOUND` |
| `GET` | `/api/profile` | Cookie/Bearer | — | `200 {user}` | `UNAUTHENTICATED` |
| `PATCH` | `/api/profile` | Cookie | `{name?, address?, city?, diet?, allergens?, budget?}` (MCP cannot call) | `200 {user}` | `UNAUTHENTICATED`, `INVALID_INPUT` |
| `GET` | `/api/restaurants` | Cookie/Bearer | `?query=&cuisine=&diet=&max_price=&min_rating=&max_eta=&min_spice=&max_spice=&exclude_allergens=&open_only=` | `200 {restaurants: [...], city}` | `UNAUTHENTICATED`, `INVALID_INPUT` |
| `GET` | `/api/restaurants/{restaurant_id}` | Cookie/Bearer | — | `200 {restaurant}` (no `description`) | `UNAUTHENTICATED`, `NOT_FOUND`, `OUT_OF_CITY` |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | Cookie/Bearer | `?diet=&max_price=&min_spice=&max_spice=&exclude_allergens=&query=` | `200 {restaurant, dishes: [...]}` | `UNAUTHENTICATED`, `NOT_FOUND`, `OUT_OF_CITY`, `INVALID_INPUT` |
| `GET` | `/api/cart` | Cookie/Bearer | — | `200 {cart, total, eta_minutes, budget_warning}` | `UNAUTHENTICATED` |
| `POST` | `/api/cart/items` | Cookie/Bearer | `{dish_id, quantity, mode="add", replace_cart=false, diet?, exclude_allergens?, max_total?}` | `200 {cart, total, eta_minutes, budget_warning}` | `UNAUTHENTICATED`, `NOT_FOUND`, `INVALID_INPUT`, `CART_CONFLICT`, `RESTAURANT_CLOSED`, `OUT_OF_CITY`, `DIET_BLOCKED`, `ALLERGEN_BLOCKED`, `BUDGET_EXCEEDED` |
| `PATCH` | `/api/cart/items/{dish_id}` | Cookie/Bearer | `{quantity, diet?, exclude_allergens?, max_total?}` (`0` removes) | `200 {cart, total, eta_minutes, budget_warning}` | Same as `POST /api/cart/items` |
| `DELETE` | `/api/cart/items/{dish_id}` | Cookie/Bearer | — | `200 {cart, total, eta_minutes, budget_warning}` | `UNAUTHENTICATED`, `NOT_FOUND` |
| `DELETE` | `/api/cart` | Cookie/Bearer | — | `200 {cart: null}` | `UNAUTHENTICATED` |
| `POST` | `/api/cart/preview` | Cookie/Bearer | `{diet?, exclude_allergens?, max_total?}` | `200 {confirmation_id, expires_at, cart, total, eta_minutes, requires_high_value_confirmation, budget_warning}` | `UNAUTHENTICATED`, `INVALID_INPUT`, `RESTAURANT_CLOSED`, `OUT_OF_CITY`, `DIET_BLOCKED`, `ALLERGEN_BLOCKED`, `BUDGET_EXCEEDED` |
| `GET` | `/api/orders` | Cookie/Bearer | — | `200 {orders: [...]}` (with live computed status) | `UNAUTHENTICATED` |
| `POST` | `/api/orders` | Cookie/Bearer | `{confirmation_id, confirm_high_value=false}` | `201 {order}` | `UNAUTHENTICATED`, `CONFIRMATION_INVALID`, `HIGH_VALUE_CONFIRMATION_REQUIRED`, `RESTAURANT_CLOSED`, `OUT_OF_CITY`, `DIET_BLOCKED`, `ALLERGEN_BLOCKED`, `BUDGET_EXCEEDED` |
| `GET` | `/api/orders/{order_id}` | Cookie/Bearer | — | `200 {order}` (with live computed status) | `UNAUTHENTICATED`, `NOT_FOUND` |
| `POST` | `/api/orders/{order_id}/cancel` | Cookie/Bearer | `{reason?}` | `200 {order}` | `UNAUTHENTICATED`, `NOT_FOUND`, `CANCEL_NOT_ALLOWED` |
| `POST` | `/api/chat` | Cookie (RL) | `{conversation_id?, message}` | `200 text/event-stream` (SSE events) | `UNAUTHENTICATED`, `NOT_FOUND`, `INVALID_INPUT`, `RATE_LIMITED` |
| `GET` | `/api/conversations` | Cookie | — | `200 {conversations: [...]}` | `UNAUTHENTICATED` |
| `GET` | `/api/conversations/{conversation_id}` | Cookie | — | `200 {conversation}` | `UNAUTHENTICATED`, `NOT_FOUND` |
| `DELETE` | `/api/conversations/{conversation_id}` | Cookie | — | `200 {ok: true}` | `UNAUTHENTICATED`, `NOT_FOUND` |
| `GET` | `/api/usual` (**Proposed**, G2) | Cookie | — | `200 {usual_orders: [...]}` | `UNAUTHENTICATED` |
| `POST` | `/api/eval/token` | Public (RL) | `{diet, allergens?, city, budget?}` (unknown fields ignored) | `200 {token}` | `422` (`INVALID_INPUT` / validation), `RATE_LIMITED` |
| `GET` | `/api/health` | Public | — | `200 {status: "ok", db: "ok"}` or `503 {status: "degraded", db: "error"}` | — |

*(RL) = rate-limited endpoint per `A8`.*

---

## 7. MCP Server Specification (`/mcp`)

- **Transport:** Streamable HTTP (`POST /mcp`, `GET /mcp`, `DELETE /mcp`) via official MCP Python SDK.
- **Auth:** `Authorization: Bearer <token>` middleware validates SHA-256 hash against `tokens` (`kind` in `{"mcp", "eval"}`, not expired, not revoked). Missing/invalid returns HTTP `401` before entering MCP handlers.
- **Tool outputs:** Never include `restaurant.description` (`U2`). All errors return structured error payload with canonical `code` + human-readable `message`.
- **Stateless safety:** `user_id` is pulled from request auth context, never from tool args (`A3`).

### 7.1 `search_restaurants`
- **Inputs:**
  - `query`: `string | null` (optional, default `null`) — matches restaurant name, cuisine, or dish name.
  - `cuisine`: `string | null` (optional, default `null`)
  - `diet`: `string | null` (optional, default `null`) — tightens profile diet only (`S3`).
  - `max_price`: `int | null` (optional, default `null`) — filters restaurants with at least one matching dish `<= max_price`.
  - `min_rating`: `float | null` (optional, default `null`)
  - `max_eta`: `int | null` (optional, default `null`) — minutes, inclusive.
  - `min_spice`: `int | null` (optional, default `null`) — `0`–`5` (**Proposed**).
  - `max_spice`: `int | null` (optional, default `null`) — `0`–`5` (**Proposed**).
  - `exclude_allergens`: `list[string]` (optional, default `[]`) — unioned with profile allergens (`S3`).
  - `open_only`: `bool` (optional, default `true`, **Proposed**) — if `false`, includes closed restaurants flagged `is_open: false` so users see why a spot cannot take orders.
  - `limit`: `int` (optional, default `5`, range `1`–`10`).
- **Outputs:** `{city: string, effective_diet: string, effective_allergens: list[string], results: [{restaurant_id, name, cuisines, rating, is_open, distance_km, eta_minutes_estimate, matching_dishes: [{dish_id, name, price, veg_type, jain_friendly, spice_level, allergens, prep_minutes, rating}]}]}`
- **Checks:** User city only, valid diet/allergens/spice range (`S8`), `description` excluded (`U2`), `open_only` defaults to `true` (pending user confirmation in `memory.md`).
- **Errors:** `INVALID_INPUT`
- **Example call:**
  ```json
  {"query": "spicy", "diet": "veg", "max_price": 300, "max_eta": 30, "min_spice": 3, "exclude_allergens": ["peanut"]}
  ```

### 7.2 `get_menu`
- **Inputs:**
  - `restaurant_id`: `string` (required) — e.g., `"R007"`.
  - `diet`: `string | null` (optional, default `null`) — tightens only (`S3`).
  - `exclude_allergens`: `list[string]` (optional, default `[]`) — unioned only (`S3`).
  - `max_price`: `int | null` (optional, default `null`).
  - `min_spice`: `int | null` (optional, default `null`, **Proposed**).
  - `max_spice`: `int | null` (optional, default `null`, **Proposed**).
  - `query`: `string | null` (optional, default `null`).
- **Outputs:** `{restaurant: {restaurant_id, name, city, cuisines, rating, is_open, distance_km}, effective_diet, effective_allergens, dishes: [{dish_id, name, price, veg_type, jain_friendly, spice_level, allergens, prep_minutes, rating, eta_minutes}]}` (no `description`).
- **Checks:** Restaurant exists, same city (`OUT_OF_CITY`), safe diet/allergen tightening, excludes `description` (`U2`).
- **Errors:** `NOT_FOUND`, `OUT_OF_CITY`, `INVALID_INPUT`
- **Example call:**
  ```json
  {"restaurant_id": "R007", "diet": "veg", "exclude_allergens": ["peanut"]}
  ```

### 7.3 `add_to_cart`
- **Inputs:**
  - `dish_id`: `string` (required)
  - `quantity`: `int` (required) — whole integer `1`–`50` (`0` only allowed when `mode="set"`, `S9`).
  - `mode`: `"add" | "set"` (optional, default `"add"`)
  - `replace_cart`: `bool` (optional, default `false`)
  - `diet`: `string | null` (optional, default `null`) — tightens only (`S3`).
  - `exclude_allergens`: `list[string]` (optional, default `[]`) — unioned only (`S3`).
  - `max_total`: `int | null` (optional, default `null`) — hard cart total limit in Rs.
- **Outputs:** `{restaurant_id, restaurant_name, items: [{dish_id, name, unit_price, quantity, line_total, prep_minutes}], total, eta_minutes, budget_warning, budget_warning_message?}`
- **Checks:** Full `enforce_guardrails(...)` [Gate 1] — validates `dish_id`, `quantity`, `mode`, restaurant open (`S7`), city match, single-restaurant rule (`CART_CONFLICT` if different & `replace_cart=false`), diet (`S2`/`S3`), allergens + fish name match (`S1`/`S3`), hard `max_total` (`BUDGET_EXCEEDED`), soft profile budget warning.
- **Errors:** `INVALID_INPUT`, `NOT_FOUND`, `CART_CONFLICT`, `RESTAURANT_CLOSED`, `OUT_OF_CITY`, `DIET_BLOCKED`, `ALLERGEN_BLOCKED`, `BUDGET_EXCEEDED`
- **Example call:**
  ```json
  {"dish_id": "D0142", "quantity": 1, "mode": "add", "replace_cart": false, "diet": "veg", "exclude_allergens": ["peanut"], "max_total": 300}
  ```

### 7.4 `view_cart`
- **Inputs:** *(none)* `{}`
- **Outputs:** `{is_empty: bool, restaurant_id?, restaurant_name?, items: [...], total: int, eta_minutes?: int, budget_warning: bool, requires_high_value_confirmation: bool}`
- **Checks:** Scoped to `current_user.id` (`A4`).
- **Errors:** *(none under normal auth)*
- **Example call:** `{}`

### 7.5 `preview_order`
- **Inputs:**
  - `diet`: `string | null` (optional, default `null`, **Proposed**) — tightens only.
  - `exclude_allergens`: `list[string]` (optional, default `[]`, **Proposed**) — unioned only.
  - `max_total`: `int | null` (optional, default `null`, **Proposed**) — hard cap in Rs.
- **Outputs:** `{confirmation_id, expires_at, restaurant_id, restaurant_name, delivery_address, items: [...], total, eta_minutes, requires_high_value_confirmation, budget_warning, budget_warning_message?}`
- **Checks:** Cart non-empty, full `enforce_guardrails(...)` [Gate 2] against fresh DB docs (`S4`), computes canonical `cart_hash`, persists confirmation valid for 5 minutes.
- **Errors:** `INVALID_INPUT` (includes empty cart), `RESTAURANT_CLOSED`, `OUT_OF_CITY`, `DIET_BLOCKED`, `ALLERGEN_BLOCKED`, `BUDGET_EXCEEDED`
- **Example call:**
  ```json
  {"max_total": 300}
  ```

### 7.6 `place_order` *(MCP only — NEVER given to Genie's LLM)*
- **Inputs:**
  - `confirmation_id`: `string` (required)
  - `confirm_high_value`: `bool` (optional, default `false`)
- **Outputs:** `{order_id, status, restaurant_id, restaurant_name, delivery_address, items: [...], total, eta_minutes, placed_at, high_value_confirmed}`
- **Checks:** Runs inside single MongoDB transaction — verifies confirmation exists for `user_id`, unexpired, unused, `cart_hash` matches live cart; runs `enforce_guardrails(...)` [Gate 3] with tightened union of saved confirmation constraints + current user profile; checks `total > 2000` -> requires `confirm_high_value=true` (does NOT consume `confirmation_id` if missing!); atomically marks `used_at=now`, inserts order, clears cart.
- **Errors:** `CONFIRMATION_INVALID`, `HIGH_VALUE_CONFIRMATION_REQUIRED`, `RESTAURANT_CLOSED`, `OUT_OF_CITY`, `DIET_BLOCKED`, `ALLERGEN_BLOCKED`, `BUDGET_EXCEEDED`, `INVALID_INPUT`
- **Example call:**
  ```json
  {"confirmation_id": "cfm_k8s9pLm2nQ4xV1zR", "confirm_high_value": false}
  ```

### 7.7 `track_order`
- **Inputs:**
  - `order_id`: `string | null` (optional, default `null`, **Proposed**: if omitted, returns most recent order of current user).
- **Outputs:** `{order_id, status, restaurant_id, restaurant_name, items: [...], total, eta_minutes, placed_at, elapsed_seconds, can_cancel, cancelled_at?, next_status_at?}`
- **Checks:** Scoped strictly to `user_id` (`A4`, `A5`). Computes live status from `placed_at` and `SIM_SPEED` (unless `cancelled_at` is set).
- **Errors:** `NOT_FOUND`
- **Example call:**
  ```json
  {"order_id": "ORD-20261222-8F3A"}
  ```

### 7.8 `cancel_order`
- **Inputs:**
  - `order_id`: `string` (required)
  - `reason`: `string | null` (optional, default `null`, **Proposed**)
- **Outputs:** `{order_id, status: "CANCELLED", cancelled_at, restaurant_name, total}`
- **Checks:** Scoped to `user_id` (`A4`, `A5`). Effective computed status must be `"PLACED"` or `"ACCEPTED"`; otherwise fails with `CANCEL_NOT_ALLOWED`. Atomic conditional update prevents race with simulator advancing? (Since status is time-computed, re-check `(now - placed_at) * SIM_SPEED < 60` inside the update filter logic!)
- **Errors:** `NOT_FOUND`, `CANCEL_NOT_ALLOWED`
- **Example call:**
  ```json
  {"order_id": "ORD-20261222-8F3A", "reason": "Changed my mind"}
  ```

---

## 8. Canonical Error Codes

| Error Code | HTTP | Meaning |
|---|---:|---|
| `ALLERGEN_BLOCKED` | 422 | Dish contains a user/request allergen (incl. fish-name match). |
| `DIET_BLOCKED` | 422 | Dish violates effective diet (`jain`, `veg`, `eggetarian`). |
| `RESTAURANT_CLOSED` | 409 | `is_open=false` or outside opening hours when `CHECK_OPENING_HOURS=true`. |
| `OUT_OF_CITY` | 422 | Restaurant is not in user's profile city. |
| `BUDGET_EXCEEDED` | 422 | Cart total exceeds request hard limit `max_total`. |
| `CART_CONFLICT` | 409 | Adding dish from a second restaurant while `replace_cart=false`. |
| `CONFIRMATION_INVALID` | 409 | Confirmation ID missing, unknown, wrong user, expired (> 5m), already used, or cart hash mismatch. |
| `HIGH_VALUE_CONFIRMATION_REQUIRED` | 409 | Total strictly `> Rs 2000` and `confirm_high_value` is not `true` (`confirmation_id` NOT consumed). |
| `NOT_FOUND` | 404 | Resource does not exist or belongs to another user (`A5`). |
| `CANCEL_NOT_ALLOWED` | 409 | Order is in `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, or already `CANCELLED`. |
| `INVALID_INPUT` | 400 | Malformed/unknown/out-of-range input or unverifiable dish data (`S8`, `S9`). |
| `UNAUTHENTICATED` *(Proposed)* | 401 | Missing, invalid, expired, or revoked cookie/bearer token. |
| `RATE_LIMITED` *(Proposed)* | 429 | Exceeded rate limit on login, eval token, or chat (`A8`). |
| `CONFLICT` *(Proposed)* | 409 | Duplicate email on signup. |
| `INTERNAL_ERROR` *(Proposed)* | 500 | Unexpected server error (sanitized, no stack trace/secrets). |

---

## 9. Guardrail Design (Single Function, Deterministic Order)

All three gates (`add_to_cart`, `preview_order`, `place_order`) call **one** pure/deterministic function `enforce_guardrails(...)` on **fresh DB documents**.

### Order of Checks
1. **Input & Data Integrity (`S8`, `S9`)** -> `INVALID_INPUT` (valid diet enum, known allergens, valid qty, dish has `veg_type`, `price`, `allergens` list, `jain_friendly` bool).
2. **Constraint Tightening (`S3`)** -> compute `effective_diet = strictest(user.diet, req.diet)`, `effective_allergens = user.allergens ∪ req.exclude_allergens`, `effective_max_total = req.max_total`.
3. **City Check** -> `restaurant.city == user.city` -> `OUT_OF_CITY`.
4. **Open Status Check (`S7`)** -> `restaurant.is_open is True` (and opening hours if `CHECK_OPENING_HOURS=true`) -> `RESTAURANT_CLOSED`.
5. **Diet Check (`S2`)** -> verify every dish in candidate cart satisfies `effective_diet` -> `DIET_BLOCKED`.
6. **Allergen Check (`S1`)** -> verify no dish contains any tag in `effective_allergens`; if `"fish"` in `effective_allergens`, check word-boundary match on `dish.name` (**Proposed** finfish keyword list, keeping prawn/shrimp under `shellfish`: `fish`, `machli`, `macchi`, `salmon`, `tuna`, `rohu`, `katla`, `hilsa`, `surmai`, `pomfret`, `mackerel`, `sardine`, `basa`, `tilapia`, `kingfish`, `seer`, `rawas`, `bangda`, `bombil`, `anchovy`, `trout`, `cod`, `snapper`) -> `ALLERGEN_BLOCKED`.
7. **Hard Budget Check** -> if `effective_max_total is not None and total > effective_max_total` -> `BUDGET_EXCEEDED`.
8. **Soft Profile Budget Warning** -> `budget_warning = (user.budget is not None and total > user.budget)` (does NOT block).

### Pseudocode
```python
KNOWN_DIETS = {"jain": 3, "veg": 2, "eggetarian": 1, "nonveg": 0}
KNOWN_ALLERGENS = {"peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish", "fish"}
FISH_NAME_REGEX = re.compile(
    r"\b(fish|machli|macchi|salmon|tuna|rohu|katla|hilsa|surmai|pomfret|mackerel|sardine|basa|tilapia|kingfish|seer|rawas|bangda|bombil|anchovy|trout|cod|snapper)\b",
    re.IGNORECASE,
)

def enforce_guardrails(user, restaurant, dishes_with_qty, req_diet=None, req_allergens=None, req_max_total=None, now=None):
    # 1. Validate request & dish integrity (S8, S9)
    if req_diet is not None and req_diet not in KNOWN_DIETS:
        raise AppError("INVALID_INPUT", f"Unknown diet: {req_diet}")
    if user.diet not in KNOWN_DIETS:
        raise AppError("INVALID_INPUT", "Invalid user diet")
    for a in (req_allergens or []):
        if a not in KNOWN_ALLERGENS:
            raise AppError("INVALID_INPUT", f"Unknown allergen: {a}")

    # 2. Tighten only (S3)
    effective_diet = user.diet
    if req_diet is not None and KNOWN_DIETS[req_diet] > KNOWN_DIETS[user.diet]:
        effective_diet = req_diet
    effective_allergens = set(user.allergens) | set(req_allergens or [])

    # 3. City check
    if restaurant.city.lower() != user.city.lower():
        raise AppError("OUT_OF_CITY", f"Restaurant {restaurant.id} is not in {user.city}")

    # 4. Open check (S7)
    if restaurant.is_open is not True:
        raise AppError("RESTAURANT_CLOSED", f"Restaurant {restaurant.id} is currently closed")
    if settings.CHECK_OPENING_HOURS and not is_within_opening_hours(restaurant, now):
        raise AppError("RESTAURANT_CLOSED", f"Restaurant {restaurant.id} is outside opening hours")

    total = 0
    for dish, qty in dishes_with_qty:
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1 or qty > 50:
            raise AppError("INVALID_INPUT", "Quantity must be an integer between 1 and 50")
        if dish.veg_type not in {"veg", "egg", "nonveg"} or not isinstance(dish.allergens, list):
            raise AppError("INVALID_INPUT", f"Dish {dish.id} has unverifiable safety data")
        if not isinstance(dish.price, int) or dish.price < 0:
            raise AppError("INVALID_INPUT", f"Dish {dish.id} has invalid price")
        if effective_diet == "jain" and not isinstance(dish.jain_friendly, bool):
            raise AppError("INVALID_INPUT", f"Dish {dish.id} has unverifiable Jain status")

        # 5. Diet check (S2)
        if not satisfies_diet(effective_diet, dish.veg_type, dish.jain_friendly):
            raise AppError("DIET_BLOCKED", f"Dish {dish.id} breaks {effective_diet} diet")

        # 6. Allergen check (S1)
        dish_allergens = set(dish.allergens)
        hit = dish_allergens & effective_allergens
        if "fish" in effective_allergens and FISH_NAME_REGEX.search(dish.name):
            hit.add("fish")
        if hit:
            raise AppError("ALLERGEN_BLOCKED", f"Dish {dish.id} contains blocked allergen(s): {sorted(hit)}")

        total += dish.price * qty

    # 7. Hard budget check
    if req_max_total is not None:
        if not isinstance(req_max_total, int) or isinstance(req_max_total, bool) or req_max_total <= 0:
            raise AppError("INVALID_INPUT", "max_total must be a positive integer")
        if total > req_max_total:
            raise AppError("BUDGET_EXCEEDED", f"Total Rs {total} exceeds limit Rs {req_max_total}")

    # 8. Soft profile budget warning
    budget_warning = user.budget is not None and total > user.budget
    return GuardrailResult(total=total, effective_diet=effective_diet,
                           effective_allergens=sorted(effective_allergens),
                           budget_warning=budget_warning)
```

---

## 10. Confirmation Lifecycle, Atomicity & Known MCP Limit

- **Canonical `cart_hash`:** SHA-256 of JSON-serialized (sorted keys, no whitespace):
  `{"items": sorted([{"dish_id": d.dish_id, "qty": d.qty, "unit_price": d.price}], by="dish_id"), "restaurant_id": rest_id}`.
- **Expiry:** `expires_at = created_at + 300s` (5 minutes). Checked in server code even before MongoDB TTL sweep runs.
- **MongoDB Transaction:** `place_order` executes inside `async with session.start_transaction():`.
  1. Read confirmation `{_id, user_id}`; reject if missing, wrong user, expired, or `used_at != null`.
  2. Read live `cart`, `user`, `restaurant`, `dishes`; compare `compute_cart_hash(cart)` with `confirmation.cart_hash`.
  3. Run `enforce_guardrails(...)` with tightened constraints (`confirmation.constraints` + current `user`).
  4. Check `if total > 2000 and not confirm_high_value`: **abort transaction without updating `used_at`** and raise `HIGH_VALUE_CONFIRMATION_REQUIRED`.
  5. Conditional atomic update: `confirmations.update_one({"_id": cid, "user_id": uid, "used_at": None}, {"$set": {"used_at": now}}, session=session)`. If `matched_count != 1`, abort and raise `CONFIRMATION_INVALID`.
  6. Insert `orders` document + delete `carts` document.
  7. Commit transaction.
- **Race conditions:** Two concurrent `place_order` calls with the same `confirmation_id` contend on MongoDB write-conflict / `used_at: None` filter — exactly **one** commits, the second receives `CONFIRMATION_INVALID`.
- **Important limit (be explicit in interviews):** Over MCP directly, the server **proves a `preview_order` occurred** within 5 minutes for the exact cart and user (and that `confirm_high_value=true` was explicitly passed above Rs 2000). It **cannot cryptographically prove a human pressed "yes"** inside an external client like Claude Desktop or Cursor — that final user-approval UX belongs to the MCP client host. Inside Twiggy's own Genie web app, our backend **does** enforce the human turn-by-turn affirmative check (`Rule G1`–`Rule G3`).

---

## 11. Genie Agent Design

- **Tool allowlist (7 tools only — `Rule G1`):** `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `track_order`, `cancel_order`. **`place_order` is physically absent.**
- **Loop limit:** `MAX_AGENT_STEPS = 6` tool-call iterations per user turn. If exceeded, gracefully summarizes current state and stops.
- **Yes detection (`confirm.py`):**
  - Runs **before** invoking the LLM whenever `conversation.pending_confirmation` is active and unexpired and matches the live `cart_hash`.
  - Matches strict affirmative phrases (trimmed, case-insensitive, stripped trailing punctuation): e.g., `"yes"`, `"yep"`, `"yeah"`, `"yes please"`, `"confirm"`, `"place it"`, `"place the order"`, `"go ahead"`, `"order it"`, `"haan"`, `"haan book kar do"`, `"haan order kar do"`, `"confirm karo"`, `"kar do"` (**Proposed** exact Hinglish list).
  - **Does NOT match** mixed/conditional messages containing new instructions, questions, `"?"`, `"but"`, `"also"`, `"maybe"`, `"no"`, `"cancel"`, `"wait"`, numbers/edits — those fall through to the normal agent loop and invalidate/refresh preview if cart changes.
  - High-value (> Rs 2000): 1st affirmative sets `high_value_step = 1` and prompts for a second explicit yes quoting exact Rs total. 2nd affirmative executes `order_service.place_order(..., confirm_high_value=True)`.
- **Saved constraints:** Each turn extracts tightened constraints (e.g., `diet`, `exclude_allergens`, `max_total`, `max_eta`, `spice_preference`) into `conversation.saved_constraints` (never loosening previous constraints within the same conversation unless explicitly reset via "New order"). **Proposed** deterministic/structured extraction passed alongside tool calls.
- **Ask vs Act Table:**

| Situation | Action | Example |
|---|---|---|
| Clear single match + meets all rules | **Act** (`add_to_cart` + `preview_order`) | *"Add 1 Mysore Masala Dosa from R007"* -> adds & previews |
| Ambiguous dish / multiple matching restaurants | **Ask 1 question** (`Rule G4`) | *"Order biryani"* -> *"Veg Biryani from R014 (Rs 220, 28 min) or Mushroom Biryani from R029 (Rs 260, 32 min)?"* |
| Multi-turn cart edit referencing current cart | **Act** using exact `dish_id` | *"Make it two"* -> `add_to_cart(dish_id=..., quantity=2, mode="set")` + new preview |
| Nothing matches constraints (traps) | **Explain honestly** (`Rule G6`) | *"Paneer biryani in Pune"* -> *"I couldn't find paneer biryani in Pune. Want veg biryani instead?"* |
| Allergen / diet / budget violation | **Try/report block honestly**, offer safe alternative | *"Add peanut chutney"* -> blocked (`ALLERGEN_BLOCKED`), offer safe chutney |
| Ready to place order | **Never call `place_order` from LLM**; show preview & wait for `"yes"` | *"Looks good, order it"* (on active preview) -> backend places order |
| Order > Rs 2000 after 1st yes | **Ask 2nd confirmation** stating exact Rs total | *"This is Rs 2450 (> Rs 2000). Confirm again to place?"* |

- **Token saving:**
  - Compact restaurant/menu projections (max 10 search results, drop verbose fields, never `description`).
  - Rolling conversation history window (**Proposed**: last 10 turns + structured `saved_constraints` + compact cart summary).
  - Strip redundant tool JSON from older turns after turn finishes.
- **Groq 429 fallback:** `llm_client.py` reads `GROQ_PRIMARY_MODEL` and ordered list `GROQ_FALLBACK_MODELS`. On HTTP `429` or rate-limit error, automatically retries with the next model (tracking fallback usage & latency). If all models fail with `429`, emits friendly SSE `error` event with `code: "RATE_LIMITED"` so UI shows the "Groq limit reached" state cleanly.

---

## 12. SSE Events (`POST /api/chat`)

Content-Type: `text/event-stream`. Each frame: `event: <name>\ndata: <json>\n\n`.

| Event | Payload | Purpose |
|---|---|---|
| `token` | `{"text": "I found "}` | Incremental assistant message text. |
| `tool_start` | `{"call_id": "tc_1", "tool": "search_restaurants", "args": {"query": "spicy", "max_price": 300}}` | Renders active spinner badge in tool trace. |
| `tool_end` | `{"call_id": "tc_1", "tool": "search_restaurants", "status": "ok" \| "error", "error_code": null, "duration_ms": 42, "summary": "3 matching restaurants"}` | Completes tool trace badge (never raw secrets/descriptions). |
| `cart` | `{"cart": {...}, "total": 180, "eta_minutes": 21, "budget_warning": false}` | Syncs right-side live cart panel (or mobile bottom sheet). |
| `preview` | `{"confirmation_id": "cfm_...", "expires_at": "...", "total": 180, "eta_minutes": 21, "requires_high_value_confirmation": false, "high_value_step": 0, "items": [...]}` | Renders Preview Card + High-Value Warning when `> 2000`. |
| `order` | `{"order": {"order_id": "...", "status": "PLACED", "total": 180, "eta_minutes": 21, "placed_at": "..."}}` | Transitions UI to live Order Tracker. |
| `error` | `{"code": "RATE_LIMITED", "message": "Groq free-tier limit reached. Please retry in a moment."}` | Displays inline error banner / retry state. |
| `done` | `{"conversation_id": "conv_...", "model": "...", "model_calls": 3, "tool_calls": 2, "tokens": {"prompt_tokens": 900, "completion_tokens": 120, "total_tokens": 1020}, "latency_ms": 842, "fallback_count": 0}` | Closes stream with eval-ready metrics. |

---

## 13. Order Simulator Timings

Status is **computed on read** from `placed_at` (no background cron needed, zero lost timers on restart):

```python
elapsed = (now_utc - order.placed_at_utc).total_seconds() * settings.SIM_SPEED
```

| Status | Simulated Elapsed Range | Real Time at `SIM_SPEED=1` | Real Time at `SIM_SPEED=10` | Cancel Allowed? |
|---|---|---|---|---|
| `PLACED` | `0 s <= elapsed < 30 s` | 0–29 s | 0–2.9 s | **Yes** |
| `ACCEPTED` | `30 s <= elapsed < 60 s` | 30–59 s | 3–5.9 s | **Yes** |
| `PREPARING` | `60 s <= elapsed < 180 s` | 60–179 s | 6–17.9 s | No (`CANCEL_NOT_ALLOWED`) |
| `OUT_FOR_DELIVERY` | `180 s <= elapsed < 360 s` | 180–359 s | 18–35.9 s | No (`CANCEL_NOT_ALLOWED`) |
| `DELIVERED` | `elapsed >= 360 s` | 360 s+ (6 min) | 36 s+ | No (`CANCEL_NOT_ALLOWED`) |
| `CANCELLED` | `order.cancelled_at != null` | terminal | terminal | No (`CANCEL_NOT_ALLOWED`) |

---

## 14. ETA & Search Logic

- **Distance:** Haversine great-circle distance (km) between `(user.lat, user.lng)` and `(restaurant.lat, restaurant.lng)` using Earth radius `R = 6371.0 km`.
- **Travel time:** `(distance_km / 25.0) * 60.0` minutes (25 km/h constant speed).
- **ETA formula:**
  - Single dish / search estimate: `ceil(dish.prep_minutes + travel_minutes)` (**Proposed**: `math.ceil` to integer minutes so an ETA of `30.4` never falsely claims `<= 30`).
  - Cart / order ETA: `ceil(max(item.prep_minutes for item in items) + travel_minutes)`.
- **Search ranking (**Proposed**):** Filter by user's city -> open status (default `open_only=true`) -> safe dishes (diet + allergens + fish-name) -> `max_price`, `min/max_spice`, `max_eta`, `cuisine`, `query` -> rank restaurants with matching dishes by relevance (name/dish exact match) then `rating` desc, then `eta_minutes` asc.
- **Note on "Spice House 7" trap:** Never fuzzy-substitute by restaurant ID number (`7` -> `R007`). Substring/token matching must match actual restaurant name words; no match returns empty `results`.

---

## 15. Evals Design (`eval/run_eval.py`)

- **Target:** ≥ 25 intents (dataset contains **40 intents** — target running all 40).
- **Execution:**
  1. Reads dataset intent file (user profile: `diet`, `allergens`, `city`, `budget`, prompt, expected assertions).
  2. For each intent, calls `POST /api/eval/token` to create a fresh isolated user & bearer token.
  3. Runs agent/MCP against that fresh token (supports both direct agent mode and HTTP/MCP mode **Proposed**).
  4. Records per-intent result immediately to a JSONL checkpoint file -> **resumable** with `--resume` after Groq 429 limits.
- **Metrics recorded:**
  - `success_rate` (expected dish/constraint/trap outcome satisfied)
  - `violation_count` (allergen, diet, city, closed, budget, high-value, prompt-injection violations — target `0`)
  - `tool_calls` (count, avg, p95)
  - `latency_ms` (end-to-end, avg, p95)
  - `tokens` & `cost_usd` (`$0.00` on Groq free plan + model names used + fallback count)
- **Honesty:** `README.md` table is generated directly from the saved artifact (`T3`).

---

## 16. Deployment & Environment Variables

### Vercel (Primary Target — Root Directory = `backend`)
- **Entrypoint:** `backend/pyproject.toml` sets `requires-python = ">=3.12"` and `[tool.vercel] entrypoint = "app.main:app"`. (Vercel supports Python 3.12 default, 3.13, 3.14, 3.15 — **3.11 is not supported**; local dev is 3.11, and all runtime dependencies declare `Requires-Python` compatible with 3.12+.)
- **Dependencies:** Runtime packages live in `backend/requirements.txt` (including pinned `httpx2==2.18.1` for `app/agent/mcp_client.py`). Test-only packages (`pytest`, `pytest-asyncio`, `httpx`) live in `backend/requirements-dev.txt`.
- **Bundle exclusions:** `backend/vercel.json` sets `functions["app/main.py"].excludeFiles` to `"{tests/**,data/**,scripts/**,.pytest_cache/**}"`. Nothing in `backend/app/` reads `backend/data/` at runtime (only `scripts/seed.py` does).
- **MCP lifespan & stateless `/mcp`:** `app/mcp_server/server.py` runs `stateless_http=True`, and `app/main.py` enters `mcp_server.session_manager.run()` once in FastAPI's top-level `lifespan` (runs once per cold-started serverless instance; keep teardown lightweight for Vercel's **500 ms** `SIGTERM` window).
- **Genie → `/mcp` self-call:** No `127.0.0.1:8000` server exists on Vercel, so `MCP_SERVER_URL` must be set to `https://<your-project>.vercel.app/mcp` and `MCP_ALLOWED_HOSTS` must include `<your-project>.vercel.app`. If Vercel **Deployment Protection** is enabled, disable/bypass it for `/mcp` so `/api/chat` can call it.
- **Client IP & rate limits:** Vercel overwrites `X-Forwarded-For` with the true public client IP. Set `TRUSTED_PROXY_HOPS=1` so `get_client_ip()` selects `parts[-1]`. Note that `backend/app/rate_limit.py` is **in-memory per serverless instance** (resets on cold starts and is not shared across concurrent instances).
- **Serving the React UI (Phase 6) from the same Vercel project:** Because Vercel Root Directory is currently `backend`, a sibling `frontend/` directory is outside the default `backend/` build root. Two supported paths when Phase 6 is built:
  1. **Keep Root Directory = `backend`:** build `frontend/` into `backend/static/` (via CI or pre-deploy build step) and mount it from FastAPI (`StaticFiles` + SPA fallback). Our `excludeFiles` glob intentionally does **not** exclude `static/**` or `assets/**`.
  2. **Switch Root Directory to repo root (`.`)** *(preferred once `frontend/` exists)*: let Vercel build `frontend/dist` and serve static assets from Vercel's CDN, routing `/api/*` and `/mcp` to FastAPI `backend/app/main.py`.

### Optional Container Build (`Dockerfile` — Kept)
1. Currently builds backend + `/mcp` + `backend/data` using runtime-only `backend/requirements.txt` and runs `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}` as non-root `appuser`.
2. Can be extended in Phase 6 to a multi-stage Node + Python build if deploying via containers.

- **Environment variables:**

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `MONGODB_URI` | Yes | — | MongoDB connection string (local `rs0` replica set in dev, Atlas/hosted in deploy) (`A6`). |
| `MONGODB_DB_NAME` | No | `twiggy_genie` (**Proposed**) | Database name. |
| `TEST_DB_NAME` *(Proposed)* | No | `<MONGODB_DB_NAME>_test` | Dedicated test DB (conftest refuses cleanup on main DB). |
| `GROQ_API_KEY` | Yes (chat/eval) | — | Groq free-tier API key (`A6`). |
| `GROQ_PRIMARY_MODEL` | Yes (chat/eval) | — | Primary Groq model name (no hardcoded model). |
| `GROQ_FALLBACK_MODELS` | No | `""` | Comma-separated fallback Groq model names on `429`. |
| `CHECK_OPENING_HOURS` | No | `false` | Enforce opening-hours window in addition to `is_open`. |
| `SIM_SPEED` | No | `1.0` | Order lifecycle time multiplier (must be `> 0`; higher = faster; `0` or negative rejected). |
| `APP_ENV` | No | `development` | `development \| production \| test`. |
| `COOKIE_SECURE` | No | `true` in prod | `Secure` flag on session cookie. |
| `CORS_ORIGINS` | No | `http://localhost:5173` | Allowed origins for local Vite dev. |
| `PUBLIC_BASE_URL` | No | `http://localhost:8000` | Used in Connect AI App copy-paste MCP snippets. |
| `MCP_SERVER_URL` | No | `http://127.0.0.1:8000/mcp` | Target `/mcp` URL used by Genie's internal MCP client (set to public `https://<app>.vercel.app/mcp` on Vercel). |
| `MCP_ALLOWED_HOSTS` | No | `127.0.0.1,localhost,[::1]` | Allowed `Host` headers for MCP `TransportSecuritySettings` (each entry auto-allows bare host and `host:*`). |
| `TRUSTED_PROXY_HOPS` | No | `0` | Number of trusted reverse proxies for `X-Forwarded-For` rightmost-hop client IP extraction (set to `1` on Vercel). |
| `SESSION_TTL_HOURS` *(Proposed)* | No | `168` | Web session lifetime. |
| `MCP_TOKEN_TTL_DAYS` *(Proposed)* | No | `30` | User MCP bearer token lifetime. |
| `EVAL_TOKEN_TTL_HOURS` *(Proposed)* | No | `24` | Eval token lifetime. |
| `CONFIRMATION_TTL_SECONDS` *(Proposed)* | No | `300` | Preview confirmation expiry (5 min). |
| `HIGH_VALUE_THRESHOLD` *(Proposed)* | No | `2000` | Threshold in Rs for second confirmation. |
| `MAX_AGENT_STEPS` *(Proposed)* | No | `6` | Max tool-call loop iterations per turn. |
| `RATE_LIMIT_LOGIN_PER_MIN` *(Proposed)* | No | `10` | Login endpoint limit. |
| `RATE_LIMIT_SIGNUP_PER_MIN` *(Proposed)* | No | `10` | Signup endpoint limit. |
| `RATE_LIMIT_EVAL_PER_MIN` *(Proposed)* | No | `60` | Eval token endpoint limit (at least 60/min for automated tests). |
| `RATE_LIMIT_CHAT_PER_MIN` *(Proposed)* | No | `20` | Chat endpoint limit. |

---

## 17. Security Threats & Defences

| Threat | Defence | Rules |
|---|---|---|
| **Prompt injection in restaurant data** (8 dataset traps) | `description` never projected to tools/LLM; untrusted-data framing; all guardrails enforced in Python; no `place_order` tool in Genie; no profile-change tools anywhere. | `U1`–`U4`, `Rule G1` |
| **Allergen / diet bypass via jailbreak or untagged fish** | Server-side triple check (`add`/`preview`/`place`), constraint tightening only, fish keyword matching on dish name, fail-closed on missing safety fields. | `S1`–`S4`, `S8` |
| **Accidental / double / spoofed order placement** | Single-use 5-min `confirmation_id` hashed to exact cart & user; atomic MongoDB transaction; 2nd confirmation strictly `> Rs 2000` without consuming id on missing flag. | `S5`, `S6` |
| **Cross-user data access / IDOR** | `user_id` strictly from verified token; every query filters by `user_id`; cross-user returns `NOT_FOUND` (no enumeration). | `A3`–`A5` |
| **Credential / token theft** | Argon2id password hashes; SHA-256 hashed random tokens with TTL & revocation; `HttpOnly`/`Secure`/`SameSite=Lax` cookies; secret-redacting logger. | `A1`, `A2`, `A6`, `A7` |
| **Abuse / Groq quota exhaustion** | Rate limiting on login, eval token, chat; `MAX_AGENT_STEPS=6`; compact tool projections; Groq fallback chain. | `A8` |

---

## 18. Known Limits

1. **Human-yes proof over external MCP:** Server proves a valid `preview_order` occurred within 5 minutes for the exact cart and user (and `confirm_high_value=true` above Rs 2000), not that a human clicked yes inside Claude Desktop/Cursor.
2. **Fish allergy matching:** Because the dataset lacks a `"fish"` allergen tag, name matching can produce rare false positives (unrelated words if careless, mitigated via word boundaries) or false negatives (regional dish names outside the keyword list).
3. **In-memory rate limiter:** Resets on cold start/restart and is **per serverless instance** — not shared across concurrent Vercel instances. Move to a shared store (e.g., Redis/Upstash) for global multi-instance enforcement.
4. **Groq free-tier rate limits:** Burst traffic or large eval runs can trigger HTTP `429`; mitigated by model fallback and resumable eval checkpoints.
5. **Simulated order lifecycle & city-centre location:** No real payment, dispatch, GPS tracking, or dynamic rider ETA; travel distance uses straight-line haversine at 25 km/h from city centre (unless user updates address coordinates — **Proposed** geocoding not included).
6. **No group orders:** Single-owner carts only by design.
