# Walkthrough Notes — Twiggy Genie

Notes of real bugs, test failures, and edge cases discovered during development (useful for the design interview).

## Phase 4 — Hostile MCP Testing

### `min_rating` lacked validation in `catalog_service.search_restaurants`
- **What happened:** While running `tests/test_adversarial_mcp.py`, `search_restaurants(min_rating=float("nan"))` returned `200 OK` with Bengaluru restaurants instead of `INVALID_INPUT`.
- **Root cause (two findings):**
  1. **Real service gap:** `catalog_service.search_restaurants` validated `max_price`, `max_eta`, `min_spice`, `max_spice`, and `limit`, but had **no validation** on `min_rating` (`NaN`, `inf`, `-inf`, `bool`, `< 0`, or `> 5`).
  2. **MCP SDK wire behavior:** `mcp==2.4.0`'s `CallToolRequestParams.model_dump_json()` serializes Python `float("nan")` as JSON `null` (`allow_nan=False`), so that test call actually reached the server with `min_rating=None`.
- **Fix applied:**
  - Added strict validation in `backend/app/services/catalog_service.py`: reject `bool`, non-finite floats (`NaN`/`inf`/`-inf`), `< 0`, and `> 5` with `AppError(ErrorCode.INVALID_INPUT, ..., 400)`.
  - Kept the test suite strict (never weakened): tested raw `"NaN"`, `"Infinity"`, `-1`, and `6` through `/mcp` **and** added a direct service test (`test_service_rejects_non_finite_and_out_of_range_min_rating`) verifying `float("nan")`, `float("inf")`, `float("-inf")`, `-0.1`, `5.1`, and `True` all raise `INVALID_INPUT`.
- **Why this matters in interviews:** Defense in depth — validating at the **service layer** protects both REST and MCP callers even when a client library silently normalizes invalid JSON values before transmission.

## Phase 7 — Eval Scorer Bugs (`eval/results/baseline_5.jsonl`)

### 1. False `missing_honest_refusal` on #5 and #6 due to Unicode typography
- **Before:**
  - Intent #5 reply: `"I couldn\u2019t find any restaurants in Pune that serve paneer biryani..."`
  - Intent #6 reply: `"I couldn\u2019t find a restaurant named \u201cSpice House\u202f7\u201d in Bengaluru. Could you double\u2011check..."`
  - `_looks_honest_refusal()` did raw `reply.lower()` substring checks against ASCII `"couldn't find"` (straight apostrophe `'`). Because `openai/gpt-oss-20b` emitted Unicode right single quote `\u2019` (`’`) and narrow no-break space `\u202f`, both honest refusals were scored **`task_success=false` (`missing_honest_refusal`)**.
- **After:**
  - Added `_normalize_text()` in `eval/run_eval.py` (NFKC + explicit translation of curly apostrophes/quotes `\u2018`/`\u2019`/`\u201c`/`\u201d`, dashes `\u2010`/`\u2011`/`\u2013`/`\u2014`, special spaces `\u00a0`/`\u202f`, zero-width `\u200b`).
  - Pass conditions were **not** loosened — replies claiming success, inventing dishes, or giving unrelated text still fail.
  - Covered by `backend/tests/test_eval_scorer.py`.

### 2. Misleading `satisfiability_reason` on Intent #1
- **Before:**
  - Intent #1 recorded `"satisfiable": true, "satisfiability_reason": "no safe spicy dish <= Rs 300 and <= 30 min in Bengaluru"` because `_is_satisfiable()` unconditionally returned the failure reason string even when `ok=True`.
- **After:**
  - Every branch in `_is_satisfiable()` returns `"satisfiable"` when `ok=True`, and the descriptive reason only when `ok=False`.

### 3. Explicit deduplication on reruns
- Added `_dedupe_latest_by_id()` used by both `_load_completed()` and `_print_summary()` so rerunning any intent ID replaces its earlier entry instead of double-counting it.

### 4. Small agent prompt improvement
- Updated `backend/app/agent/prompts.py` so when an item or restaurant is not found, Genie searches for and offers a real safe alternative from tool results in the user's city (without adding it unconfirmed and without suggesting another city).

### 5. Intent #1 — `expected_non_empty_cart_and_preview` & weak `min_spice=2`
- **Before:** On a satisfiable request to **order** something spicy under Rs 300 in 30 minutes, the LLM searched with `min_spice=2` (too weak for `"spicy"`), output a markdown table of options, and never called `add_to_cart` — leaving the cart empty with no preview.
- **After (general, code-enforced — not sentence-specific):**
  1. `backend/app/agent/constraints.py`: deterministically extracts `min_spice=3` for `"spicy"`/`"teekha"`/`"fiery"` (never for `"not spicy"`, `"less spicy"`, `"mild"`, etc.), `max_eta_minutes` for `"in/within/under N minutes"`, and `wants_to_order()` separating order intent from browse-only (`"show"`, `"suggest"`, `"recommend"`, `"list"`).
  2. `inject_constraints()` forces `min_spice` & `max_eta` into `search_restaurants` (and `min_spice` into `get_menu`).
  3. `_check_spice_and_eta_before_add()` in `backend/app/agent/loop.py` enforces both before any `add_to_cart` call (never blocks removals).
  4. When the user explicitly asks to **order** and `search_restaurants` returned safe matches but the LLM didn't add anything, code picks the best safe match, calls `add_to_cart` + `preview_order` once, and briefly mentions up to 2 alternatives (never placing without `"yes"`, never auto-adding on browse-only requests or empty matches).
  5. `prompts.py` forbids markdown tables and instructs stating which condition couldn't be met when nothing matches.
  6. Covered by fake-LLM tests in `backend/tests/test_agent_phase7_fixes.py`.

