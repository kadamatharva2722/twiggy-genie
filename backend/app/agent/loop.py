from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.agent.confirm import is_clear_yes
from app.agent.constraints import (
    clear_saved_budget,
    extract_constraints,
    format_unsupported_allergy_reply,
    inject_constraints,
    merge_saved_constraints,
    wants_to_order,
)
from app.agent.llm_client import GroqLLMClient, LLMClient
from app.agent.mcp_client import (
    AGENT_ALLOWED_TOOL_SET,
    compact_tool_result,
    open_mcp_session,
    parse_mcp_result,
    to_openai_tool_schemas,
)
from app.agent.prompts import build_system_prompt
from app.agent.multi_order import (
    MAX_WAITING_RESTAURANTS,
    conflict_suggestions,
    enqueue_restaurant_item,
    find_matching_queue_index,
    is_keep_cart,
    is_order_both,
    is_preview_request,
    match_replace_button,
    mentions_saved_next_order,
    next_order_to_queue_entry,
    normalize_queue,
    queue_entry_to_next_order,
    remove_dish_from_queue,
    snapshot_cart_as_next_order,
)
from app.agent.suggestions import (
    extract_suggestions_line,
    filter_suggestions,
    strip_bold_markdown,
)
from app.agent.swap import (
    find_similar_replacement,
    is_swap_request,
    resolve_target_item,
)
from app.config import get_settings
from app.errors import AppError, ErrorCode
from app.models.auth import CreateTokenRequest, UserResponse
from app.repos import carts as carts_repo
from app.repos import conversations as conv_repo
from app.repos import dishes as dishes_repo
from app.repos import restaurants as restaurants_repo
from app.repos import tokens as tokens_repo
from app.services import auth_service
from app.services.eta import calculate_eta_minutes, haversine_km
from app.services.guardrails import compute_cart_hash

logger = logging.getLogger(__name__)

MAX_HISTORY_MESSAGES = 8
OUT_OF_SCOPE_SENTINEL = "OUT_OF_SCOPE"
OUT_OF_SCOPE_REPLY = "I can only help with food orders on Twiggy. What would you like to eat?"


