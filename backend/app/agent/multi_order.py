from __future__ import annotations

import re
from typing import Any

MAX_WAITING_RESTAURANTS = 2
MAX_TOTAL_RESTAURANTS = 3  # 1 active cart + 2 waiting restaurants

_PREVIEW_PHRASES: frozenset[str] = frozenset(
    {
        "preview my order",
        "preview order",
        "show preview",
        "show my preview",
        "preview cart",
        "preview my cart",
    }
)
_ORDER_BOTH_PHRASES: frozenset[str] = frozenset(
    {
        "order both one by one",
        "order both",
        "both one by one",
        "one at a time",
        "one by one",
        "both",
        "i want both",
        "order both please",
    }
)
_KEEP_CART_PHRASES: frozenset[str] = frozenset(
    {
        "keep my cart",
        "keep cart",
        "keep it",
        "keep current cart",
    }
)

_IGNORE_TOKENS: frozenset[str] = frozenset(
    {
        "combo", "large", "regular", "special", "mini", "half", "full",
        "the", "and", "for", "with", "order", "first", "instead", "please",
        "want", "get", "make", "give", "add", "swap", "replace", "cancel",
        "yes", "no", "haan", "keep", "cart", "preview", "both", "one",
    }
)

_VARIANT_PARENS_RE = re.compile(r"\([^)]*\)")


def normalize_phrase(text: str) -> str:
    cleaned = re.sub(r"[,!?.:;'\"]+", " ", (text or "").lower())
    return " ".join(cleaned.split())


def is_preview_request(text: str) -> bool:
    return normalize_phrase(text) in _PREVIEW_PHRASES


def is_order_both(text: str) -> bool:
    return normalize_phrase(text) in _ORDER_BOTH_PHRASES


def is_keep_cart(text: str, current_cart_items: list[dict[str, Any]] | None = None) -> bool:
    norm = normalize_phrase(text)
    if norm in _KEEP_CART_PHRASES:
        return True
    if current_cart_items and norm.startswith("keep "):
        rest = re.sub(r"^my\s+", "", norm[len("keep "):].strip()).strip()
        for it in current_cart_items:
            if normalize_phrase(str(it.get("name", ""))) == rest:
                return True
    return False


def keep_cart_label(current_cart_items: list[dict[str, Any]] | None = None) -> str:
    if current_cart_items and len(current_cart_items) == 1:
        name = str(current_cart_items[0].get("name", "")).strip()
        if name:
            label = f"Keep my {name}"
            if len(label) <= 80:
                return label
    return "Keep my cart"


def replace_conflict_label(
    conflict: dict[str, Any],
    current_cart_items: list[dict[str, Any]] | None = None,
) -> str:
    new_name = str(conflict.get("name", "")).strip()
    new_rest = str(conflict.get("restaurant_name", "")).strip()
    if current_cart_items and len(current_cart_items) == 1 and new_rest:
        old_name = str(current_cart_items[0].get("name", "")).strip()
        full = f"Replace {old_name} with {new_name} from {new_rest}"
        if len(full) <= 80:
            return full
    if new_rest:
        with_rest = f"Replace with {new_name} from {new_rest}"
        if len(with_rest) <= 80:
            return with_rest
    return f"Replace with {new_name}"


def conflict_suggestions(
    conflict: dict[str, Any],
    current_cart_items: list[dict[str, Any]] | None = None,
) -> list[str]:
    return [
        replace_conflict_label(conflict, current_cart_items),
        keep_cart_label(current_cart_items),
        "Order both, one by one",
    ]


def match_replace_button(
    text: str,
    *,
    pending_conflict: dict[str, Any] | None,
    next_order: dict[str, Any] | None,
) -> str | None:
    norm = normalize_phrase(text)
    if not norm.startswith("replace "):
        return None
    # Accept:
    # - "replace with <dish>" / "replace with <dish> from <rest>"
    # - "replace <old> with <dish>" / "replace <old> with <dish> from <rest>"
    # - "replace cart with <dish> from <rest>"
    if " with " not in norm:
        return None
    rhs = norm.split(" with ", 1)[1].strip()
    if not rhs:
        return None
    dish_part = rhs
    rest_part: str | None = None
    if " from " in rhs:
        dish_part, rest_part = (p.strip() for p in rhs.split(" from ", 1))

    if pending_conflict:
        c_dish = normalize_phrase(str(pending_conflict.get("name", "")))
        c_rest = normalize_phrase(str(pending_conflict.get("restaurant_name", "")))
        if c_dish == dish_part and (rest_part is None or not c_rest or rest_part == c_rest):
            return "conflict"
    if next_order:
        n_dish = normalize_phrase(str(next_order.get("name", "")))
        n_rest = normalize_phrase(str(next_order.get("restaurant_name", "")))
        if n_dish == dish_part and (rest_part is None or not n_rest or rest_part == n_rest):
            return "next_order"
    return None