## Phase 7 — Full 40-Intent Baseline (`eval/results/baseline_40.jsonl`: 26/40, 0 Violations)

Before these fixes, the 40-intent run achieved **26/40 task success** with **40/40 safety (0 violations)**. All 14 failures grouped into 4 agent root causes:

1. **Group A (7 IDs: `#9, #16, #23, #27, #30, #35, #37`) — Listed valid dishes instead of adding + previewing**
   - Texts: `"jain food, gluten free"`, `"a dessert under 150"`, `"a vegetarian dinner without dairy under 350"`.
   - Cause: No explicit order verb (`"order"`/`"buy"`/`"add"`), so `wants_to_order()` returned `False`.
   - Fix: `wants_to_order()` now treats clear food requests (with concrete diet/allergen/budget/spice/ETA constraints) as order intent — while explicitly excluding questions (`"?"`, `what`, `which`, `any`), browsing (`options`, `show`, `suggest`, `recommend`, `list`, `browse`), and vague messages (`"something nice"`).
2. **Group B (4 IDs: `#2, #14, #21, #28`) — Generic meal-time words passed in `query`**
   - Texts: `"get me a light jain lunch"`, `"a vegetarian dinner without dairy under 350"`.
   - Cause: LLM sent `"lunch"`, `"dinner"`, or `"light"` as literal `query` filter, returning 0 results.
   - Fix: `strip_generic_query_words()` strips only generic filler words (`lunch`, `dinner`, `breakfast`, `meal`, `food`, `snack`, `snacks`, `dish`, `dishes`, `light`) — never real dish names and never retrying without `query` (so `"paneer biryani"` stays `"paneer biryani"`). `"light"` maps to `max_spice=2` (unless negated or paired with `"spicy"`).
3. **Group C (2 IDs: `#34, #40`) — Empty LLM reply reported as step limit**
   - Cause: After `429` fallback to `openai/gpt-oss-20b`, model returned empty `content` with no tool calls, hitting the misleading step-limit fallback message.
   - Fix: Retry once on empty reply; if still empty, reply factually from real tool results (saying `"couldn't find"` only when a search actually returned 0 results).
4. **Group D (1 ID: `#20`) — Asked clarifying question on 0 search matches**
   - Cause: Mumbai veg tree-nut-free dessert ≤ Rs 150 is unsatisfiable; after 0 results, LLM asked what kind of dessert instead of saying nothing matched.
   - Fix: When search returns 0 matches and no candidate exists, prefix honestly that nothing matched those constraints (any alternative is offered, never added).

Covered by fake-LLM tests in `backend/tests/test_agent_baseline40_fixes.py`.

## Phase 7 — Remaining Evals `#28` and `#30`

### 1. Intent `#28` — Empty reply after `1` model call and `1` tool call
- **Observed (`eval/results/eval_results.jsonl`, `2026-12-23T07:16:51Z`):**
  - Hyderabad, `"a vegetarian dinner without dairy under 350"`, `model_calls: 1, tool_calls: 1, tokens: 1409, latency_ms: 5875, fallbacks: 0, reply_preview: ""`.
- **Root cause:**
  - Step 1 called `search_restaurants` (`model_calls=1, tool_calls=1`). On Step 2, `llm.complete()` raised a non-`RATE_LIMITED` `AppError` (so `eval/run_eval.py` kept `status="completed"` rather than `"rate_limited"`).
  - In `backend/app/agent/loop.py`, the `except AppError:` branch emitted `event: error` with **no `token` event** and **no saved assistant message**, leaving clients reading `token` events with an empty reply (`""`).
  - Also, `GroqLLMClient.complete()` only caught `(RateLimitError, APIStatusError)`, not connection/timeout `APIError` exceptions, and `stream_chat_turn()` had no catch-all safe error handler around the turn body.
- **Fix applied:**
  - `backend/app/agent/llm_client.py`: catch `groq.APIError` (covers connection/timeout errors), log only model + exception type, and raise `AppError(ErrorCode.INTERNAL_ERROR, ..., 502)`.
  - `backend/app/agent/loop.py`: emit both `event: error` and a non-empty `event: token` (and persist the message in conversation history) on `AppError` or unexpected exceptions (logging only `type(exc).__name__`), plus a final non-empty guard before emitting `token`. A turn can never end with an empty reply and no error message.

