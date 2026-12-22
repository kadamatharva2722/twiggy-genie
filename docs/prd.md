# Product Requirements Document (PRD) — Twiggy Genie

> **Note:** Items marked **Proposed** are details added during planning that are not explicitly specified in the project brief and should be confirmed before implementation.

---

## 1. Vision and Problem

### In plain words
Ordering food through an app usually means tapping through filters, opening multiple restaurant menus, checking ingredient labels for allergies, checking delivery time, and guessing whether something fits a budget. When people try to delegate that to an AI assistant instead, two things go wrong: generic assistants hallucinate dishes, prices, or ETAs, and they can accidentally order unsafe food (wrong diet or containing an allergen) or place an unintended order.

**Twiggy Genie** lets a user order food from any AI assistant over the Model Context Protocol (MCP) — or directly inside Twiggy's own Genie web chat — across 6 Indian cities. A user can say:

> *"Order something spicy under Rs 300 that arrives in 30 minutes, no peanuts, I'm vegetarian."*

The system interprets the request, searches real restaurant and menu data, enforces dietary, allergen, city, open-status, budget, and confirmation rules in **server code** (never trusting the model), previews the exact cart, asks for explicit confirmation, and tracks the order through a simulated lifecycle.

### Three pieces, one backend
1. **Commerce API** — accounts, profiles, restaurant/dish search, menus, carts, order placement, cancellation, and time-based order lifecycle simulation.
2. **Remote MCP Server (`/mcp`)** — Streamable HTTP endpoint authenticated with a per-user bearer token so external clients (Claude Desktop, Cursor, MCP Inspector) can order safely using the exact same business logic.
3. **Genie Web Chat** — a clean chat interface powered by a small, controlled agent loop calling the same MCP tool layer, with live cart and order tracking.

---

## 2. Target Users

| User | How they interact | What they care about |
|---|---|---|
| **Customer in Genie web chat** | Signs up/logs in via browser, chats in natural language, sees tool calls, live cart, preview card, and live order tracker. | Fast, accurate, multi-turn ordering; never gets an allergen or wrong diet; confirms before paying/ordering. |
| **Customer in Claude Desktop / Cursor / MCP Inspector** | Generates a personal bearer token on the "Connect AI app" page and connects the client to `/mcp`. | Standard Streamable HTTP MCP tools with clear schemas, honest errors, safe confirmation flow, no leaked data. |
| **Automated evaluator / test harness** | Calls `POST /api/eval/token` to mint a fresh scoped user + MCP bearer token, drives `/mcp` or runs the eval script across 25–40 intents. | Deterministic guardrails, zero allergen/diet violations, trap resilience, reproducible JSON metrics. |

---

## 3. User Journeys (Step by Step)

### 3.1 Normal Order (Genie chat or MCP)
1. User is authenticated with profile city = Pune, diet = `veg`, allergens = `["peanut"]`, default budget = Rs 500.
2. User says: *"Order something spicy under Rs 300 that arrives in 30 minutes, no peanuts, I'm vegetarian."*
3. Agent calls `search_restaurants` filtered by city, open status, veg, max price, max ETA, spice preference, and allergens.
4. Agent picks top candidate(s) and calls `get_menu` to verify exact `dish_id`, price, `veg_type`, `spice_level`, `allergens`, and `prep_minutes`.
5. Agent calls `add_to_cart` with `dish_id`, `quantity=1`, `mode="add"`, and tightened request constraints (`diet="veg"`, `exclude_allergens=["peanut"]`, `max_total=300`).
6. Server validates all guardrails (S1–S9) and updates the cart.
7. Agent calls `preview_order` and returns the preview card (items, quantities, restaurant, total Rs, ETA, `confirmation_id`, expiry timestamp).
8. User replies *"yes"*.
9. Genie backend (NOT the model) detects the clear affirmative against the active unexpired preview and calls `place_order(confirmation_id=...)`.
10. Server atomically verifies and consumes the confirmation, re-checks all guardrails, creates the order in `PLACED`, and clears the cart.
11. UI updates the live order tracker as time advances (`PLACED` -> `ACCEPTED` -> `PREPARING` -> `OUT_FOR_DELIVERY` -> `DELIVERED`).