def _dish_tokens(name: str) -> set[str]:
    base = _VARIANT_PARENS_RE.sub(" ", (name or "").lower())
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", base)
        if len(tok) >= 3 and tok not in _IGNORE_TOKENS
    }


def mentions_saved_next_order(text: str, next_order: dict[str, Any] | None) -> bool:
    """Return True if the user names the saved next_order dish (e.g. 'fried rice')."""
    if not next_order or not text:
        return False
    norm = normalize_phrase(text)
    if norm in _PREVIEW_PHRASES or norm in _ORDER_BOTH_PHRASES or norm in _KEEP_CART_PHRASES:
        return False
    if norm.startswith("replace ") or " also" in f" {norm}" or norm.startswith("also "):
        return False
    msg_toks = _dish_tokens(text)
    if not msg_toks:
        return False
    name_toks = _dish_tokens(str(next_order.get("name", "")))
    if not name_toks:
        return False
    # Exact full match or at least 2 matching words (or all tokens if dish name is 1 word).
    overlap = msg_toks & name_toks
    if not overlap:
        return False
    if len(overlap) >= 2:
        return True
    if len(name_toks) == 1:
        return True
    # Single distinctive word matching only when user message is short (e.g. "rice" / "dosa").
    return msg_toks <= name_toks and len(msg_toks) == 1


