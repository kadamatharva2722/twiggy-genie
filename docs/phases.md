# Implementation Phases (2-Day Deadline) — Twiggy Genie

> **Workflow rule (`W2`, `W4`):** Complete one phase at a time, pass its tests and exit criteria, and update `docs/memory.md` before moving on.
> **Scope cut for 2-day deadline:** Keep **M1–M6**, single-service **deploy**, **README**, and **ARCHITECTURE.md**. Cut **bonus** (`B1` voice, `B2` Hinglish, `B3` group orders), **G2** ("your usual" memory), **G3** (live polling order tracker beyond basic status view), and extra visual polish. Keep the UI functional and clean using the core tokens in `docs/design.md`.

---

## Schedule Overview (2 Days)

| Day | Phase(s) | Focus |
|---|---|---|
| **Day 1** | Phase 0 (done) → Phase 1 → Phase 2 → Phase 3 | Backend skeleton, MongoDB local `rs0` seed/auth/eval token, commerce + guardrails + atomic tx, remote MCP (`/mcp`) |
| **Day 2** | Phase 4 → Phase 5 → Phase 6 (minimal) → Phase 7 → Phase 8 | Adversarial trap tests, Genie 7-tool agent loop + yes-gate + SSE, clean functional React UI, resumable evals (25–40 intents), deploy & README |

---

## Phase 0 — Backend Skeleton *(Done)*
- Created `backend/` layout matching `docs/ARCHITECTURE.md` (data at `backend/data/`), `config.py` (resolving root `.env`), `GET /api/health` returning `{"status","db"}` only, pinned 6-package `requirements.txt` (no `motor`), `.env.example`, `.gitignore`, `test_health.py`.

---

## Phase 1 — Data Seed, Auth & Eval Token *(Day 1 AM)*
- **Goal:** Connect to local MongoDB single-node replica set (`rs0`) via PyMongo `AsyncMongoClient` (configurable for hosted Atlas via `MONGODB_URI`), verify transactions, seed 120 restaurants & 3000 dishes idempotently with city centres & indexes, build Argon2 auth + opaque SHA-256 hashed tokens + profile CRUD + `POST /api/eval/token`.
- **Files:** `errors.py`, `db.py`, `security.py`, `rate_limit.py`, `config.py`, `api/health.py`, `models/auth.py`, `repos/{users,tokens,cities}.py`, `services/{auth_service,profile_service}.py`, `api/{deps,auth,profile,eval_token}.py`, `scripts/seed.py`, `tests/{conftest,test_health,test_phase1}.py`.
- **Requirement IDs:** `M1`, `POST /api/eval/token`.
- **Exit criteria:** Transactions verified on `rs0`; seeding twice gives exact 120 restaurants / 3000 dishes / 6 city centres with zero duplicates; auth, isolation, normalization, unknown-field rejection, eval token (`422` on unknown city/diet/allergen, budget optional, ≥ 60/min), no-secret-echo validation errors, and explicit `expires_at` checks all pass.

---

## Phase 2 — Commerce API, Guardrails & Order Simulator *(Day 1 PM)*
- **Goal:** Build single central `enforce_guardrails()` (`S1`–`S9`, fish-name match), haversine ETA, search/menu (never returning `description`), single-restaurant cart, preview (`confirmation_id` 5 min TTL + `cart_hash`), transactional `place_order` (`> Rs 2000` second confirmation without consuming id), time-based status simulator (`30/60/180/360s * SIM_SPEED`), and cancel gate (`PLACED`/`ACCEPTED` only).
- **Requirement IDs:** `M2`, `M5` (server side).
- **Exit criteria:** ETA, search, `CART_CONFLICT`, `RESTAURANT_CLOSED`, triple-gate guardrails, concurrent `place_order` race, Rs 2000/2001 high-value gate, simulator, and cancel tests pass.

---

