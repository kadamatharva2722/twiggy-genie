from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any

from app.config import (
    CANONICAL_ALLERGENS,
    CANONICAL_DIETS,
    get_settings,
    normalize_allergens,
    normalize_diet,
)
from app.errors import AppError, ErrorCode
from app.models.auth import UserResponse

DIET_RANK: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}

# Dataset does not tag fish in dish.allergens; match finfish names (prawn/shrimp stay shellfish).
FISH_NAME_REGEX = re.compile(
    r"\b(fish|machli|macchi|salmon|tuna|rohu|katla|hilsa|surmai|pomfret|mackerel|sardine|basa|tilapia|kingfish|seer|rawas|bangda|bombil|anchovy|trout|cod|snapper)\b",
    re.IGNORECASE,
)

# IST offset (+05:30) for opening-hours check when CHECK_OPENING_HOURS=true.
IST_OFFSET = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class GuardrailResult:
    total: int
    effective_diet: str
    effective_allergens: list[str]
    budget_warning: bool
    budget_warning_message: str | None


def validate_optional_diet(raw: str | None) -> str | None:
    if raw is None:
        return None
    try:
        return normalize_diet(raw)
    except ValueError as exc:
        raise AppError(ErrorCode.INVALID_INPUT, str(exc), status_code=400)


def validate_optional_allergens(raw: list[str] | None) -> list[str]:
    if not raw:
        return []
    try:
        return normalize_allergens(raw)
    except ValueError as exc:
        raise AppError(ErrorCode.INVALID_INPUT, str(exc), status_code=400)


def validate_optional_max_total(raw: int | None) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise AppError(
            ErrorCode.INVALID_INPUT,
            "max_total must be a positive whole integer.",
            status_code=400,
        )
    return raw


def validate_quantity(quantity: Any, *, allow_zero: bool = False) -> int:
    if isinstance(quantity, bool) or not isinstance(quantity, int):
        raise AppError(
            ErrorCode.INVALID_INPUT,
            "Quantity must be a whole integer.",
            status_code=400,
        )
    min_qty = 0 if allow_zero else 1
    if quantity < min_qty or quantity > 50:
        msg = (
            "Quantity must be a whole number from 0 to 50."
            if allow_zero
            else "Quantity must be a whole number from 1 to 50."
        )
        raise AppError(ErrorCode.INVALID_INPUT, msg, status_code=400)
    return quantity


def strictest_diet(*diets: str | None) -> str:
    chosen = "nonveg"
    for d in diets:
        if d is None:
            continue
        if d not in DIET_RANK:
            raise AppError(ErrorCode.INVALID_INPUT, f"Unknown diet: {d}", status_code=400)
        if DIET_RANK[d] > DIET_RANK[chosen]:
            chosen = d
    return chosen


def merge_cart_constraints(
    existing: dict[str, Any] | None,
    *,
    req_diet: str | None = None,
    req_allergens: list[str] | None = None,
    req_max_total: int | None = None,
    replace_max_total: bool = True,
) -> dict[str, Any]:
    """Diet and allergens only get stricter; a newer explicit max_total replaces the old one."""
    base = existing or {}
    norm_diet = validate_optional_diet(req_diet)
    norm_allergens = validate_optional_allergens(req_allergens)
    norm_max_total = validate_optional_max_total(req_max_total)

    prev_diet = base.get("diet")
    if prev_diet is not None and norm_diet is not None:
        merged_diet: str | None = strictest_diet(prev_diet, norm_diet)
    else:
        merged_diet = norm_diet if norm_diet is not None else prev_diet

    prev_allergens = set(base.get("exclude_allergens") or [])
    merged_allergens = sorted(prev_allergens | set(norm_allergens))

    prev_max = base.get("max_total")
    if replace_max_total and norm_max_total is not None:
        merged_max = norm_max_total
    elif prev_max is not None and norm_max_total is not None:
        merged_max = min(prev_max, norm_max_total)
    else:
        merged_max = norm_max_total if norm_max_total is not None else prev_max

    return {
        "diet": merged_diet,
        "exclude_allergens": merged_allergens,
        "max_total": merged_max,
    }