def _sse_event(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


def _format_preview_message(
    preview: dict[str, Any],
    *,
    expired_refresh: bool = False,
    alternatives: list[dict[str, Any]] | None = None,
    replaced_note: str | None = None,
) -> str:
    items_txt = ", ".join(
        f"{it['quantity']}x {it['name']} (Rs {it['line_total']})"
        for it in preview.get("items", [])
    )
    prefix = "Your previous preview expired, so I created a fresh preview: " if expired_refresh else "Here is your order preview: "
    lead = f"{replaced_note} " if replaced_note else ""
    msg = (
        f"{lead}{prefix}{items_txt} from {preview['restaurant_name']}. "
        f"Total Rs {preview['total']}, ETA ~{preview['eta_minutes']} min."
    )
    if preview.get("budget_warning_message"):
        msg += f" Note: {preview['budget_warning_message']}"
    if alternatives:
        alt_bits = [
            f"{a['name']} from {a['restaurant_name']} (Rs {a['price']}, ~{a['eta_minutes']} min)"
            for a in alternatives[:2]
        ]
        msg += " Other safe options: " + "; ".join(alt_bits) + "."
    if preview.get("requires_high_value_confirmation"):
        msg += " This order is above Rs 2000 and will require two confirmations. Reply 'yes' to continue."
    else:
        msg += " Reply 'yes' to place this order."
    return msg


async def _check_spice_and_eta_before_add(
    db: AsyncDatabase,
    user: UserResponse,
    call_args: dict[str, Any],
    saved_constraints: dict[str, Any],
) -> dict[str, str] | None:
    """Enforce code-extracted min_spice and max_eta_minutes before calling add_to_cart."""
    min_spice = saved_constraints.get("min_spice")
    max_eta = saved_constraints.get("max_eta_minutes")
    if min_spice is None and max_eta is None:
        return None

    qty = call_args.get("quantity", 1)
    if call_args.get("mode") == "set" and qty == 0:
        return None  # Always allow removing an item

    dish_id = call_args.get("dish_id")
    if not isinstance(dish_id, str) or not dish_id:
        return None

    dish = await dishes_repo.get_dish_by_id(db, dish_id)
    if dish is None:
        return None  # Let MCP return NOT_FOUND

    if min_spice is not None and int(dish.get("spice_level", 0)) < int(min_spice):
        return {
            "code": "INVALID_INPUT",
            "message": (
                f"Dish {dish_id} ({dish.get('name')}) has spice level {dish.get('spice_level')}, "
                f"below the requested minimum spice level {min_spice}. Pick a spicier safe dish."
            ),
        }

    if max_eta is not None:
        rest = await restaurants_repo.get_restaurant_by_id(db, dish["restaurant_id"])
        if rest is not None:
            dist_km = haversine_km(user.lat, user.lng, float(rest["lat"]), float(rest["lng"]))
            eta = calculate_eta_minutes(int(dish["prep_minutes"]), dist_km)
            if eta > int(max_eta):
                return {
                    "code": "INVALID_INPUT",
                    "message": (
                        f"Dish {dish_id} ({dish.get('name')}) has ETA ~{eta} min, "
                        f"above the requested maximum {max_eta} min. Pick a faster safe dish."
                    ),
                }
    return None


def _build_fallback_reply_from_tools(
    *,
    search_ran: bool,
    search_candidates: list[dict[str, Any]],
    last_tool_error: str | None,
) -> str:
    """Factual fallback when LLM stays empty after retry (never misblame step limit)."""
    if search_ran and not search_candidates:
        return "I couldn't find any matching safe options for your request in your city."
    if search_candidates:
        top = search_candidates[:3]
        opts = "; ".join(
            f"{c['name']} from {c['restaurant_name']} (Rs {c['price']}, ~{c['eta_minutes']} min)"
            for c in top
        )
        return f"Here are matching safe options I found: {opts}."
    if last_tool_error:
        return last_tool_error
    return "I couldn't complete a reply right now. Please try again."


_HONEST_EMPTY_RE = (
    "couldn't find",
    "could not find",
    "cannot find",
    "no matching",
    "not available",
    "doesn't exist",
    "does not exist",
    "no open",
    "no dishes",
    "no restaurants",
    "none match",
    "nothing matched",
    "sorry",
    "can't find",
    "can't offer",
    "cannot offer",
)


def _has_honest_empty_phrase(text: str) -> bool:
    norm = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u202f", " ").lower()
    return any(p in norm for p in _HONEST_EMPTY_RE)


def _collect_search_candidates(data: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for r in data.get("restaurants", []):
        if not r.get("is_open"):
            continue
        r_name = r.get("name", "")
        for d in r.get("matching_dishes", []):
            candidates.append(
                {
                    "dish_id": d["dish_id"],
                    "name": d["name"],
                    "price": d["price"],
                    "eta_minutes": d.get("eta_minutes"),
                    "restaurant_name": r_name,
                }
            )
    return candidates


def _make_pending_confirmation(preview: dict[str, Any], cart_hash: str) -> dict[str, Any]:
    expires_raw = preview["expires_at"]
    if isinstance(expires_raw, str):
        expires_at = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
    else:
        expires_at = expires_raw
    return {
        "confirmation_id": preview["confirmation_id"],
        "cart_hash": cart_hash,
        "total": int(preview["total"]),
        "expires_at": expires_at,
        "requires_high_value": bool(preview.get("requires_high_value_confirmation", False)),
        "high_value_step": 0,
    }


async def _compute_live_cart_hash(db: AsyncDatabase, user_id: str) -> str | None:
    cart = await carts_repo.get_cart_by_user(db, user_id)
    if cart is None or not cart.get("items") or not cart.get("restaurant_id"):
        return None
    qty_map = {it["dish_id"]: int(it["quantity"]) for it in cart["items"]}
    dishes_map = await dishes_repo.get_dishes_by_ids(db, list(qty_map.keys()))
    if len(dishes_map) != len(qty_map):
        return None
    dishes_with_qty = [(dishes_map[did], q) for did, q in qty_map.items()]
    return compute_cart_hash(str(cart["restaurant_id"]), dishes_with_qty)


def _trim_history(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    trimmed: list[dict[str, Any]] = []
    for m in messages[-MAX_HISTORY_MESSAGES:]:
        if m.get("role") in {"user", "assistant"} and isinstance(m.get("content"), str):
            trimmed.append({"role": m["role"], "content": m["content"][:500]})
    return trimmed


async def stream_chat_turn(
    db: AsyncDatabase,
    user: UserResponse,
    *,
    message: str,
    conversation_id: str | None = None,
    llm_client: LLMClient | None = None,
    mcp_url: str | None = None,
) -> AsyncIterator[str]:
    """Execute one Genie turn over SSE using a real per-user 'mcp' token and 7-tool allowlist."""
    settings = get_settings()
    start_time = time.monotonic()
    target_mcp_url = mcp_url or settings.MCP_SERVER_URL
    llm = llm_client or GroqLLMClient()

    # Load or create conversation (strictly scoped to current user!)
    if conversation_id is not None:
        conv = await conv_repo.get_conversation_for_user(db, user.id, conversation_id)
        if conv is None:
            raise AppError(ErrorCode.NOT_FOUND, "Conversation not found.", 404)
    else:
        conv = await conv_repo.create_conversation(db, user.id, title=message)

    conv_id = str(conv["_id"])
    history: list[dict[str, Any]] = list(conv.get("messages") or [])
    saved_constraints: dict[str, Any] = dict(
        conv.get("saved_constraints")
        or {
            "diet": None,
            "exclude_allergens": [],
            "max_total": None,
            "min_spice": None,
            "max_spice": None,
            "max_eta_minutes": None,
        }
    )
    pending: dict[str, Any] | None = conv.get("pending_confirmation")
    pending_conflict: dict[str, Any] | None = conv.get("pending_conflict")
    order_queue: list[dict[str, Any]] = normalize_queue(
        conv.get("order_queue"), conv.get("next_order")
    )
    next_order: dict[str, Any] | None = (
        queue_entry_to_next_order(order_queue[0]) if order_queue else None
    )

    # Metrics for the 'done' event (used by evals)
    model_used = ""
    model_calls = 0
    tool_calls = 0
    prompt_tokens = 0
    completion_tokens = 0
    fallback_count = 0

    def _done_event() -> str:
        latency_ms = int((time.monotonic() - start_time) * 1000)
        return _sse_event(
            "done",
            {
                "conversation_id": conv_id,
                "model": model_used,
                "model_calls": model_calls,
                "tool_calls": tool_calls,
                "tokens": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                },
                "latency_ms": latency_ms,
                "fallback_count": fallback_count,
            },
        )

    now = datetime.now(timezone.utc)
    history.append({"role": "user", "content": message, "created_at": now})

    # Issue a short-lived 'mcp' bearer token strictly for this turn; revoked in finally.
    raw_mcp_token, mcp_token_info = await auth_service.create_mcp_token(
        db,
        user.id,
        CreateTokenRequest(label="Genie chat turn"),
    )

    try:
        # ------------------------------------------------------------------
        # Path A: User replied with a clear YES to a pending preview from an
        # EARLIER turn (valid ONLY for the very next user message).
        # ------------------------------------------------------------------
        if pending is not None and is_clear_yes(message):
            live_hash = await _compute_live_cart_hash(db, user.id)
            if live_hash is None or live_hash != pending.get("cart_hash"):
                # Cart changed outside this conversation (or emptied) — cancel the yes!
                pending = None
                async with open_mcp_session(target_mcp_url, raw_mcp_token) as session:
                    if live_hash is None:
                        reply = (
                            "Your cart is empty or changed since the preview, so I did not place "
                            "an order. What would you like to order?"
                        )
                    else:
                        tool_calls += 1
                        yield _sse_event("tool_start", {"call_id": "tc_refresh", "tool": "preview_order", "args": {}})
                        p_res = await session.call_tool("preview_order", {})
                        p_data = parse_mcp_result(p_res)
                        if p_res.is_error:
                            yield _sse_event("tool_end", {"call_id": "tc_refresh", "tool": "preview_order", "status": "error", "error_code": p_data.get("code"), "summary": p_data.get("message", "")})
                            reply = f"Your cart changed and could not be previewed: {p_data.get('message', 'Error')}"
                        else:
                            new_hash = await _compute_live_cart_hash(db, user.id)
                            pending = _make_pending_confirmation(p_data, new_hash or "")
                            yield _sse_event("tool_end", {"call_id": "tc_refresh", "tool": "preview_order", "status": "ok", "error_code": None, "summary": f"Rs {p_data['total']}"})
                            yield _sse_event("preview", p_data)
                            reply = (
                                "Your cart changed since the last preview, so I did not place the order. "
                                + _format_preview_message(p_data)
                            )
                history.append({"role": "assistant", "content": reply, "created_at": datetime.now(timezone.utc)})
                await conv_repo.update_conversation_state(db, user.id, conv_id, messages=history, saved_constraints=saved_constraints, pending_confirmation=pending)
                yield _sse_event("token", {"text": reply})
                yield _done_event()
                return

            # Check expiry in code (never order automatically on expired preview!)
            expires_at = pending["expires_at"]
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= now:
                async with open_mcp_session(target_mcp_url, raw_mcp_token) as session:
                    tool_calls += 1
                    yield _sse_event("tool_start", {"call_id": "tc_repreview", "tool": "preview_order", "args": {}})
                    p_res = await session.call_tool("preview_order", {})
                    p_data = parse_mcp_result(p_res)
                    if p_res.is_error:
                        pending = None
                        yield _sse_event("tool_end", {"call_id": "tc_repreview", "tool": "preview_order", "status": "error", "error_code": p_data.get("code"), "summary": p_data.get("message", "")})
                        reply = f"Your previous preview expired and could not be refreshed: {p_data.get('message', '')}"
                    else:
                        new_hash = await _compute_live_cart_hash(db, user.id)
                        pending = _make_pending_confirmation(p_data, new_hash or "")
                        yield _sse_event("tool_end", {"call_id": "tc_repreview", "tool": "preview_order", "status": "ok", "error_code": None, "summary": f"Rs {p_data['total']}"})
                        yield _sse_event("preview", p_data)
                        reply = _format_preview_message(p_data, expired_refresh=True)
                history.append({"role": "assistant", "content": reply, "created_at": datetime.now(timezone.utc)})
                await conv_repo.update_conversation_state(db, user.id, conv_id, messages=history, saved_constraints=saved_constraints, pending_confirmation=pending)
                yield _sse_event("token", {"text": reply})
                yield _done_event()
                return

            # Second confirmation gate strictly above HIGH_VALUE_THRESHOLD
            if pending.get("requires_high_value") and pending.get("high_value_step", 0) == 0:
                pending = dict(pending)
                pending["high_value_step"] = 1
                reply = (
                    f"This order is Rs {pending['total']}, which is above Rs {settings.HIGH_VALUE_THRESHOLD}. "
                    "Please reply 'yes' a second time to confirm placing it."
                )
                history.append({"role": "assistant", "content": reply, "created_at": datetime.now(timezone.utc)})
                await conv_repo.update_conversation_state(db, user.id, conv_id, messages=history, saved_constraints=saved_constraints, pending_confirmation=pending)
                yield _sse_event("token", {"text": reply})
                yield _done_event()
                return

            # Confirmed! Backend code (NEVER the model) invokes place_order via /mcp.
            confirm_hv = bool(pending.get("requires_high_value", False))
            cid = str(pending["confirmation_id"])
            async with open_mcp_session(target_mcp_url, raw_mcp_token) as session:
                tool_calls += 1
                t0 = time.monotonic()
                yield _sse_event(
                    "tool_start",
                    {"call_id": "tc_place", "tool": "place_order", "args": {"confirmation_id": cid, "confirm_high_value": confirm_hv}},
                )
                po_res = await session.call_tool(
                    "place_order",
                    {"confirmation_id": cid, "confirm_high_value": confirm_hv},
                )
                po_data = parse_mcp_result(po_res)
                dur_ms = int((time.monotonic() - t0) * 1000)
                pending = None
                promoted_preview: dict[str, Any] | None = None
                if po_res.is_error:
                    yield _sse_event(
                        "tool_end",
                        {"call_id": "tc_place", "tool": "place_order", "status": "error", "error_code": po_data.get("code"), "duration_ms": dur_ms, "summary": po_data.get("message", "")},
                    )
                    reply = f"I could not place the order ({po_data.get('code')}): {po_data.get('message', '')}"
                else:
                    # Keep diet & allergens for the conversation; clear saved budget after order!
                    saved_constraints = clear_saved_budget(saved_constraints)
                    yield _sse_event(
                        "tool_end",
                        {"call_id": "tc_place", "tool": "place_order", "status": "ok", "error_code": None, "duration_ms": dur_ms, "summary": po_data["order_id"]},
                    )
                    yield _sse_event("order", {"order": po_data})
                    yield _sse_event("cart", {"is_empty": True, "items": [], "total": 0})
                    reply = (
                        f"Order placed! ID: {po_data['order_id']} from {po_data['restaurant_name']} "
                        f"for Rs {po_data['total']} (status: {po_data['status']}, ETA ~{po_data['eta_minutes']} min)."
                    )

                    # Rule 2 & 4: if waiting restaurants are queued in order_queue,
                    # pop the first one, run normal safety checks, add all its dishes
                    # to the fresh cart, and show a NEW preview CARD with Confirm and Cancel.
                    # NEVER place it without a new yes!
                    if order_queue:
                        queued_entry = order_queue[0]
                        order_queue = order_queue[1:]
                        next_order = (
                            queue_entry_to_next_order(order_queue[0]) if order_queue else None
                        )
                        pending_conflict = None
                        yield _sse_event("order_queue", {"order_queue": order_queue})
                        yield _sse_event("next_order", {"next_order": next_order})

                        add_items = [
                            {"dish_id": str(it["dish_id"]), "quantity": int(it["quantity"])}
                            for it in queued_entry.get("items") or []
                        ]
                        q_label = ", ".join(str(it["name"]) for it in queued_entry.get("items") or [])

                        queued_ok = True
                        queued_err_msg = ""
                        last_cart_data: dict[str, Any] | None = None
                        for q_idx, qi in enumerate(add_items):
                            tool_calls += 1
                            t_q = time.monotonic()
                            q_args = inject_constraints("add_to_cart", qi, saved_constraints)
                            yield _sse_event("tool_start", {"call_id": f"tc_next_add_{q_idx}", "tool": "add_to_cart", "args": q_args})
                            q_res = await session.call_tool("add_to_cart", q_args)
                            q_dur = int((time.monotonic() - t_q) * 1000)
                            q_data = parse_mcp_result(q_res)
                            if q_res.is_error:
                                queued_ok = False
                                queued_err_msg = q_data.get("message") or "It is no longer available."
                                yield _sse_event("tool_end", {"call_id": f"tc_next_add_{q_idx}", "tool": "add_to_cart", "status": "error", "error_code": q_data.get("code"), "duration_ms": q_dur, "summary": queued_err_msg})
                                break
                            last_cart_data = q_data
                            yield _sse_event("tool_end", {"call_id": f"tc_next_add_{q_idx}", "tool": "add_to_cart", "status": "ok", "error_code": None, "duration_ms": q_dur, "summary": f"total Rs {q_data.get('total', 0)}"})

                        if queued_ok and last_cart_data is not None:
                            yield _sse_event("cart", last_cart_data)
                            tool_calls += 1
                            t_p = time.monotonic()
                            p_args = inject_constraints("preview_order", {}, saved_constraints)
                            yield _sse_event("tool_start", {"call_id": "tc_next_preview", "tool": "preview_order", "args": p_args})
                            p_res = await session.call_tool("preview_order", p_args)
                            p_dur = int((time.monotonic() - t_p) * 1000)
                            p_data = parse_mcp_result(p_res)
                            if p_res.is_error:
                                yield _sse_event("tool_end", {"call_id": "tc_next_preview", "tool": "preview_order", "status": "error", "error_code": p_data.get("code"), "duration_ms": p_dur, "summary": p_data.get("message", "")})
                                reply += (
                                    f" Next up, I added {q_label} to your cart, but could not preview it: "
                                    f"{p_data.get('message', 'Please check your cart.')}"
                                )
                            else:
                                new_hash = await _compute_live_cart_hash(db, user.id)
                                pending = _make_pending_confirmation(p_data, new_hash or "")
                                promoted_preview = p_data
                                yield _sse_event("tool_end", {"call_id": "tc_next_preview", "tool": "preview_order", "status": "ok", "error_code": None, "duration_ms": p_dur, "summary": f"Rs {p_data.get('total', 0)}"})
                                yield _sse_event("preview", p_data)
                                reply += (
                                    f" Next up, I added your saved order ({q_label}) and prepared a preview. "
                                    + _format_preview_message(p_data)
                                )
                        else:
                            reply += (
                                f" However, I could not add your next order ({q_label}): "
                                f"{queued_err_msg}"
                            )

            msg_doc: dict[str, Any] = {
                "role": "assistant",
                "content": reply,
                "created_at": datetime.now(timezone.utc),
            }
            if promoted_preview is not None:
                msg_doc["preview"] = promoted_preview
            history.append(msg_doc)
            await conv_repo.update_conversation_state(
                db,
                user.id,
                conv_id,
                messages=history,
                saved_constraints=saved_constraints,
                pending_confirmation=pending,
                pending_conflict=pending_conflict,
                next_order=next_order,
                order_queue=order_queue,
            )
            yield _sse_event("suggestions", {"items": []})
            yield _sse_event("token", {"text": reply})
            yield _done_event()
            return

        # ------------------------------------------------------------------
        # Path B: Any other message (including "no" or "yes but make it two")
        # immediately cancels any pending preview.
        # ------------------------------------------------------------------
        pending = None

        # Deterministic handlers for restaurant-conflict buttons, next-order swap,
        # and "preview my order" (no LLM round-trip needed!).
        pre_cart_doc = await carts_repo.get_cart_by_user(db, user.id)
        pre_cart_items = list((pre_cart_doc or {}).get("items") or [])
        replace_target = match_replace_button(
            message, pending_conflict=pending_conflict, next_order=next_order
        )
        want_order_both = pending_conflict is not None and is_order_both(message)
        want_keep_cart = is_keep_cart(message, pre_cart_items) and (
            pending_conflict is not None or bool(pre_cart_items)
        )
        want_swap_idx = (
            find_matching_queue_index(message, order_queue)
            if (
                order_queue
                and not is_clear_yes(message)
                and not want_order_both
                and not want_keep_cart
                and not replace_target
                and not is_preview_request(message)
            )
            else None
        )
        want_swap_next = want_swap_idx is not None
        want_preview_now = is_preview_request(message)

        if want_order_both or want_keep_cart or replace_target or want_swap_next or want_preview_now:
            reply = ""
            suggestions_out: list[str] = []
            need_preview = False
            preview_lead = ""
            saved_preview_doc: dict[str, Any] | None = None
            async with open_mcp_session(target_mcp_url, raw_mcp_token) as session:
                if want_order_both and pending_conflict is not None:
                    active_rest_id = str(pre_cart_doc["restaurant_id"]) if (pre_cart_doc and pre_cart_doc.get("items")) else None
                    new_q, ok_q, reason_q = enqueue_restaurant_item(
                        order_queue,
                        active_restaurant_id=active_rest_id,
                        item=pending_conflict,
                    )
                    if not ok_q and reason_q == "limit_reached":
                        pending_conflict = None
                        reply = (
                            "You can have at most 3 restaurants queued at once (1 active and 2 waiting). "
                            "Remove one first to add another."
                        )
                    else:
                        order_queue = new_q
                        next_order = queue_entry_to_next_order(order_queue[0]) if order_queue else None
                        pending_conflict = None
                        yield _sse_event("order_queue", {"order_queue": order_queue})
                        yield _sse_event("next_order", {"next_order": next_order})
                        preview_lead = "I'll place these one at a time."
                        need_preview = True

                elif want_keep_cart:
                    pending_conflict = None
                    preview_lead = "Keeping your current cart."
                    need_preview = True

                elif replace_target == "conflict" and pending_conflict is not None:
                    c_item = dict(pending_conflict)
                    tool_calls += 1
                    t0_r = time.monotonic()
                    r_args = inject_constraints(
                        "add_to_cart",
                        {
                            "dish_id": str(c_item["dish_id"]),
                            "quantity": int(c_item["quantity"]),
                            "replace_cart": True,
                        },
                        saved_constraints,
                    )
                    yield _sse_event("tool_start", {"call_id": "tc_replace_conflict", "tool": "add_to_cart", "args": r_args})
                    r_res = await session.call_tool("add_to_cart", r_args)
                    dur_r = int((time.monotonic() - t0_r) * 1000)
                    r_data = parse_mcp_result(r_res)
                    if r_res.is_error:
                        yield _sse_event("tool_end", {"call_id": "tc_replace_conflict", "tool": "add_to_cart", "status": "error", "error_code": r_data.get("code"), "duration_ms": dur_r, "summary": r_data.get("message", "")})
                        reply = (
                            f"I could not replace your cart with {c_item['name']}: "
                            f"{r_data.get('message', 'Your cart was left unchanged.')}"
                        )
                    else:
                        order_queue = remove_dish_from_queue(order_queue, str(c_item["dish_id"]))
                        next_order = queue_entry_to_next_order(order_queue[0]) if order_queue else None
                        pending_conflict = None
                        yield _sse_event("order_queue", {"order_queue": order_queue})
                        yield _sse_event("next_order", {"next_order": next_order})
                        yield _sse_event("tool_end", {"call_id": "tc_replace_conflict", "tool": "add_to_cart", "status": "ok", "error_code": None, "duration_ms": dur_r, "summary": f"total Rs {r_data.get('total', 0)}"})
                        yield _sse_event("cart", r_data)
                        preview_lead = f"Replaced your cart with {c_item['quantity']}x {c_item['name']}."
                        need_preview = True

                elif (replace_target == "next_order" or want_swap_next) and order_queue:
                    target_idx = want_swap_idx if want_swap_idx is not None else 0
                    queued_entry = dict(order_queue[target_idx])
                    queued_first_name = str(queued_entry["items"][0]["name"])
                    old_cart = await carts_repo.get_cart_by_user(db, user.id)
                    old_rest_name = ""
                    if old_cart and old_cart.get("restaurant_id"):
                        old_rest = await restaurants_repo.get_restaurant_by_id(db, str(old_cart["restaurant_id"]))
                        old_rest_name = str((old_rest or {}).get("name", ""))
                    old_snapshot = snapshot_cart_as_next_order(old_cart, old_rest_name)

                    swap_items = [
                        {
                            "dish_id": str(it["dish_id"]),
                            "quantity": int(it["quantity"]),
                            **({"replace_cart": True} if idx == 0 else {}),
                        }
                        for idx, it in enumerate(queued_entry.get("items") or [])
                    ]

                    swap_ok = True
                    swap_err = ""
                    last_swap_cart: dict[str, Any] | None = None
                    for s_idx, si in enumerate(swap_items):
                        tool_calls += 1
                        t0_s = time.monotonic()
                        s_args = inject_constraints("add_to_cart", si, saved_constraints)
                        yield _sse_event("tool_start", {"call_id": f"tc_swap_first_{s_idx}", "tool": "add_to_cart", "args": s_args})
                        s_res = await session.call_tool("add_to_cart", s_args)
                        dur_s = int((time.monotonic() - t0_s) * 1000)
                        s_data = parse_mcp_result(s_res)
                        if s_res.is_error:
                            swap_ok = False
                            swap_err = s_data.get("message") or "Could not switch to that dish."
                            yield _sse_event("tool_end", {"call_id": f"tc_swap_first_{s_idx}", "tool": "add_to_cart", "status": "error", "error_code": s_data.get("code"), "duration_ms": dur_s, "summary": swap_err})
                            break
                        last_swap_cart = s_data
                        yield _sse_event("tool_end", {"call_id": f"tc_swap_first_{s_idx}", "tool": "add_to_cart", "status": "ok", "error_code": None, "duration_ms": dur_s, "summary": f"total Rs {s_data.get('total', 0)}"})

                    if swap_ok and last_swap_cart is not None:
                        new_q = list(order_queue)
                        if old_snapshot is not None:
                            new_q[target_idx] = next_order_to_queue_entry(old_snapshot)
                        else:
                            new_q.pop(target_idx)
                        order_queue = new_q
                        next_order = queue_entry_to_next_order(order_queue[0]) if order_queue else None
                        pending_conflict = None
                        yield _sse_event("order_queue", {"order_queue": order_queue})
                        yield _sse_event("next_order", {"next_order": next_order})
                        yield _sse_event("cart", last_swap_cart)
                        old_label = f" and saved {old_snapshot['name']} in your queue" if old_snapshot else ""
                        preview_lead = f"Switched! Putting {queued_first_name} first{old_label}."
                        need_preview = True
                    else:
                        reply = (
                            f"I could not switch to {queued_first_name}: {swap_err} "
                            "Your cart and waiting queue were left unchanged."
                        )

                elif want_preview_now:
                    pending_conflict = None
                    need_preview = True

                if need_preview:
                    live_hash_p = await _compute_live_cart_hash(db, user.id)
                    if live_hash_p is None:
                        reply = "Your cart is currently empty. What would you like to order?"
                    else:
                        tool_calls += 1
                        t0_p = time.monotonic()
                        p_args = inject_constraints("preview_order", {}, saved_constraints)
                        yield _sse_event("tool_start", {"call_id": "tc_direct_preview", "tool": "preview_order", "args": p_args})
                        p_res = await session.call_tool("preview_order", p_args)
                        dur_p = int((time.monotonic() - t0_p) * 1000)
                        p_data = parse_mcp_result(p_res)
                        if p_res.is_error:
                            yield _sse_event("tool_end", {"call_id": "tc_direct_preview", "tool": "preview_order", "status": "error", "error_code": p_data.get("code"), "duration_ms": dur_p, "summary": p_data.get("message", "")})
                            reply = f"I could not preview your cart: {p_data.get('message', '')}"
                        else:
                            yield _sse_event("tool_end", {"call_id": "tc_direct_preview", "tool": "preview_order", "status": "ok", "error_code": None, "duration_ms": dur_p, "summary": f"Rs {p_data.get('total', 0)}"})
                            yield _sse_event("preview", p_data)
                            pending = _make_pending_confirmation(p_data, live_hash_p)
                            saved_preview_doc = p_data
                            prefix = f"{preview_lead} " if preview_lead else ""
                            reply = prefix + _format_preview_message(p_data)

            msg_doc_det: dict[str, Any] = {
                "role": "assistant",
                "content": reply,
                "created_at": datetime.now(timezone.utc),
            }
            if saved_preview_doc is not None:
                msg_doc_det["preview"] = saved_preview_doc
            history.append(msg_doc_det)
            await conv_repo.update_conversation_state(
                db,
                user.id,
                conv_id,
                messages=history,
                saved_constraints=saved_constraints,
                pending_confirmation=pending,
                pending_conflict=pending_conflict,
                next_order=next_order,
                order_queue=order_queue,
            )
            yield _sse_event("suggestions", {"items": suggestions_out})
            yield _sse_event("token", {"text": reply})
            yield _done_event()
            return

        extracted = extract_constraints(message)
        if extracted.unsupported_allergies:
            reply = format_unsupported_allergy_reply(extracted.unsupported_allergies)
            history.append({"role": "assistant", "content": reply, "created_at": datetime.now(timezone.utc)})
            await conv_repo.update_conversation_state(db, user.id, conv_id, messages=history, saved_constraints=saved_constraints, pending_confirmation=None)
            yield _sse_event("token", {"text": reply})
            yield _done_event()
            return

        saved_constraints = merge_saved_constraints(saved_constraints, extracted)
        has_concrete_constraints = any(
            (
                extracted.diet is not None,
                bool(extracted.allergens),
                extracted.max_total is not None,
                extracted.min_spice is not None,
                extracted.max_spice is not None,
                extracted.max_eta_minutes is not None,
            )
        )

        # Open MCP session and expose ONLY the 7 allowed tools to the LLM (never place_order).
        async with open_mcp_session(target_mcp_url, raw_mcp_token) as session:
            tools_resp = await session.list_tools()
            llm_tools = to_openai_tool_schemas(tools_resp.tools)

            llm_messages: list[dict[str, Any]] = [
                {"role": "system", "content": build_system_prompt(user, saved_constraints)},
                *_trim_history(history),
            ]

            cart_changed_in_turn = False
            previewed_after_change = False
            latest_preview: dict[str, Any] | None = None
            search_candidates: list[dict[str, Any]] = []
            search_ran = False
            saw_zero_search = False
            last_tool_error: str | None = None
            empty_retried = False
            auto_alternatives: list[dict[str, Any]] = []
            replaced_note: str | None = None
            is_out_of_scope = False
            raw_llm_suggestions: list[str] = []
            allowed_dish_names: set[str] = {str(it["name"]) for it in pre_cart_items if it.get("name")}
            allowed_rest_names: set[str] = set()
            if pre_cart_doc and pre_cart_doc.get("restaurant_id"):
                _pr = await restaurants_repo.get_restaurant_by_id(db, str(pre_cart_doc["restaurant_id"]))
                if _pr and _pr.get("name"):
                    allowed_rest_names.add(str(_pr["name"]))
            if pending_conflict:
                if pending_conflict.get("name"):
                    allowed_dish_names.add(str(pending_conflict["name"]))
                if pending_conflict.get("restaurant_name"):
                    allowed_rest_names.add(str(pending_conflict["restaurant_name"]))
            if next_order:
                if next_order.get("name"):
                    allowed_dish_names.add(str(next_order["name"]))
                if next_order.get("restaurant_name"):
                    allowed_rest_names.add(str(next_order["restaurant_name"]))
            final_text = ""

            for _step in range(settings.MAX_AGENT_STEPS):
                try:
                    llm_resp = await llm.complete(messages=llm_messages, tools=llm_tools)
                except AppError as exc:
                    err_msg = (exc.message or "").strip() or (
                        "I ran into an error and couldn't finish your request. Please try again."
                    )
                    yield _sse_event("error", {"code": exc.code.value, "message": err_msg})
                    history.append({"role": "assistant", "content": err_msg, "created_at": datetime.now(timezone.utc)})
                    await conv_repo.update_conversation_state(db, user.id, conv_id, messages=history, saved_constraints=saved_constraints, pending_confirmation=None)
                    yield _sse_event("token", {"text": err_msg})
                    yield _done_event()
                    return

                model_calls += 1
                model_used = llm_resp.model or model_used
                prompt_tokens += llm_resp.prompt_tokens
                completion_tokens += llm_resp.completion_tokens
                if llm_resp.fallback_used:
                    fallback_count += 1

                if not llm_resp.tool_calls:
                    text_out = (llm_resp.content or "").strip()
                    if not text_out and not empty_retried:
                        # Rule C: retry ONCE on an empty reply instead of failing immediately.
                        empty_retried = True
                        continue
                    stripped_text, extracted_sugs = extract_suggestions_line(text_out)
                    stripped_text = strip_bold_markdown(stripped_text)
                    if tool_calls == 0 and stripped_text.upper() == OUT_OF_SCOPE_SENTINEL:
                        is_out_of_scope = True
                        final_text = OUT_OF_SCOPE_REPLY
                        raw_llm_suggestions = []
                    else:
                        final_text = stripped_text
                        raw_llm_suggestions = extracted_sugs
                    break

                # Append assistant tool_calls turn
                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": llm_resp.content or None,
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {"name": tc.name, "arguments": tc.arguments_raw},
                            }
                            for tc in llm_resp.tool_calls
                        ],
                    }
                )

                for tc in llm_resp.tool_calls:
                    tool_calls += 1
                    t0 = time.monotonic()

                    # Block hallucinated place_order or unknown tools safely without crashing
                    if tc.name == "place_order":
                        err_payload = {
                            "code": "INVALID_INPUT",
                            "message": "place_order is not available to the assistant. Show a preview and wait for the user's explicit yes.",
                        }
                        yield _sse_event("tool_start", {"call_id": tc.id, "tool": tc.name, "args": {}})
                        yield _sse_event("tool_end", {"call_id": tc.id, "tool": tc.name, "status": "error", "error_code": "INVALID_INPUT", "duration_ms": 0, "summary": "Blocked: assistant cannot call place_order"})
                        llm_messages.append({"role": "tool", "tool_call_id": tc.id, "name": tc.name, "content": json.dumps({"error": err_payload})})
                        continue

                    if tc.name not in AGENT_ALLOWED_TOOL_SET:
                        err_payload = {
                            "code": "NOT_FOUND",
                            "message": f"Unknown tool: {tc.name}",
                        }
                        yield _sse_event("tool_start", {"call_id": tc.id, "tool": tc.name, "args": {}})
                        yield _sse_event("tool_end", {"call_id": tc.id, "tool": tc.name, "status": "error", "error_code": "NOT_FOUND", "duration_ms": 0, "summary": "Unknown tool"})
                        llm_messages.append({"role": "tool", "tool_call_id": tc.id, "name": tc.name, "content": json.dumps({"error": err_payload})})
                        continue

                    try:
                        raw_args = json.loads(tc.arguments_raw or "{}")
                        if not isinstance(raw_args, dict):
                            raise ValueError("arguments must be a JSON object")
                    except Exception:
                        err_payload = {
                            "code": "INVALID_INPUT",
                            "message": "Tool arguments were invalid JSON. Please pass a valid JSON object.",
                        }
                        yield _sse_event("tool_start", {"call_id": tc.id, "tool": tc.name, "args": {}})
                        yield _sse_event("tool_end", {"call_id": tc.id, "tool": tc.name, "status": "error", "error_code": "INVALID_INPUT", "duration_ms": 0, "summary": "Invalid JSON args"})
                        llm_messages.append({"role": "tool", "tool_call_id": tc.id, "name": tc.name, "content": json.dumps({"error": err_payload})})
                        continue

                    # Force saved tightened constraints into tool args (model cannot drop them!)
                    call_args = inject_constraints(tc.name, raw_args, saved_constraints)

                    # Code-level pre-add check for extracted min_spice and max_eta_minutes
                    if tc.name == "add_to_cart":
                        pre_err = await _check_spice_and_eta_before_add(
                            db, user, call_args, saved_constraints
                        )
                        if pre_err is not None:
                            yield _sse_event("tool_start", {"call_id": tc.id, "tool": tc.name, "args": call_args})
                            yield _sse_event(
                                "tool_end",
                                {"call_id": tc.id, "tool": tc.name, "status": "error", "error_code": pre_err["code"], "duration_ms": 0, "summary": pre_err["message"]},
                            )
                            llm_messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.id,
                                    "name": tc.name,
                                    "content": json.dumps({"error": pre_err}),
                                }
                            )
                            continue

                    # Snapshot replaced dish info if LLM calls add_to_cart with replace_dish_id
                    pending_replace_info: tuple[str, int] | None = None
                    if tc.name == "add_to_cart" and isinstance(call_args.get("replace_dish_id"), str):
                        r_did = call_args["replace_dish_id"].strip()
                        c_doc = await carts_repo.get_cart_by_user(db, user.id)
                        for it in (c_doc or {}).get("items") or []:
                            if it["dish_id"] == r_did:
                                pending_replace_info = (str(it["name"]), int(it["quantity"]))
                                break

                    yield _sse_event("tool_start", {"call_id": tc.id, "tool": tc.name, "args": call_args})

                    mcp_res = await session.call_tool(tc.name, call_args)
                    dur_ms = int((time.monotonic() - t0) * 1000)
                    parsed = parse_mcp_result(mcp_res)

                    if mcp_res.is_error:
                        last_tool_error = parsed.get("message") or last_tool_error
                        # Capture restaurant conflict so code can build the 3 exact reply buttons
                        # and save the dish as next_order if the user picks "Order both, one by one".
                        if (
                            tc.name == "add_to_cart"
                            and parsed.get("code") == "CART_CONFLICT"
                            and call_args.get("replace_dish_id") is None
                            and isinstance(call_args.get("dish_id"), str)
                        ):
                            c_dish = await dishes_repo.get_dish_by_id(db, call_args["dish_id"])
                            if c_dish is not None:
                                c_rest = await restaurants_repo.get_restaurant_by_id(db, str(c_dish["restaurant_id"]))
                                pending_conflict = {
                                    "dish_id": str(c_dish["_id"]),
                                    "name": str(c_dish["name"]),
                                    "quantity": int(call_args.get("quantity") or 1),
                                    "restaurant_id": str(c_dish["restaurant_id"]),
                                    "restaurant_name": str((c_rest or {}).get("name", "")),
                                }
                        yield _sse_event(
                            "tool_end",
                            {"call_id": tc.id, "tool": tc.name, "status": "error", "error_code": parsed.get("code"), "duration_ms": dur_ms, "summary": parsed.get("message", "")},
                        )
                        llm_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "content": json.dumps({"error": parsed}),
                            }
                        )
                    else:
                        summary = "ok"
                        if tc.name == "search_restaurants":
                            search_ran = True
                            summary = f"{len(parsed.get('restaurants', []))} restaurant(s)"
                            for _r in parsed.get("restaurants", []):
                                if _r.get("name"):
                                    allowed_rest_names.add(str(_r["name"]))
                                for _d in _r.get("matching_dishes", []):
                                    if _d.get("name"):
                                        allowed_dish_names.add(str(_d["name"]))
                            new_cands = _collect_search_candidates(parsed)
                            if new_cands:
                                search_candidates = new_cands
                            else:
                                saw_zero_search = True
                        elif tc.name == "get_menu":
                            summary = f"{len(parsed.get('dishes', []))} dish(es)"
                            _mr = parsed.get("restaurant") or {}
                            if _mr.get("name"):
                                allowed_rest_names.add(str(_mr["name"]))
                            for _d in parsed.get("dishes", []):
                                if _d.get("name"):
                                    allowed_dish_names.add(str(_d["name"]))
                        elif tc.name == "add_to_cart":
                            cart_changed_in_turn = True
                            previewed_after_change = False
                            if parsed.get("restaurant_name"):
                                allowed_rest_names.add(str(parsed["restaurant_name"]))
                            for _it in parsed.get("items", []):
                                if _it.get("name"):
                                    allowed_dish_names.add(str(_it["name"]))
                            if pending_replace_info is not None:
                                old_name, old_qty = pending_replace_info
                                new_did = call_args.get("dish_id")
                                new_it = next(
                                    (it for it in parsed.get("items", []) if it["dish_id"] == new_did),
                                    None,
                                )
                                if new_it is not None:
                                    replaced_note = (
                                        f"Replaced {old_qty}x {old_name} with "
                                        f"{new_it['quantity']}x {new_it['name']}."
                                    )
                            summary = f"total Rs {parsed.get('total', 0)}"
                            yield _sse_event("cart", parsed)
                        elif tc.name == "view_cart":
                            summary = "empty" if parsed.get("is_empty") else f"total Rs {parsed.get('total', 0)}"
                            if parsed.get("restaurant_name"):
                                allowed_rest_names.add(str(parsed["restaurant_name"]))
                            for _it in parsed.get("items", []):
                                if _it.get("name"):
                                    allowed_dish_names.add(str(_it["name"]))
                            yield _sse_event("cart", parsed)
                        elif tc.name == "preview_order":
                            previewed_after_change = True
                            latest_preview = parsed
                            if parsed.get("restaurant_name"):
                                allowed_rest_names.add(str(parsed["restaurant_name"]))
                            for _it in parsed.get("items", []):
                                if _it.get("name"):
                                    allowed_dish_names.add(str(_it["name"]))
                            summary = f"Rs {parsed.get('total', 0)}"
                            yield _sse_event("preview", parsed)
                        elif tc.name == "cancel_order":
                            summary = parsed.get("status", "CANCELLED")
                            yield _sse_event("order", {"order": parsed})

                        yield _sse_event(
                            "tool_end",
                            {"call_id": tc.id, "tool": tc.name, "status": "ok", "error_code": None, "duration_ms": dur_ms, "summary": summary},
                        )
                        llm_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "content": compact_tool_result(tc.name, parsed),
                            }
                        )

            # Atomic swap handling: if user asked to swap/replace a dish and the LLM
            # did not already mutate the cart, resolve target item and swap atomically.
            if (
                not is_out_of_scope
                and not cart_changed_in_turn
                and is_swap_request(message)
            ):
                live_cart = await carts_repo.get_cart_by_user(db, user.id)
                cart_items = list((live_cart or {}).get("items") or [])
                if live_cart and cart_items and live_cart.get("restaurant_id"):
                    target_item, resolve_msg = resolve_target_item(message, cart_items)
                    if target_item is None:
                        final_text = resolve_msg or "Which item would you like to replace?"
                    else:
                        candidate = await find_similar_replacement(
                            db,
                            user,
                            live_cart,
                            target_item,
                            saved_constraints,
                            message=message,
                        )
                        if candidate is None:
                            final_text = (
                                f"I couldn't find a similar safe replacement for {target_item['name']} "
                                "that meets your preferences, so I left your cart unchanged."
                            )
                        elif candidate.cross_restaurant and len(cart_items) > 1:
                            final_text = (
                                f"I couldn't find a similar safe replacement for {target_item['name']} "
                                f"at the same restaurant. {candidate.dish_name} from {candidate.restaurant_name} "
                                f"(Rs {candidate.price}, ~{candidate.eta_minutes} min) matches — "
                                "would you like me to switch your whole cart to that restaurant?"
                            )
                        else:
                            swap_args = inject_constraints(
                                "add_to_cart",
                                {
                                    "dish_id": candidate.dish_id,
                                    "replace_dish_id": str(target_item["dish_id"]),
                                },
                                saved_constraints,
                            )
                            tool_calls += 1
                            t0 = time.monotonic()
                            yield _sse_event("tool_start", {"call_id": "tc_auto_swap", "tool": "add_to_cart", "args": swap_args})
                            sw_res = await session.call_tool("add_to_cart", swap_args)
                            dur_ms = int((time.monotonic() - t0) * 1000)
                            sw_data = parse_mcp_result(sw_res)
                            if sw_res.is_error:
                                last_tool_error = sw_data.get("message") or last_tool_error
                                yield _sse_event(
                                    "tool_end",
                                    {"call_id": "tc_auto_swap", "tool": "add_to_cart", "status": "error", "error_code": sw_data.get("code"), "duration_ms": dur_ms, "summary": sw_data.get("message", "")},
                                )
                                final_text = (
                                    f"I couldn't swap {target_item['name']}: "
                                    f"{sw_data.get('message', 'Your cart was left unchanged.')}"
                                )
                            else:
                                cart_changed_in_turn = True
                                previewed_after_change = False
                                old_qty = int(target_item["quantity"])
                                replaced_note = (
                                    f"Replaced {old_qty}x {target_item['name']} with "
                                    f"{old_qty}x {candidate.dish_name}."
                                )
                                yield _sse_event(
                                    "tool_end",
                                    {"call_id": "tc_auto_swap", "tool": "add_to_cart", "status": "ok", "error_code": None, "duration_ms": dur_ms, "summary": f"total Rs {sw_data.get('total', 0)}"},
                                )
                                yield _sse_event("cart", sw_data)

            # If user made a clear, constraint-bearing order request and the model
            # never called any tool (e.g. asked about cuisine instead of searching),
            # run a constrained search in code so auto-add + preview can proceed.
            if (
                not is_out_of_scope
                and not is_swap_request(message)
                and not cart_changed_in_turn
                and not search_ran
                and not search_candidates
                and tool_calls == 0
                and wants_to_order(message)
                and has_concrete_constraints
                and (await _compute_live_cart_hash(db, user.id)) is None
            ):
                tool_calls += 1
                t0 = time.monotonic()
                s_args = inject_constraints("search_restaurants", {}, saved_constraints)
                yield _sse_event("tool_start", {"call_id": "tc_auto_search", "tool": "search_restaurants", "args": s_args})
                s_res = await session.call_tool("search_restaurants", s_args)
                dur_ms = int((time.monotonic() - t0) * 1000)
                s_data = parse_mcp_result(s_res)
                if s_res.is_error:
                    last_tool_error = s_data.get("message") or last_tool_error
                    yield _sse_event(
                        "tool_end",
                        {"call_id": "tc_auto_search", "tool": "search_restaurants", "status": "error", "error_code": s_data.get("code"), "duration_ms": dur_ms, "summary": s_data.get("message", "")},
                    )
                else:
                    search_ran = True
                    new_cands = _collect_search_candidates(s_data)
                    if new_cands:
                        search_candidates = new_cands
                    else:
                        saw_zero_search = True
                    yield _sse_event(
                        "tool_end",
                        {"call_id": "tc_auto_search", "tool": "search_restaurants", "status": "ok", "error_code": None, "duration_ms": dur_ms, "summary": f"{len(s_data.get('restaurants', []))} restaurant(s)"},
                    )

            # General order-vs-browse behavior: if user explicitly asked to ORDER
            # and gave enough to search by, but the model only listed options without adding,
            # pick the best safe match from search results, add it, and mention up to 2 alternatives.
            if (
                not is_out_of_scope
                and not is_swap_request(message)
                and not cart_changed_in_turn
                and wants_to_order(message)
                and search_candidates
                and (await _compute_live_cart_hash(db, user.id)) is None
            ):
                picked = search_candidates[0]
                auto_args = inject_constraints(
                    "add_to_cart", {"dish_id": picked["dish_id"]}, saved_constraints
                )
                pre_err = await _check_spice_and_eta_before_add(
                    db, user, auto_args, saved_constraints
                )
                if pre_err is None:
                    tool_calls += 1
                    t0 = time.monotonic()
                    yield _sse_event("tool_start", {"call_id": "tc_auto_add", "tool": "add_to_cart", "args": auto_args})
                    a_res = await session.call_tool("add_to_cart", auto_args)
                    dur_ms = int((time.monotonic() - t0) * 1000)
                    a_data = parse_mcp_result(a_res)
                    if a_res.is_error:
                        yield _sse_event("tool_end", {"call_id": "tc_auto_add", "tool": "add_to_cart", "status": "error", "error_code": a_data.get("code"), "duration_ms": dur_ms, "summary": a_data.get("message", "")})
                    else:
                        cart_changed_in_turn = True
                        previewed_after_change = False
                        auto_alternatives = [
                            c for c in search_candidates[1:] if c["dish_id"] != picked["dish_id"]
                        ][:2]
                        yield _sse_event("tool_end", {"call_id": "tc_auto_add", "tool": "add_to_cart", "status": "ok", "error_code": None, "duration_ms": dur_ms, "summary": f"total Rs {a_data.get('total', 0)}"})
                        yield _sse_event("cart", a_data)

            # Run preview_order ONCE at the end of a turn that changed the cart
            # (unless the model already ran preview_order after the last add_to_cart).
            if cart_changed_in_turn and not previewed_after_change:
                live_hash_check = await _compute_live_cart_hash(db, user.id)
                if live_hash_check is not None:
                    tool_calls += 1
                    t0 = time.monotonic()
                    p_args = inject_constraints("preview_order", {}, saved_constraints)
                    yield _sse_event("tool_start", {"call_id": "tc_auto_preview", "tool": "preview_order", "args": p_args})
                    p_res = await session.call_tool("preview_order", p_args)
                    dur_ms = int((time.monotonic() - t0) * 1000)
                    p_data = parse_mcp_result(p_res)
                    if p_res.is_error:
                        yield _sse_event("tool_end", {"call_id": "tc_auto_preview", "tool": "preview_order", "status": "error", "error_code": p_data.get("code"), "duration_ms": dur_ms, "summary": p_data.get("message", "")})
                    else:
                        latest_preview = p_data
                        yield _sse_event("tool_end", {"call_id": "tc_auto_preview", "tool": "preview_order", "status": "ok", "error_code": None, "duration_ms": dur_ms, "summary": f"Rs {p_data.get('total', 0)}"})
                        yield _sse_event("preview", p_data)

            # If a restaurant conflict occurred and cart was not changed, enforce the
            # 3-restaurant queue limit (1 active + 2 waiting) and build honest buttons.
            suggestions_out: list[str] = []
            if pending_conflict is not None and not cart_changed_in_turn and latest_preview is None:
                c_doc_now = await carts_repo.get_cart_by_user(db, user.id)
                cur_cart_items = list((c_doc_now or {}).get("items") or [])
                cur_rest_id = str(c_doc_now["restaurant_id"]) if (c_doc_now and c_doc_now.get("restaurant_id")) else None
                cur_items = ", ".join(
                    f"{it['quantity']}x {it['name']}" for it in cur_cart_items
                )
                cur_rest_name = ""
                if cur_rest_id:
                    cur_r = await restaurants_repo.get_restaurant_by_id(db, cur_rest_id)
                    cur_rest_name = str((cur_r or {}).get("name", ""))
                conflict_rest_id = str(pending_conflict.get("restaurant_id", ""))
                already_waiting = any(
                    str(e.get("restaurant_id")) == conflict_rest_id for e in order_queue
                )
                if cur_rest_id and not already_waiting and len(order_queue) >= MAX_WAITING_RESTAURANTS:
                    # 4th restaurant refused cleanly! Leave active cart and waiting queue unchanged.
                    pending_conflict = None
                    reply = (
                        "You can have at most 3 restaurants at once (1 active and 2 waiting). "
                        "Remove one first to add another."
                    )
                    suggestions_out = []
                elif already_waiting:
                    # Merge additional dishes from an already-waiting restaurant directly!
                    merged_q, _, _ = enqueue_restaurant_item(
                        order_queue,
                        active_restaurant_id=cur_rest_id,
                        item=pending_conflict,
                    )
                    order_queue = merged_q
                    next_order = queue_entry_to_next_order(order_queue[0]) if order_queue else None
                    added_name = pending_conflict["name"]
                    added_rest = pending_conflict["restaurant_name"]
                    pending_conflict = None
                    yield _sse_event("order_queue", {"order_queue": order_queue})
                    yield _sse_event("next_order", {"next_order": next_order})
                    reply = (
                        f"Added {added_name} to your waiting order from {added_rest} "
                        f"(not placed yet). Your active cart still has {cur_items} from {cur_rest_name}."
                    )
                    suggestions_out = []
                else:
                    reply = (
                        f"Your cart has {cur_items} from {cur_rest_name}. "
                        f"{pending_conflict['name']} is from {pending_conflict['restaurant_name']}, "
                        "and each order can only be from one restaurant. How would you like to proceed?"
                    )
                    suggestions_out = conflict_suggestions(pending_conflict, cur_cart_items)
            # If a preview succeeded during this turn, store it for the NEXT user message only
            # and emit a deterministic preview summary built strictly from tool data.
            elif latest_preview is not None:
                pending_conflict = None
                live_hash = await _compute_live_cart_hash(db, user.id)
                if live_hash is not None:
                    pending = _make_pending_confirmation(latest_preview, live_hash)
                    reply = _format_preview_message(
                        latest_preview,
                        alternatives=auto_alternatives or None,
                        replaced_note=replaced_note,
                    )
                else:
                    reply = final_text or "Your cart is currently empty."
            elif final_text:
                # Rule D: if a search returned 0 matches and model didn't say so honestly, prefix clearly.
                if saw_zero_search and not search_candidates and not _has_honest_empty_phrase(final_text):
                    reply = "I couldn't find any matching safe options for your request. " + final_text
                else:
                    reply = final_text
            else:
                # Rule C: build truthful reply from real tool results; say "nothing matched" only on 0 search results.
                reply = _build_fallback_reply_from_tools(
                    search_ran=search_ran,
                    search_candidates=search_candidates,
                    last_tool_error=last_tool_error,
                )

            # Use validated inline suggestions from the SAME LLM call (never yes/confirm,
            # never hallucinated dishes). When missing/invalid, show none rather than
            # ignoring the question with unrelated fixed buttons.
            if not suggestions_out and pending is None and not is_out_of_scope and raw_llm_suggestions:
                suggestions_out = filter_suggestions(
                    raw_llm_suggestions,
                    allowed_dish_names=allowed_dish_names,
                    allowed_restaurant_names=allowed_rest_names,
                )

        reply = strip_bold_markdown(reply)
        if not reply or not reply.strip():
            reply = "I couldn't complete a reply right now. Please try again."

        msg_doc_final: dict[str, Any] = {
            "role": "assistant",
            "content": reply,
            "created_at": datetime.now(timezone.utc),
        }
        if latest_preview is not None and pending is not None:
            msg_doc_final["preview"] = latest_preview
        history.append(msg_doc_final)
        await conv_repo.update_conversation_state(
            db,
            user.id,
            conv_id,
            messages=history,
            saved_constraints=saved_constraints,
            pending_confirmation=pending,
            pending_conflict=pending_conflict,
            next_order=next_order,
            order_queue=order_queue,
        )
        yield _sse_event("suggestions", {"items": suggestions_out})
        yield _sse_event("token", {"text": reply})
        yield _done_event()
    except AppError as exc:
        err_msg = (exc.message or "").strip() or (
            "I ran into an error and couldn't finish your request. Please try again."
        )
        yield _sse_event("error", {"code": exc.code.value, "message": err_msg})
        history.append({"role": "assistant", "content": err_msg, "created_at": datetime.now(timezone.utc)})
        await conv_repo.update_conversation_state(
            db, user.id, conv_id, messages=history, saved_constraints=saved_constraints, pending_confirmation=None
        )
        yield _sse_event("token", {"text": err_msg})
        yield _done_event()
    except Exception as exc:
        logger.error("Unexpected error in chat turn: %s", type(exc).__name__)
        err_msg = "Something went wrong while processing your request. Please try again."
        yield _sse_event("error", {"code": ErrorCode.INTERNAL_ERROR.value, "message": err_msg})
        history.append({"role": "assistant", "content": err_msg, "created_at": datetime.now(timezone.utc)})
        await conv_repo.update_conversation_state(
            db, user.id, conv_id, messages=history, saved_constraints=saved_constraints, pending_confirmation=None
        )
        yield _sse_event("token", {"text": err_msg})
        yield _done_event()
    finally:
        # Revoke per-turn internal 'mcp' token cleanly so tokens never pile up.
        await tokens_repo.revoke_token_by_id(db, user.id, mcp_token_info.id)