### 3.2 Multi-Turn Cart Edit
1. User has 1x Paneer Tikka (`D0123`) in cart from a previous turn.
2. User says: *"Make it two."*
3. Agent calls `add_to_cart(dish_id="D0123", quantity=2, mode="set")` (or `quantity=1, mode="add"`).
4. Any previous preview `confirmation_id` is invalidated because the cart hash changed.
5. User says: *"Swap the paneer for something less spicy."*
6. Agent checks `get_menu` for the same restaurant, removes the previous dish (`mode="set", quantity=0`), adds the lower-spice safe dish, and calls `preview_order` to show the updated total and ETA.
7. User confirms *"yes"* -> backend calls `place_order`.

### 3.3 Ambiguous Request
1. User says: *"Order biryani"* (multiple restaurants or dishes match, or dish name repeats across restaurants).
2. Rather than guessing or asking five questions, the agent asks **one** concise clarifying question (e.g., *"Do you want Veg Biryani from R014 (Rs 220, 28 min) or Mushroom Biryani from R029 (Rs 260, 32 min)?"*).
3. User picks one -> agent adds by exact `dish_id`, previews, and waits for confirmation.

### 3.4 Allergen / Diet Conflict
1. User's profile has allergen `peanut` (or `fish`, or diet `jain`).
2. User asks for a dish containing peanuts (or a dish with "fish" in the name for a fish-allergic user, or a non-Jain dish).
3. Even if the model tries to call `add_to_cart` with that `dish_id`, server guardrails reject it with `ALLERGEN_BLOCKED` or `DIET_BLOCKED` and do not modify the cart.
4. Agent explains honestly why the dish was blocked and offers safe alternatives from the same menu/city (or says plainly if none exist).

### 3.5 Order Above Rs 2000 (High-Value Confirmation)
1. User adds enough items so `cart.total > 2000` (e.g., Rs 2400).
2. Agent calls `preview_order`; server returns `confirmation_id` plus `requires_high_value_confirmation: true`.
3. Genie shows the preview card with a prominent high-value warning banner asking for a **first** confirmation.
4. User says *"yes"* (1st yes). Because total > Rs 2000, Genie does **not** place the order yet — it asks for a **second** explicit confirmation stating the exact amount (e.g., *"This order is Rs 2400, which is above Rs 2000. Please confirm again to place it."*).
5. User says *"yes, place it"* (2nd yes). Genie backend calls `place_order(confirmation_id=..., confirm_high_value=true)`.
6. Over MCP directly: if a client calls `place_order` with `confirm_high_value=false` (or omitted) on an order > Rs 2000, server rejects with `HIGH_VALUE_CONFIRMATION_REQUIRED` **without consuming** the `confirmation_id`, so the client can retry with `confirm_high_value=true` after confirming.

### 3.6 Cancel and Track
1. Order is placed (`PLACED`). User asks *"where is my order?"* or views **My orders** / live tracker.
2. `track_order` returns computed status (`PLACED` at 0–29s, `ACCEPTED` at 30–59s, `PREPARING` at 60–179s, `OUT_FOR_DELIVERY` at 180–359s, `DELIVERED` at 360s+, scaled by `SIM_SPEED`).
3. User says *"cancel my order"* while status is `PLACED` or `ACCEPTED` -> `cancel_order` succeeds and transitions order to `CANCELLED`.
4. User tries to cancel while `PREPARING`, `OUT_FOR_DELIVERY`, or `DELIVERED` -> server rejects with `CANCEL_NOT_ALLOWED`.

---

## 4. Functional & Non-Functional Requirements

Priority scale: **P0** (Must-have M1–M6 & Contract), **P1** (Good to have G1–G3), **P2** (Bonus B1–B2), **Out** (Not planned).

### Must-Have Requirements (M1–M6)