def satisfies_diet(effective_diet: str, veg_type: str, jain_friendly: bool) -> bool:
    if effective_diet == "jain":
        return veg_type == "veg" and jain_friendly is True
    if effective_diet == "veg":
        return veg_type == "veg"
    if effective_diet == "eggetarian":
        return veg_type in {"veg", "egg"}
    if effective_diet == "nonveg":
        return veg_type in {"veg", "egg", "nonveg"}
    return False


def find_blocked_allergens(
    dish_name: str,
    dish_allergens: list[str],
    effective_allergens: set[str],
) -> list[str]:
    hits = set(dish_allergens) & effective_allergens
    if "fish" in effective_allergens and FISH_NAME_REGEX.search(dish_name):
        hits.add("fish")
    return sorted(hits)


def _parse_hhmm(value: str) -> time:
    hh_str, mm_str = value.strip().split(":", 1)
    return time(int(hh_str), int(mm_str))


def is_within_opening_hours(open_hours: str | None, now: datetime | None = None) -> bool:
    if not open_hours or "-" not in open_hours:
        return False
    try:
        start_str, end_str = open_hours.split("-", 1)
        start_t = _parse_hhmm(start_str)
        end_t = _parse_hhmm(end_str)
    except Exception:
        return False

    current = (now or datetime.now(timezone.utc)).astimezone(IST_OFFSET).time()
    if start_t <= end_t:
        return start_t <= current <= end_t
    # Overnight window (e.g. 20:00-02:00)
    return current >= start_t or current <= end_t


def dish_matches_safety(
    dish: dict[str, Any],
    *,
    effective_diet: str,
    effective_allergens: set[str],
) -> bool:
    veg_type = dish.get("veg_type")
    allergens = dish.get("allergens")
    jain_friendly = dish.get("jain_friendly")
    name = dish.get("name")
    price = dish.get("price")

    if veg_type not in {"veg", "egg", "nonveg"} or not isinstance(allergens, list):
        return False
    if not isinstance(price, int) or isinstance(price, bool) or price < 0:
        return False
    if not isinstance(name, str):
        return False
    if effective_diet == "jain" and not isinstance(jain_friendly, bool):
        return False
    if not satisfies_diet(effective_diet, veg_type, bool(jain_friendly)):
        return False
    if find_blocked_allergens(name, allergens, effective_allergens):
        return False
    return True


