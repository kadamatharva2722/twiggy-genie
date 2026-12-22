# Design System & Wireframes — Twiggy Genie

> **Visual direction:** Clean, airy, conversational UI inspired by modern AI chat apps — crisp white canvas, soft grey left sidebar, generous rounded composer, pill buttons, confident royal-blue accent, native system fonts, and a live right-hand cart/order rail. **Zero Meta branding, logos, icons, or names.** Everything uses Twiggy Genie's own identity and clean geometric icons (e.g., `lucide-react` **Proposed**).
>
> **Note:** Tokens and details marked **Proposed** are additions beyond the core palette/layout brief.

---

## 1. Colour Tokens

| Token Name | CSS Variable (**Proposed**) | Hex | Usage |
|---|---|---|---|
| **Surface / Canvas** | `--color-bg` | `#FFFFFF` | Main chat area, cards, inputs, modals |
| **Sidebar** | `--color-sidebar` | `#F9FAFB` | Left navigation sidebar, right rail subtle header tint |
| **Selected / Hover** | `--color-selected` | `#F0F1F3` | Active nav item, user message bubble, hover surface, pill chips |
| **Border** | `--color-border` | `#E4E6EB` | Hairline dividers, card borders, composer outline |
| **Text Primary** | `--color-text` | `#1C1E21` | Headings, messages, prices, primary labels |
| **Text Secondary** | `--color-text-secondary` | `#65676B` | Timestamps, metadata, helper copy, inactive nav labels |
| **Accent Blue** | `--color-accent` | `#1D56D6` | Primary buttons, send button, active order step, links, focus ring |
| **Accent Hover** *(Proposed)* | `--color-accent-hover` | `#1746B3` | Hover/active state of primary accent buttons |
| **Accent Tint** *(Proposed)* | `--color-accent-soft` | `#EEF3FD` | Selected pill accent, Genie badge background |
| **Success** *(Proposed)* | `--color-success` | `#15803D` | Verified safe badges, `DELIVERED`, completed tool call check |
| **Success Tint** *(Proposed)* | `--color-success-soft` | `#F0FDF4` | Safe/confirmed callout background |
| **Warning** *(Proposed)* | `--color-warning` | `#B45309` | High-value (> Rs 2000) warning, profile budget warning |
| **Warning Tint** *(Proposed)* | `--color-warning-soft` | `#FFFBEB` | High-value / budget warning banner background |
| **Error** *(Proposed)* | `--color-error` | `#B91C1C` | Blocked allergen/diet, closed restaurant, failed tool call, Groq limit error |
| **Error Tint** *(Proposed)* | `--color-error-soft` | `#FEF2F2` | Error card / destructive cancel confirmation tint |

*(Dark mode is **Proposed** as out of scope for v1 to keep focus crisp and fast.)*

---

## 2. Typography, Spacing, Radius & Elevation

### Font Stack
System font stack (zero external webfont latency):
```css
font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
```
Monospace (for `dish_id`, `confirmation_id`, MCP JSON config snippets, `order_id`):
```css
font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
```

### Type Scale (**Proposed**)
| Style | Size / Line-Height | Weight | Usage |
|---|---|---|---|
| Display / Greeting | `28px / 34px` | `600` | Empty chat Home greeting |
| Page Title | `20px / 28px` | `600` | Orders, Profile, Connect AI app headers |
| Section Title | `15px / 22px` | `600` | Cart panel, Preview header, Card titles |
| Body / Chat Message | `15px / 23px` | `400` | Assistant & user messages |
| UI Control / Button | `14px / 20px` | `500` | Nav items, pills, primary actions |
| Meta / Trace / Badge | `12px / 16px` | `500` | Tool trace pills, timestamps, allergen tags, ETA |

### Spacing Scale (**Proposed**)
4px base grid: `4px`, `8px`, `12px`, `16px`, `20px`, `24px`, `32px`, `48px`.
- Sidebar width (desktop): `260px`
- Right Cart / Order rail (desktop): `340px`
- Chat reading column max-width: `740px` (centered inside middle pane)

### Border Radius (**Proposed**)
- Composer input: `24px` (large rounded pill-rect)
- Buttons / chips / tool pills / badges: `9999px` (full pill)
- Cards (Preview card, Order card, High-value warning, Auth card): `16px`
- Message bubble (user): `18px`
- Sidebar nav item: `10px`