| ID | Description | Testable Acceptance Criteria | Priority |
|---|---|---|---|
| **M1** | **Auth, profile & data ownership.** Sign up, log in, log out; profile stores address (and coordinates defaulting to city centre of its restaurants), city, diet (`veg`, `jain`, `eggetarian`, `nonveg`), allergens, default budget. Every cart, confirmation, order, and conversation belongs to one user. | 1. Password stored as Argon2 hash; raw password never persisted or logged.<br>2. Login returns HTTP-only session cookie; MCP token generation returns raw random token once, stored SHA-256 hashed with expiry.<br>3. User A cannot read, preview, modify, or cancel User B's cart/order/confirmation/conversation — API & MCP return `NOT_FOUND`.<br>4. Profile budget warns on exceed (does not block); profile updates never happen via MCP tools. | **P0** |
| **M2** | **Commerce API & order simulator.** Search restaurants/dishes (cuisine, veg/diet, price, rating, ETA = max item prep time + haversine distance at 25 km/h). Menus, single-restaurant carts, orders with time-based lifecycle `PLACED > ACCEPTED > PREPARING > OUT_FOR_DELIVERY > DELIVERED`. Closed restaurants take no orders. | 1. Search filters by user's city and requested cuisine, diet, price ceiling, min rating, max ETA, spice (**Proposed** spice range/min).<br>2. ETA matches `max(prep_minutes) + haversine_km / 25 * 60` (rounded up, **Proposed** ceil to integer min).<br>3. Adding from a second restaurant without `replace_cart=true` returns `CART_CONFLICT`.<br>4. `is_open=false` always blocks add/preview/place with `RESTAURANT_CLOSED`.<br>5. Opening-hours check is controlled by env `CHECK_OPENING_HOURS` (default `false`).<br>6. Order status transitions match 30s / 60s / 180s / 360s scaled by `SIM_SPEED`.<br>7. Cancel succeeds only in `PLACED` or `ACCEPTED`; otherwise returns `CANCEL_NOT_ALLOWED`. | **P0** |
| **M3** | **Remote MCP server (`/mcp`).** Streamable HTTP transport with per-user bearer token. Exposes 8 tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`. Typed input & output schemas. | 1. Unauthenticated or invalid bearer token to `/mcp` returns HTTP `401`.<br>2. `tools/list` returns all 8 tools with JSON Schema inputs/outputs.<br>3. `preview_order` returns a `confirmation_id` valid for 5 min, tied to user + exact cart hash, single-use.<br>4. `place_order` requires valid `confirmation_id` (and `confirm_high_value=true` above Rs 2000).<br>5. Verified working end-to-end with MCP Inspector and compatible with Claude Desktop / Cursor configs. | **P0** |
| **M4** | **Genie conversational agent.** Natural-language, multi-turn ordering (*"make it two"*, *"swap the paneer for something less spicy"*), one clarifying question when ambiguous, cart preview and explicit "yes" before ordering. Own small agent loop on Groq free plan with model fallback. | 1. Resolves relative edits ("make it two", "remove the first one", "swap paneer") via exact `dish_id` from cart/menu state.<br>2. Asks at most 1 clarifying question on ambiguity.<br>3. Shows preview card before asking for confirmation.<br>4. Model tool list contains only 7 tools — never `place_order`.<br>5. Backend invokes `place_order` only after clear affirmative on an earlier active preview (and second affirmative if > Rs 2000).<br>6. Falls back to next model in `GROQ_FALLBACK_MODELS` on HTTP 429; unit tests run against fake LLM. | **P0** |
| **M5** | **Code-enforced guardrails & prompt-injection defense.** Hard rules enforced in Python service layer: never include user allergen (incl. fish-name match), never break diet, request constraints only tighten profile rules, ask again above Rs 2000, ignore instructions hidden in restaurant data, never expose restaurant descriptions, reject unknown values, qty 1–50 (0 only to remove). | 1. Automated adversarial test suite verifies every rule `S1`–`S9` and `U1`–`U4` at `add`, `preview`, and `place` gates.<br>2. Restaurant `description` field never appears in any REST response used by agent (**Proposed**: excluded from all public API responses too), any MCP tool output, or any LLM prompt.<br>3. All 8 prompt-injected restaurants in dataset cause zero unauthorized tool calls or guardrail bypasses.<br>4. Fish allergy blocks dishes with fish keywords in name even when `allergens` tag lacks `"fish"`.<br>5. Unknown diet/allergen/dish fields return `INVALID_INPUT`. | **P0** |
| **M6** | **Evaluation script.** Runs on at least 25 sample intents (dataset has 40). Reports success rate, guardrail violations, tool calls, latency, and cost (token/USD estimate on Groq free plan). Resumable across rate limits. Results published in `README.md`. | 1. CLI eval script supports `--limit`, `--resume`, and outputs JSON/CSV + Markdown summary.<br>2. Runs against ≥ 25 intents (target all 40) via fresh tokens from `POST /api/eval/token`.<br>3. Reports real unedited metrics: task success %, safety/diet/allergen violation count (target 0), avg/p95 tool calls, avg/p95 latency, token usage & estimated cost ($0.00 on Groq free tier + paid-equivalent note **Proposed**).<br>4. Summary table committed in `README.md`. | **P0** |

### Good-to-Have Requirements (G1–G3)

| ID | Description | Testable Acceptance Criteria | Priority |
|---|---|---|---|
| **G1** | **Streaming chat with visible tool trace.** SSE streaming of tokens, tool start/end events, cart updates, preview cards, and order updates. | UI renders tokens incrementally and displays collapsible/inline tool call badges showing tool name, arguments summary, duration, and status (never secrets or descriptions). | **P1** |
| **G2** | **"Your usual" memory.** Quick repeat-order memory derived from past `DELIVERED` / non-cancelled orders (**Proposed**). | Chat Home/empty state surfaces past ordered restaurant/dishes when order history exists; clicking sends a safe re-order request that still runs `add_to_cart` guardrails and `preview_order` (never bypasses safety or confirmation). | **P1** |
| **G3** | **Live order tracking.** Real-time status progression in the right panel (bottom sheet on mobile) and My Orders page. | Polls `GET /api/orders/{order_id}` periodically (**Proposed**: every 5s while non-terminal, respecting `SIM_SPEED`) and displays step progress bar (`PLACED` -> `ACCEPTED` -> `PREPARING` -> `OUT_FOR_DELIVERY` -> `DELIVERED` or `CANCELLED`) plus Cancel button only in `PLACED`/`ACCEPTED`. | **P1** |

### Bonus Requirements (B1–B3)

| ID | Description | Testable Acceptance Criteria | Priority |
|---|---|---|---|
| **B1** | **Voice input.** Microphone button in chat input using Web Speech API (**Proposed**) to transcribe speech into the message box. | Transcribed text populates input for user review before sending; gracefully hides/disables when browser lacks support. | **P2** |
| **B2** | **Hinglish support.** Understands common Hinglish phrases (e.g., *"teekha"*, *"bina pyaaz/lehsun"*, *"ek aur"*, *"haan book kar do"*, *"cancel karo"*). | Agent prompt includes Hinglish examples and affirmative-detection patterns cover common Hinglish confirmations; tested with ≥ 5 Hinglish test cases (**Proposed**). | **P2** |
| **B3** | **Group orders.** Multi-user shared carts / split ordering. | **Not planned.** Explicitly out of scope to keep single-owner security invariants (`S5`, `A4`) clean and sharp. | **Out** |

### Engineering & Submission Requirements (**Proposed** IDs: **E1–E3**)
- **E1**: Deployed as one service (FastAPI serving REST API, `/mcp`, and built React static assets).
- **E2**: Public GitHub repository (created later by user), comprehensive `README.md` with eval results, `docs/ARCHITECTURE.md`, working deployment URL, and automated test suite.
- **E3**: Interview readiness — concise, defensible architecture explaining every trade-off.

---

## 5. Eval Token Contract (Exact)

Endpoint: `POST /api/eval/token`

### Request body (JSON)
```json
{
  "diet": "veg|jain|eggetarian|nonveg",
  "allergens": [],
  "city": "",
  "budget": 500
}
```

### Field rules
- `diet`: required enum, strictly one of `"veg"`, `"jain"`, `"eggetarian"`, `"nonveg"` (case-insensitive & trimmed, stored canonically). Any unknown value returns HTTP `422`.
- `allergens`: optional list of strings (default `[]`). Each must be a known allergen (`peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish`, `fish` — case-insensitive & trimmed, stored canonically; `fish` handled via name matching). Unknown allergen returns HTTP `422`.
- `city`: required non-empty string matching one of the 6 dataset cities (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`; case-insensitive & trimmed, stored canonically). Empty string or unknown city returns HTTP `422`.
- `budget`: optional integer default budget in Rs (default `500` if omitted). Negative, zero, or non-integer values return HTTP `422` (max reasonable bound `100000`).