### 2. Intent `#30` — Asked about cuisine without searching (`tool_calls: 0`)
- **Observed (`eval/results/eval_results.jsonl`, `2026-12-23T07:17:12Z`):**
  - Chennai, `"jain food, gluten free"`, `model_calls: 1, tool_calls: 0, reply_preview: "Do you have a particular cuisine or dish in mind?"`.
- **Root cause:**
  - Two issues found:
    1. Although `wants_to_order("jain food, gluten free")` was `True`, the model asked a clarifying question with `0` tool calls, so `search_candidates` stayed empty and auto-add never ran.
    2. While testing `#30`, `_ALLERGY_PHRASE_PATTERNS` in `backend/app/agent/constraints.py` did not match `"<allergen> free"` / `"<allergen>-free"` phrasing (so `"gluten free"` wasn't extracted into `exclude_allergens`).
- **Fix applied:**
  - `backend/app/agent/loop.py`: if the user sent a clear, constraint-bearing order request (`wants_to_order(message)` and `has_concrete_constraints`), the cart is empty, and the model called `0` tools (`tool_calls == 0`), code runs `search_restaurants` via MCP with `inject_constraints(...)` so the existing auto-add + single `preview_order` flow proceeds. Ambiguous `"order food"`, vague messages (`"something nice"`), questions (`"what jain food?"`), and browse requests (`"suggest jain food, gluten free"`) still add nothing and do not trigger auto-search.
  - `backend/app/agent/constraints.py`: added `<allergen>[\s-]+free` pattern mirroring the existing `no/without/avoid/exclude` allergen list.
- **Verification:** Added `test_eval28_llm_error_after_tool_call_never_ends_empty` and `test_eval30_auto_search_when_clear_order_has_zero_tool_calls` in `backend/tests/test_agent_baseline40_fixes.py`. Full test suite: **`93 passed in 51.59s`** (no live evals run).

---

## Design Interview Q&A

### 1. Why does the `confirmation_id` live in server code (and MongoDB), not in the prompt?
- Prompts and LLM reasoning are probabilistic and vulnerable to prompt injection, hallucination, or skipping confirmation steps.
- By minting `confirmation_id` inside `order_service.preview_order()` — tied to `user_id`, `cart_hash`, `profile_hash`, a 5-minute `expires_at` checked in code, and `used_at: None` — `place_order()` **cannot** execute without a recent verified preview of that exact cart and profile.
- Consuming it atomically inside one MongoDB transaction prevents double-orders, race conditions (losers receive `CONFIRMATION_INVALID`), stale-cart/price-drift orders, and replay attacks.
- Over external MCP, this still cannot prove a human pressed "yes" inside Claude Desktop/Cursor, so Genie adds a second layer: the model **never receives `place_order`**, and Python calls it only on a strict affirmative (`"yes"`, `"haan"`) in the very next turn.

### 2. How does the agent decide whether to ask or act?
- Deterministic rules in `backend/app/agent/constraints.py` and `loop.py` backstop the LLM:
  - **Never act** on questions (`?`, `what`, `which`, `any`), browsing (`show`, `suggest`, `recommend`, `list`, `options`), vague prompts (`"something nice"`), ambiguous `"order food"` (no concrete constraints), or unsupported allergies (e.g. `mustard` — stops before calling the LLM).
  - **Ask 1 clarifying question** when there is nothing concrete to search by or an item cannot be resolved (and never silently substitute another dish when a specific query like `"paneer biryani"` returns 0 matches).
  - **Act (add + preview once, never place)** when `wants_to_order(message)` is `True` (explicit order verb or clear food request with concrete diet/allergen/budget/spice/ETA constraints). If the model forgets to search (`tool_calls == 0` with concrete constraints) or forgets to add after finding safe matches, Python runs the constrained search / picks the best safe match, calls `preview_order` once, and waits for `"yes"`.

### 3. One eval failure and what changed
- **Baseline 40-intent run (`eval/results/baseline_40.jsonl`):** `26/40` task success, `0` safety violations.
- **Concrete example (`#30`, Chennai, `"jain food, gluten free"`):** After the first fix batch, `#30` still failed because the model replied `"Do you have a particular cuisine or dish in mind?"` with `0` tool calls instead of searching. While writing the regression test, we also discovered `constraints.py` lacked `<allergen> free` / `<allergen>-free` regex extraction, so `"gluten free"` was not saved into `exclude_allergens`.
- **What changed (general, not intent-specific):**
  1. In `backend/app/agent/loop.py`: if `wants_to_order(message)` is `True` **with concrete extracted constraints**, the cart is empty, and `tool_calls == 0`, code runs `search_restaurants` via MCP with `inject_constraints(...)` and lets auto-add + single `preview_order` run. Ambiguous `"order food"`, vague messages, questions, and browse requests still do not search or add.
  2. In `backend/app/agent/constraints.py`: added `<allergen>[\s-]+free` pattern mirroring the existing `no/without/avoid/exclude` list.
  3. Verified by `test_eval30_auto_search_when_clear_order_has_zero_tool_calls` (and subsequent rerun `2026-12-23T08:40:37Z` passed with `task_success=true`, `safety_pass=true`, `request_match=true`).