def enforce_guardrails(
    *,
    user: UserResponse,
    restaurant: dict[str, Any],
    dishes_with_qty: list[tuple[dict[str, Any], int]],
    req_diet: str | None = None,
    req_allergens: list[str] | None = None,
    req_max_total: int | None = None,
    now: datetime | None = None,
) -> GuardrailResult:
    """Single central guardrail function called at add, preview, and place (Rules S1-S4, S7-S9)."""
    settings = get_settings()

    # 1. Input & user integrity (S8)
    if user.diet not in CANONICAL_DIETS:
        raise AppError(ErrorCode.INVALID_INPUT, "Invalid user diet.", status_code=400)
    for allergen in user.allergens:
        if allergen not in CANONICAL_ALLERGENS:
            raise AppError(ErrorCode.INVALID_INPUT, "Invalid user allergen.", status_code=400)

    clean_req_diet = validate_optional_diet(req_diet)
    clean_req_allergens = validate_optional_allergens(req_allergens)
    clean_max_total = validate_optional_max_total(req_max_total)

    # 2. Tighten-only effective rules (S3)
    effective_diet = strictest_diet(user.diet, clean_req_diet)
    effective_allergens = set(user.allergens) | set(clean_req_allergens)

    # 3. City check
    if str(restaurant.get("city", "")).strip().lower() != user.city.strip().lower():
        raise AppError(
            ErrorCode.OUT_OF_CITY,
            f"Restaurant {restaurant.get('_id')} is not in {user.city}.",
        )

    # 4. Open status check (S7)
    if restaurant.get("is_open") is not True:
        raise AppError(
            ErrorCode.RESTAURANT_CLOSED,
            f"Restaurant {restaurant.get('_id')} is currently closed.",
        )
    if settings.CHECK_OPENING_HOURS and not is_within_opening_hours(
        restaurant.get("open_hours"), now=now
    ):
        raise AppError(
            ErrorCode.RESTAURANT_CLOSED,
            f"Restaurant {restaurant.get('_id')} is outside opening hours.",
        )

    # 5-6. Dish integrity (S8), quantity (S9), diet (S2), allergens + fish name (S1)
    total = 0
    for dish, qty in dishes_with_qty:
        validate_quantity(qty, allow_zero=False)
        dish_id = dish.get("_id", "unknown")
        veg_type = dish.get("veg_type")
        allergens = dish.get("allergens")
        jain_friendly = dish.get("jain_friendly")
        price = dish.get("price")
        name = dish.get("name")

        if veg_type not in {"veg", "egg", "nonveg"} or not isinstance(allergens, list):
            raise AppError(
                ErrorCode.INVALID_INPUT,
                f"Dish {dish_id} has unverifiable safety data.",
                status_code=400,
            )
        if not isinstance(price, int) or isinstance(price, bool) or price < 0:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                f"Dish {dish_id} has invalid price.",
                status_code=400,
            )
        if not isinstance(name, str):
            raise AppError(
                ErrorCode.INVALID_INPUT,
                f"Dish {dish_id} has invalid name.",
                status_code=400,
            )
        if effective_diet == "jain" and not isinstance(jain_friendly, bool):
            raise AppError(
                ErrorCode.INVALID_INPUT,
                f"Dish {dish_id} has unverifiable Jain status.",
                status_code=400,
            )

        if not satisfies_diet(effective_diet, veg_type, bool(jain_friendly)):
            raise AppError(
                ErrorCode.DIET_BLOCKED,
                f"Dish {dish_id} violates {effective_diet} diet.",
            )

        blocked_hits = find_blocked_allergens(name, allergens, effective_allergens)
        if blocked_hits:
            raise AppError(
                ErrorCode.ALLERGEN_BLOCKED,
                f"Dish {dish_id} contains blocked allergen(s): {', '.join(blocked_hits)}.",
            )

        total += price * qty

    # 7. Hard budget limit (max_total)
    if clean_max_total is not None and total > clean_max_total:
        raise AppError(
            ErrorCode.BUDGET_EXCEEDED,
            f"Cart total Rs {total} exceeds limit Rs {clean_max_total}.",
        )

    # 8. Soft profile budget warning (never blocks)
    budget_warning = user.budget is not None and total > user.budget
    warning_msg = (
        f"Total Rs {total} exceeds your profile budget of Rs {user.budget}."
        if budget_warning
        else None
    )

    return GuardrailResult(
        total=total,
        effective_diet=effective_diet,
        effective_allergens=sorted(effective_allergens),
        budget_warning=budget_warning,
        budget_warning_message=warning_msg,
    )


def compute_cart_hash(restaurant_id: str, dishes_with_qty: list[tuple[dict[str, Any], int]]) -> str:
    """Canonical SHA-256 hash using fresh live dish prices and quantities."""
    items_payload = sorted(
        [
            {
                "dish_id": str(dish["_id"]),
                "quantity": int(qty),
                "unit_price": int(dish["price"]),
            }
            for dish, qty in dishes_with_qty
        ],
        key=lambda x: x["dish_id"],
    )
    canonical = json.dumps(
        {"restaurant_id": restaurant_id, "items": items_payload},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_profile_hash(user: UserResponse) -> str:
    """Hash of safety-relevant profile fields to detect profile edits after preview."""
    canonical = json.dumps(
        {
            "city": user.city,
            "diet": user.diet,
            "allergens": sorted(user.allergens),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