### Shadow (**Proposed** — minimal, flat-modern)
- Default cards: `none` + `1px solid #E4E6EB`
- Composer input: `0 2px 12px rgba(28, 30, 33, 0.06)`
- Floating bottom sheet (mobile): `0 -8px 24px rgba(28, 30, 33, 0.12)`

---

## 3. Layout Wireframes

### 3.1 Desktop (>= 1024px) — 3-Column Chat Layout

```text
+----------------------+-------------------------------------------+------------------------+
|  TWIGGY GENIE        |                                           |  Live Cart / Order     |
|  (#F9FAFB)           |                 (#FFFFFF)                 |  (340px, #FFFFFF)      |
|                      |                                           |                        |
|  [+ New order]       |  User:                                    |  Dosa Junction 7       |
|                      |         [Spicy veg under Rs 300,          |  ETA ~21 min  [Open]   |
|  * Home              |          no peanuts, <= 30 min]           |  --------------------  |
|  * My orders         |                                           |  Mysore Masala Dosa    |
|  * Profile           |  Genie:                                   |  D0142   [-] 1 [+]     |
|  * Connect AI app    |    > [search_restaurants · 42ms ✓]        |                Rs 180  |
|                      |    > [get_menu · R007 · 19ms ✓]           |  --------------------  |
|  Chat history        |    > [add_to_cart · D0142 · 28ms ✓]       |  Total         Rs 180  |
|  > Spicy veg Rs 300  |    > [preview_order · 31ms ✓]             |  (No fees or taxes)    |
|  > Biryani Pune      |                                           |                        |
|  > Yesterday lunch   |    +-----------------------------------+  |  [Preview order]       |
|                      |    | ORDER PREVIEW            4:52 left|  |                        |
|                      |    | Dosa Junction 7 · Pune            |  |  --- Active Order ---  |
|                      |    | 1x Mysore Masala Dosa      Rs 180 |  |  ORD-8F3A · PREPARING  |
|                      |    | ETA ~21 min · Total Rs 180        |  |  [●]-[●]-[●]-[○]-[○]   |
|                      |    | Reply "yes" to place this order.  |  |  [Cancel disabled]     |
|  ------------------  |    +-----------------------------------+  |                        |
|  (A) Asha · Pune     |                                           |                        |
|  veg · no peanut     |  +-------------------------------------+  |                        |
|  [Log out]           |  | Ask Twiggy Genie to order...  [🎤][↑]|  |                        |
|                      |  +-------------------------------------+  |                        |
+----------------------+-------------------------------------------+------------------------+
```

### 3.2 Phone (< 768px) — Single Column + Drawer + Bottom Sheet

```text
+-----------------------------------+
| [=] Twiggy Genie      [Cart 1]    |
+-----------------------------------+
|                                   |
|  User:                            |
|   [Spicy veg under Rs 300,        |
|    no peanuts]                    |
|                                   |
|  Genie:                           |
|   > [search_restaurants ✓]        |
|   > [preview_order ✓]             |
|   +-----------------------------+ |
|   | PREVIEW · Rs 180 · 21 min   | |
|   | Reply "yes" to place order  | |
|   +-----------------------------+ |
|                                   |
+-----------------------------------+
| [Ask to order...          [🎤][↑]]|
+-----------------------------------+
| === Cart (1) · Rs 180 · 21 min == |  <-- Tappable bar expands Bottom Sheet
+-----------------------------------+
```

Expanded Bottom Sheet on phone: slides up to ~75% height showing full cart items, `[-]`/`[+]`/`[Remove]` controls, budget warning, or live Order Tracker.

---

## 4. Page Specifications

### 4.1 Login (`/login`)
- Centered white card (`max-width: 400px`) on `#F9FAFB` backdrop with Twiggy Genie wordmark + custom minimal logo mark.
- Fields: Email, Password (show/hide toggle).
- Primary pill button: **Log in** (`#1D56D6`).
- Link: *New here? Create an account* -> `/signup`.
- Error state: inline `#B91C1C` banner for wrong credentials or `429 RATE_LIMITED`.

### 4.2 Signup (`/signup`)
- Centered card (`max-width: 460px`).
- Fields:
  - Name, Email, Password (min length hint)
  - City selector (the 6 dataset cities)
  - Address (optional default: city centre)
  - Diet pill selector: `veg` | `jain` | `eggetarian` | `nonveg`
  - Allergens multi-select pills: `peanut`, `tree_nut`, `dairy`, `gluten`, `soy`, `egg`, `shellfish`, `fish`
  - Default budget (Rs integer input, e.g., `500`)
- Primary pill button: **Create account** -> redirects to chat Home.