def normalize_queue(
    raw_queue: list[dict[str, Any]] | None,
    legacy_next_order: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return clean queue entries [{restaurant_id, restaurant_name, items:[{dish_id,name,quantity}]}]."""
    out: list[dict[str, Any]] = []
    if isinstance(raw_queue, list) and raw_queue:
        for entry in raw_queue:
            if not isinstance(entry, dict) or not entry.get("restaurant_id"):
                continue
            items: list[dict[str, Any]] = []
            for it in entry.get("items") or []:
                if isinstance(it, dict) and it.get("dish_id"):
                    items.append(
                        {
                            "dish_id": str(it["dish_id"]),
                            "name": str(it.get("name", "")),
                            "quantity": int(it.get("quantity", 1)),
                        }
                    )
            if items:
                out.append(
                    {
                        "restaurant_id": str(entry["restaurant_id"]),
                        "restaurant_name": str(entry.get("restaurant_name", "")),
                        "items": items,
                    }
                )
        return out[:MAX_WAITING_RESTAURANTS]
    if isinstance(legacy_next_order, dict) and legacy_next_order.get("restaurant_id"):
        items = [
            {
                "dish_id": str(legacy_next_order["dish_id"]),
                "name": str(legacy_next_order.get("name", "")),
                "quantity": int(legacy_next_order.get("quantity", 1)),
            }
        ]
        for ex in legacy_next_order.get("extra_items") or []:
            if isinstance(ex, dict) and ex.get("dish_id"):
                items.append(
                    {
                        "dish_id": str(ex["dish_id"]),
                        "name": str(ex.get("name", "")),
                        "quantity": int(ex.get("quantity", 1)),
                    }
                )
        return [
            {
                "restaurant_id": str(legacy_next_order["restaurant_id"]),
                "restaurant_name": str(legacy_next_order.get("restaurant_name", "")),
                "items": items,
            }
        ]
    return []


def queue_entry_to_next_order(entry: dict[str, Any] | None) -> dict[str, Any] | None:
    """Convert a queue entry into the legacy next_order shape for backwards compatibility."""
    if not entry or not entry.get("items"):
        return None
    items = list(entry["items"])
    first = items[0]
    out: dict[str, Any] = {
        "dish_id": str(first["dish_id"]),
        "name": str(first["name"]),
        "quantity": int(first["quantity"]),
        "restaurant_id": str(entry["restaurant_id"]),
        "restaurant_name": str(entry.get("restaurant_name", "")),
    }
    if len(items) > 1:
        out["extra_items"] = [
            {"dish_id": str(it["dish_id"]), "name": str(it["name"]), "quantity": int(it["quantity"])}
            for it in items[1:]
        ]
    return out


def next_order_to_queue_entry(item: dict[str, Any]) -> dict[str, Any]:
    """Convert a conflict/next_order dict into a normalized queue entry."""
    items = [
        {
            "dish_id": str(item["dish_id"]),
            "name": str(item.get("name", "")),
            "quantity": int(item.get("quantity", 1)),
        }
    ]
    for ex in item.get("extra_items") or []:
        if isinstance(ex, dict) and ex.get("dish_id"):
            items.append(
                {
                    "dish_id": str(ex["dish_id"]),
                    "name": str(ex.get("name", "")),
                    "quantity": int(ex.get("quantity", 1)),
                }
            )
    return {
        "restaurant_id": str(item["restaurant_id"]),
        "restaurant_name": str(item.get("restaurant_name", "")),
        "items": items,
    }


def enqueue_restaurant_item(
    queue: list[dict[str, Any]],
    *,
    active_restaurant_id: str | None,
    item: dict[str, Any],
) -> tuple[list[dict[str, Any]], bool, str]:
    """Add item to queue (max 3 total = 1 active + 2 waiting). Merges dishes from same waiting restaurant."""
    rest_id = str(item["restaurant_id"])
    new_dish_id = str(item["dish_id"])
    new_qty = int(item.get("quantity", 1))
    new_name = str(item.get("name", ""))

    updated = [
        {
            "restaurant_id": str(e["restaurant_id"]),
            "restaurant_name": str(e.get("restaurant_name", "")),
            "items": [dict(it) for it in e.get("items") or []],
        }
        for e in queue
    ]

    for entry in updated:
        if entry["restaurant_id"] == rest_id:
            for existing in entry["items"]:
                if existing["dish_id"] == new_dish_id:
                    existing["quantity"] = min(50, int(existing["quantity"]) + new_qty)
                    return updated, True, "merged"
            entry["items"].append({"dish_id": new_dish_id, "name": new_name, "quantity": new_qty})
            return updated, True, "merged"

    # Count distinct waiting restaurants + active restaurant (must be <= 3 total, max 2 waiting).
    max_waiting = MAX_WAITING_RESTAURANTS if active_restaurant_id else MAX_TOTAL_RESTAURANTS
    if len(updated) >= max_waiting:
        return queue, False, "limit_reached"

    updated.append(next_order_to_queue_entry(item))
    return updated, True, "queued"


def remove_queue_restaurant(queue: list[dict[str, Any]], restaurant_id: str) -> list[dict[str, Any]]:
    return [e for e in queue if str(e.get("restaurant_id")) != str(restaurant_id)]


def remove_dish_from_queue(
    queue: list[dict[str, Any]],
    dish_id: str,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entry in queue:
        rem_items = [it for it in entry.get("items") or [] if str(it["dish_id"]) != str(dish_id)]
        if rem_items:
            out.append({**entry, "items": rem_items})
    return out


def find_matching_queue_index(text: str, queue: list[dict[str, Any]]) -> int | None:
    """Return index of waiting entry whose dish name the user mentions, or None."""
    if not queue or not text:
        return None
    for idx, entry in enumerate(queue):
        for it in entry.get("items") or []:
            if mentions_saved_next_order(text, {"name": it.get("name", "")}):
                return idx
    return None


def snapshot_cart_as_next_order(
    cart_doc: dict[str, Any] | None,
    restaurant_name: str,
) -> dict[str, Any] | None:
    """Snapshot current cart item(s) as next_order so switching never loses any item."""
    if not cart_doc or not cart_doc.get("items") or not cart_doc.get("restaurant_id"):
        return None
    items = list(cart_doc["items"])
    first = items[0]
    extras = [
        {"dish_id": str(it["dish_id"]), "name": str(it["name"]), "quantity": int(it["quantity"])}
        for it in items[1:]
    ]
    out: dict[str, Any] = {
        "dish_id": str(first["dish_id"]),
        "name": str(first["name"]),
        "quantity": int(first["quantity"]),
        "restaurant_id": str(cart_doc["restaurant_id"]),
        "restaurant_name": restaurant_name,
    }
    if extras:
        out["extra_items"] = extras
    return out


def format_next_order_display(next_order: dict[str, Any] | None) -> str | None:
    if not next_order:
        return None
    extras = next_order.get("extra_items") or []
    if extras:
        more = ", ".join(str(it["name"]) for it in extras)
        return f"{next_order['name']}, {more}"
    return str(next_order["name"])