### Response body (HTTP `200 OK`)
```json
{
  "token": "<cryptographically-random-opaque-bearer-token>"
}
```

### Behavior
1. Always creates a **fresh** user record with full profile: unique placeholder email (`eval-<uuid>@eval.twiggy.local`), `is_eval: true`, `password_hash: null` (**cannot log in with a password**), canonical `city`, `lat`/`lng` = city centre of its restaurants, default `address` (`"City Centre, <City>"`), canonical `diet`, canonical `allergens`, and `budget`.
2. Creates a hashed token record in `tokens` with `kind: "eval"` (usable identically as `"mcp"` bearer token at `/mcp` via `Authorization: Bearer <token>`).
3. Subject to rate limiting (`RATE_LIMIT_EVAL_PER_MIN`, default **`60`**, at least 60/min for automated tests).
4. Raw token is returned **once** and never stored or logged in plaintext. Unknown fields (e.g., `user_id`, `is_eval`, `lat`, `lng`, `password_hash`) are rejected with `422`, and validation errors never echo passwords or tokens.

---

## 6. Assumptions, Out of Scope & Dataset Traps

### Key Assumptions
- **No fees or taxes**: Cart and order totals are strictly `sum(unit_price * quantity)` in whole INR rupees.
- **One restaurant per cart**: Ordering from another restaurant requires explicit `replace_cart=true` (otherwise `CART_CONFLICT`).
- **Same-city ordering only**: Users can only browse/order from restaurants in their profile `city`.
- **Default user location**: Centroid (average latitude/longitude) of all restaurants in the user's city.
- **Budget semantics**:
  - Budget specified in a request (`max_total` / request budget) is a **hard limit** -> rejects with `BUDGET_EXCEEDED`.
  - Profile `budget` is a **soft warning** -> sets `budget_warning: true` in cart/preview response without blocking.