## Phase 3 — Remote MCP Server (`/mcp`) *(Day 1 Evening)*
- **Goal:** Expose all 8 typed MCP tools over Streamable HTTP using official MCP Python SDK with per-user bearer auth. Verify full flow with MCP Inspector.
- **Requirement IDs:** `M3`.
- **Exit criteria:** `401` on bad/missing token; `tools/list` shows all 8 tools with typed schemas; full round-trip works; zero `description` leak; no profile/address edit tool.

---

## Phase 4 — Adversarial & Trap Test Suite *(Day 2 AM)*
- **Goal:** Verify all dataset traps & safety edges before/alongside live agent testing: all allergens + fish name matching, 4×3×2 diet matrix, constraint tightening only, corrupted dish fields fail-closed, all 8 prompt-injected restaurants, Pune paneer biryani, Hyderabad veg tree-nut-free ≤ Rs 150, `"Spice House 7"` vs `R007`, duplicate dish names (`D0003`/`D0004`), cross-user isolation, and log/error secret-leak checks.
- **Requirement IDs:** `M5`, `S1`–`S9`, `U1`–`U4`, `A3`–`A7`.
- **Exit criteria:** Zero skipped or failing adversarial tests.

---

## Phase 5 — Genie Agent Loop & Streaming Chat *(Day 2 Midday)*
- **Goal:** Small custom Python agent loop (max 6 steps) on Groq free plan with env model names + `429` fallback, strictly **7 tools** (no `place_order`), deterministic affirmative + 2-step `> Rs 2000` gate, multi-turn edits via `dish_id`, 1 clarifying question on ambiguity, SSE events (`token`, `tool_start`, `tool_end`, `cart`, `preview`, `order`, `error`, `done`).
- **Requirement IDs:** `M4`, `Req G1` (basic SSE + tool trace).
- **Exit criteria:** Fake-LLM test suite passes (`place_order` excluded from tool list, yes-gate, Groq `429` fallback, prompt-injection resilience).

---

## Phase 6 — Minimal Functional Web UI *(Day 2 Afternoon)*
- **Goal:** Clean React + Vite + JavaScript + Tailwind UI (Login, Signup, Chat with live Cart + Preview Card + tool trace, My Orders with status + Cancel button, Profile, Connect AI App with token generator + MCP snippets). Skip extra visual polish, G2 ("your usual"), G3 (live polling tracker animations), voice, Hinglish.
- **Requirement IDs:** `M1`–`M4` (UI).
- **Exit criteria:** `npm run build` succeeds; zero TypeScript; zero dead buttons; end-to-end chat order works.

---

## Phase 7 — Evals (`eval/run_eval.py`) *(Day 2 Late Afternoon)*
- **Goal:** Resumable eval script across ≥ 25 intents (target 40) from `backend/data/intents.json` using fresh tokens from `POST /api/eval/token`. Measure real success rate, violations, tool calls, latency, tokens, and cost (`$0.00` Groq free tier).
- **Requirement IDs:** `M6`, `T2`, `T3`.
- **Exit criteria:** Saved real JSONL/summary artifact with ≥ 25 completed intents.

---

## Phase 8 — Single-Service Deploy & README *(Day 2 Evening)*
- **Goal:** Build single `Dockerfile`, deploy (with user permission `W6`) pointing `MONGODB_URI` to hosted replica-set DB, smoke-test `/api/health`, `/api/eval/token`, `/mcp`, and Genie web UI, and write `README.md` with real eval table, setup, env vars, MCP client configs, and test results.
- **Requirement IDs:** `E1`, `E2`, `E3`, `M6`.
- **Exit criteria:** Submission-ready folder, green tests, real eval numbers, live URL verified.

---

## Cut Scope (Deferred Beyond 2-Day Deadline)
- **Req G2:** "Your usual" memory
- **Req G3:** Animated/live polling order tracker polish (basic order status + cancel remains in M2/UI)
- **B1:** Voice input
- **B2:** Hinglish support
- **B3:** Group orders (not planned)
- Extra visual polish (animations, skeletons, advanced mobile bottom-sheet polish)