### 4.3 Chat / Home (`/`)
- **Sidebar:**
  - Primary pill/outline button: **New order** (clears active conversation context).
  - Nav items: **Home**, **My orders**, **Profile**, **Connect AI app**.
  - **Chat history:** list of past conversations (`title`, relative time, hover delete icon).
  - Footer: user initials avatar, name, city, active diet + allergen micro-badge, **Log out**.
- **Empty / Home State:**
  - Centered greeting: *"What are you craving in `<City>`?"*
  - Active safety summary line: e.g., `Vegetarian · No peanut · Soft budget Rs 500`
  - Suggestion pills (clickable to fill/send): e.g., *"Spicy veg under Rs 300"*, *"Quick meal under 25 min"*, *"Show me dinner ideas"*
  - **"Your usual" row (G2):** shown only when user has past orders; displays compact cards (restaurant, top dishes, Rs total, *"Order again"* pill that triggers a safe chat reorder flow).
- **Active Chat State:** scrollable thread with user bubbles, streaming Genie replies, collapsible tool trace rows, inline Preview Card / High-Value Warning / Order Confirmation card, and live right rail.

### 4.4 My Orders (`/orders`)
- List of user's orders newest-first.
- Each card: `order_id`, restaurant name, city, item summary, `Rs total`, ETA, timestamp, live status badge (`PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, `CANCELLED`).
- Visual 5-step horizontal progress bar for non-cancelled orders.
- **Cancel order** pill button enabled **only** in `PLACED` or `ACCEPTED` (triggers confirmation dialog before calling `POST /api/orders/{order_id}/cancel`). In later stages button is absent/replaced with `"Cannot cancel after ACCEPTED"` secondary text (`C4`: no dead buttons).
- Auto-refreshes every 5s (**Proposed**) while any displayed order is non-terminal.

### 4.5 Profile (`/profile`)
- Editable form backed by `PATCH /api/profile` (explicit note: *"AI assistants over MCP cannot edit your profile or address."*).
- Fields: Name, City, Delivery Address, Diet pill selector, Allergens multi-select pills, Default Budget (Rs, note: *"Warning only — request budgets are hard limits"*).
- Save changes button with disabled state when clean, inline success toast on save.

### 4.6 Connect AI App (`/connect`)
- Clear intro explaining remote MCP endpoint URL: `<PUBLIC_BASE_URL>/mcp` (copy button).
- **Personal MCP Tokens section:**
  - Form: Label input + **Generate token** pill button.
  - One-time reveal banner showing raw bearer token with **Copy** button and warning: *"This token is shown only once. Store it safely."*
  - Table of existing tokens: Label, Created, Expires, Status (Active / Revoked), **Revoke** button.
- **Copy-paste client config tabs:** `Claude Desktop`, `Cursor`, `MCP Inspector` (showing exact Streamable HTTP URL + `Authorization: Bearer <YOUR_TOKEN>` header snippet).

---

## 5. Components & All States

| Component | Default | Hover / Active | Loading / Streaming | Error / Special States |
|---|---|---|---|---|
| **Message Bubble** | User: `#F0F1F3`, right-aligned. Assistant: transparent/white, left-aligned. | Subtle copy button on assistant hover (**Proposed**). | Animated cursor pulse during SSE `token` streaming. | Error reply shows `#FEF2F2` tint border + retry hint. |
| **Chat Composer Input** | Large rounded (`24px`), `#FFFFFF`, border `#E4E6EB`, placeholder, mic button (B1, hidden if unsupported), blue send pill `[↑]`. | Focus ring `2px solid #1D56D6`. | Stop / disabled spinner while turn streams (prevents duplicate sends). | Rate-limited disables send briefly with countdown message. |
| **Suggestion Pill** | `#FFFFFF` with `#E4E6EB` border, `#1C1E21` text, `9999px` radius. | Background `#F0F1F3`, subtle lift border. | Disabled while streaming. | Hidden once conversation starts. |
| **Tool Trace Pill** | Compact collapsible row above assistant reply: icon + tool name + short summary + duration. | Expands to show sanitized `args` JSON + status (never secrets or `description`). | Pulsing dot + `"Running search_restaurants..."` (`tool_start`). | Error pill tinted `#FEF2F2`, `#B91C1C` text showing exact code (e.g., `ALLERGEN_BLOCKED`). |
| **Live Cart Panel / Bottom Sheet** | Restaurant header, open dot, item rows with `dish_id`, `[-] qty [+]`, delete icon, Rs total, `"No fees or taxes"`, ETA, **Preview order** pill button. | Button hover `#1746B3`; qty buttons highlight `#F0F1F3`. | Skeleton shimmer during cart update. | **Empty:** *"Your cart is empty — ask Genie to add a dish."*<br>**Budget warning:** amber banner `#FFFBEB` (*"Above your profile budget of Rs 500"*).<br>**Closed:** red notice `#FEF2F2`. |
| **Preview Card** | Crisp card inside chat: header `"Order Preview"`, live countdown timer to `expires_at` (5:00 -> 0:00), restaurant + address, itemized rows, total Rs, ETA, prompt *"Reply 'yes' to place this order."* | — | — | **Expired:** dimmed card with `#65676B` badge `"Preview expired — ask to preview again"` (cannot place).<br>**Superseded:** `"Cart changed — ask for an updated preview"`. |
| **High-Value Warning** | Shown inside Preview Card when `total > 2000`: `#FFFBEB` background, `#B45309` warning icon/border. | — | — | **Step 0:** *"Order is Rs X (above Rs 2000). Two confirmations required."*<br>**Step 1 (after 1st yes):** highlighted `"Final check: reply 'yes' again to confirm placing Rs X."` |
| **Order Tracker** | Right-rail / Orders card with `order_id`, 5 connected steps (`PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`), ETA & elapsed time, **Cancel order** button. | Active step pulses subtly in `#1D56D6`. | Initial fetch skeleton. | **`CANCELLED`:** grey/red badge with cancellation timestamp, progress bar frozen.<br>**Past `ACCEPTED`:** Cancel button removed (not dead). |

---

## 6. Global Empty, Loading, Error & Groq-Limit States

- **Empty states:** Clear one-line explanation + one primary next action (no blank screens).
  - *No orders yet:* *"No orders yet. Start a chat to place your first order."* + **New order** pill.
  - *No tokens yet:* *"No AI app tokens created. Generate one to connect Claude Desktop or Cursor."*
  - *No chat history:* *"Your past orders chats will appear here."*
- **Loading states:** Lightweight grey pulse skeletons (`#F0F1F3`) matching card geometry; streaming indicator inside chat composer area.
- **Error states:** Friendly plain-English message + exact canonical code badge (`ALLERGEN_BLOCKED`, `RESTAURANT_CLOSED`, etc.) when relevant + clear recovery action (e.g., *"Try a safe alternative"* or *"Retry"*).
- **"Groq limit reached" state:** Dedicated calm amber/red inline banner when SSE emits `error` with `code: "RATE_LIMITED"` (all Groq models hit `429`):
  > *"Genie hit the Groq free-plan rate limit right now. Your cart is safe — wait a few seconds and tap **Retry**."*
  Includes working **Retry** button that re-sends the message.

---

## 7. Accessibility Checklist

- **Contrast:** Primary text `#1C1E21` on `#FFFFFF` (~16:1); secondary `#65676B` on `#FFFFFF` (~5.7:1, passes WCAG AA); accent `#1D56D6` with `#FFFFFF` button text (~6.4:1, passes WCAG AA).
- **Keyboard navigation:** All sidebar links, pills, cart qty controls, token copy buttons, modals, and bottom sheet reachable via `Tab`, activatable via `Enter`/`Space`; `Esc` closes modals/bottom sheet.
- **Focus visibility:** Clear `2px solid #1D56D6` outline with `2px` offset on `:focus-visible`.
- **ARIA & Screen readers:**
  - `aria-live="polite"` on streaming assistant message region and order status updates.
  - `role="dialog"` + focus trap on mobile cart bottom sheet and cancel-order confirm modal.
  - Icon-only buttons (`[↑]`, `[🎤]`, `[-]`, `[+]`, delete, copy, menu toggle) have explicit `aria-label`.
- **No colour-only status:** Every badge (`PLACED`, `DELIVERED`, `ALLERGEN_BLOCKED`, `Closed`) pairs colour with an icon and text label.
- **Reduced motion:** Respects `@media (prefers-reduced-motion: reduce)` by disabling pulse/slide animations.

---

## 8. Brand Originality Check

- Product name: **Twiggy Genie** (original).
- Icons: standard open-source minimal stroke icons (`lucide-react` **Proposed**), zero third-party AI logos or mascots.
- Copy: food-ordering tone focused on clarity, safety, and honesty.
- Colour palette: explicitly neutral white/grey canvas with `#1D56D6` blue accent — no Meta gradients, rings, or branding marks.