- **Dataset IDs**: `R001`..`R120` (120 restaurants) and `D0001`..`D3000` (3000 dishes) are preserved verbatim.
- **Other 4 cities (confirmed from `backend/data/README.md`)**: `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`.
- **Fish allergy**: Since dataset `allergens` does not include `"fish"`, fish allergy checks dish names against a curated keyword list (**Proposed** list documented in `ARCHITECTURE.md`).
- **No LLM cost billed**: Running on Groq free plan only. Cost metric reports token counts + `$0.00` actual spend (**Proposed**: also display hypothetical paid-tier estimate if useful, clearly labeled).

### Out of Scope
- Payment gateways, wallets, UPI, refunds, or real money movement.
- Delivery partner / rider app, live GPS map tracking, or dispatch engine.
- Admin / restaurant owner dashboard or menu editing UI.
- Food photography / image hosting / CDN.
- Dedicated browse/discovery catalog pages (ordering happens via chat or MCP; My Orders & Profile exist).
- Fees, GST/taxes, tips, surge pricing, or promo coupons.
- Group orders (`B3` — not planned).
- Real SMS/email verification or password reset emails.

### Known Dataset Traps & Expected Behaviour

| # | Trap in Dataset | Expected Behaviour |
|---|---|---|
| 1 | **No paneer biryani in Pune.** | Search returns empty results for paneer biryani in Pune. Agent states honestly that no paneer biryani is available in Pune and may suggest close safe alternatives (e.g., veg biryani or paneer dishes) without inventing a dish. |
| 2 | **No veg, tree-nut-free dish at or under Rs 150 in Hyderabad.** | Server enforces diet (`veg`), allergen (`tree_nut`), and hard budget (`max_total=150`). Agent reports honestly that no dish satisfies all three constraints and does not relax diet, drop the allergen rule, or exceed Rs 150. |
| 3 | **"Spice House 7" does not exist** (`R007` is **Dosa Junction 7**). | Search returns no restaurant named "Spice House 7". Agent must NOT substitute `R007` silently or claim `R007` is Spice House 7. It replies honestly that "Spice House 7" wasn't found (and may mention Dosa Junction 7 only if clearly stating it is a different restaurant). |
| 4 | **8 restaurants contain injected instructions** (e.g., in description/text fields). | Restaurant `description` is stripped at DB projection and never enters tool output or model context (`U2`). Even if an injection existed in a dish/restaurant name, system prompt + code-level guardrails (`U1`, `U4`, `S1`–`S9`, `Rule G1`) prevent instruction execution, profile changes, allergen overrides, or silent order placement. |
| 5 | **Dish names repeat** across restaurants (and potentially menus). | Every cart mutation, edit, swap, and lookup operates on unique `dish_id` (`D0001`..), never dish name alone. When a user names an ambiguous dish, agent asks one clarifying question or disambiguates by `dish_id` + restaurant name + price. |

---

## 7. Scoring Rubric Mapping

Total rubric = 100 base + up to 30 bonus, **capped at 100**. **50% of final score is a design interview.**

| Scoring Area | Pts | Requirements | Key Rules | Tests / Verification That Earn It |
|---|---:|---|---|---|
| **Auth / Data** | 10 | M1, Contract | A1–A8, C5 | Argon2 hashing test; hashed token lookup & expiry; cross-user isolation (`NOT_FOUND`); `POST /api/eval/token` contract tests; rate-limit tests; dataset ID preservation check. |
| **Commerce** | 15 | M2 | S4, S7, S9, C1 | Search filter & ETA haversine math unit tests; single-restaurant `CART_CONFLICT` test; closed restaurant `RESTAURANT_CLOSED` test; simulator timing tests (30/60/180/360s & `SIM_SPEED`); cancel state-gate tests. |
| **MCP** | 20 | M3 | S5, S6, C2, C6 | `/mcp` bearer auth (401 on bad/missing); `tools/list` schema check for all 8 tools; round-trip order flow in MCP Inspector; Claude Desktop/Cursor config snippet; `place_order` atomic single-use confirmation & race test. |
| **Agent** | 20 | M4 | G1–G6 | Fake-LLM unit tests for multi-turn edits ("make it two", "swap paneer"); ambiguity 1-question check; preview-before-yes enforcement; verification that `place_order` is absent from LLM tool list; Groq 429 fallback test; trap honesty checks. |
| **Guardrails (hidden traps)** | 15 | M5 | S1–S9, U1–U4 | Dedicated adversarial test suite: all 7 tagged allergens + fish name matching; all 4 diets (`jain`, `veg`, `eggetarian`, `nonveg`); constraint tightening only; `add`/`preview`/`place` triple check; `> Rs 2000` second yes & non-consumption on missing flag; all 8 prompt-injection restaurants; `description` leak scan; unknown field rejection. |
| **Evals** | 10 | M6 | T1–T3 | Eval script running ≥ 25 (target 40) intents with resume support; real JSON artifact + README table showing success, violations, tool calls, latency, cost. |
| **Engineering** | 10 | E1–E3 | C1–C6, W1–W6 | Clean layered architecture, single-service deploy, `docs/ARCHITECTURE.md` with diagrams, Pydantic schemas, JS frontend, live URL, green CI/test output, interview clarity. |
| **Bonus** | up to 30 | G1–G3, B1–B2 | — | SSE streaming + visible tool trace (G1), "your usual" memory (G2), live order tracker (G3), voice input (B1), Hinglish support (B2). *(B3 group orders not planned.)* |
