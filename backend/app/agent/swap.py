from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.errors import AppError
from app.models.auth import UserResponse
from app.repos import dishes as dishes_repo
from app.repos import restaurants as restaurants_repo
from app.services.eta import calculate_eta_minutes, haversine_km
from app.services.guardrails import enforce_guardrails, merge_cart_constraints

_SWAP_RE = re.compile(
    r"\b(?:swap|replace|instead|different\s+(?:dish|option|item|one)|"
    r"(?:any\s+)?other\s+similar|another\s+similar|something\s+else|another\s+option|switch\s+(?:the|this|that|it))\b",
    re.I,
)
_LESS_SPICY_RE = re.compile(
    r"\b(?:less\s+spicy|not\s+(?:too\s+)?spicy|mild(?:er)?|low\s+spice|non[\s-]?spicy|lightly\s+spiced)\b",
    re.I,
)

# Words stripped when matching a user's swap phrase to cart item names.
_SWAP_FILLER_WORDS: frozenset[str] = frozenset(
    {
        "a", "an", "and", "any", "another", "can", "change", "could", "different", "dish", "dishes",
        "else", "for", "from", "give", "have", "i", "in", "instead", "is", "it", "item", "less",
        "like", "low", "me", "mild", "milder", "more", "my", "no", "non", "not", "of", "one",
        "option", "options", "or", "other", "please", "replace", "same", "similar", "some",
        "something", "spice", "spicy", "swap", "switch", "that", "the", "this", "to", "too",
        "try", "want", "with", "without", "would", "you", "light", "lightly", "spiced",
        "veg", "vegetarian", "jain", "peanut", "peanuts", "dairy", "gluten", "soy", "egg",
        "shellfish", "fish", "tree", "nut", "nuts", "under", "below", "rs", "inr", "min", "mins",
        "minute", "minutes", "cheap", "cheaper", "budget",
    }
)

_VARIANT_PARENS_RE = re.compile(r"\([^)]*\)")


@dataclass(frozen=True)
class SwapCandidate:
    dish_id: str
    dish_name: str
    price: int
    eta_minutes: int
    restaurant_id: str
    restaurant_name: str
    cross_restaurant: bool
    score: float


def is_swap_request(text: str) -> bool:
    return bool(text and _SWAP_RE.search(text))


def wants_less_spicy(text: str) -> bool:
    return bool(text and _LESS_SPICY_RE.search(text))


def _name_tokens(name: str) -> set[str]:
    base = _VARIANT_PARENS_RE.sub(" ", name.lower())
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", base)
        if len(tok) >= 3 and tok not in {"combo", "large", "regular", "special", "mini", "half", "full"}
    }


def _query_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", text.lower())
        if len(tok) >= 3 and tok not in _SWAP_FILLER_WORDS and not tok.isdigit()
    }


def resolve_target_item(
    text: str,
    cart_items: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    """Return (target_item, None) or (None, clarifying_question_or_reason)."""
    if not cart_items:
        return None, "Your cart is empty, so there is nothing to replace yet."

    names = [str(it["name"]) for it in cart_items]
    q_tokens = _query_tokens(text)

    if not q_tokens:
        if len(cart_items) == 1:
            return cart_items[0], None
        return None, f"Which item would you like to replace: {', '.join(names)}?"

    matches: list[dict[str, Any]] = []
    for it in cart_items:
        item_toks = _name_tokens(str(it["name"]))
        if q_tokens & item_toks:
            matches.append(it)

    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        match_names = ", ".join(str(it["name"]) for it in matches)
        return None, f"Which item would you like to replace: {match_names}?"

    return None, f"I couldn't find that dish in your cart (currently: {', '.join(names)})."


def _score_candidate(
    target: dict[str, Any],
    cand: dict[str, Any],
    *,
    same_cuisine: bool,
) -> tuple[float, int]:
    t_tokens = _name_tokens(str(target["name"]))
    c_tokens = _name_tokens(str(cand["name"]))
    shared = len(t_tokens & c_tokens)

    # Also avoid picking the exact same dish name/variant when a different dish exists.
    same_base = (
        _VARIANT_PARENS_RE.sub("", str(target["name"])).strip().lower()
        == _VARIANT_PARENS_RE.sub("", str(cand["name"])).strip().lower()
    )
    score = shared * 10.0
    if same_base:
        score -= 12.0
    if cand.get("veg_type") == target.get("veg_type"):
        score += 3.0
    if same_cuisine:
        score += 2.0
    price_diff = abs(int(cand["price"]) - int(target["price"]))
    spice_diff = abs(int(cand["spice_level"]) - int(target["spice_level"]))
    score -= price_diff / 50.0
    score -= spice_diff * 0.5
    score += float(cand.get("rating", 0)) * 0.2
    return score, shared


async def find_similar_replacement(
    db: AsyncDatabase,
    user: UserResponse,
    cart: dict[str, Any],
    target_item: dict[str, Any],
    saved_constraints: dict[str, Any],
    *,
    message: str,
) -> SwapCandidate | None:
    """Find the best safe similar dish — same restaurant first, else other open city restaurant."""
    cart_rest_id = str(cart["restaurant_id"])
    cart_items = list(cart.get("items") or [])
    target_id = str(target_item["dish_id"])
    target_qty = int(target_item["quantity"])
    existing_ids = {str(it["dish_id"]) for it in cart_items}

    target_dish = await dishes_repo.get_dish_by_id(db, target_id)
    target_rest = await restaurants_repo.get_restaurant_by_id(db, cart_rest_id)
    if target_dish is None or target_rest is None:
        return None

    other_ids = [str(it["dish_id"]) for it in cart_items if str(it["dish_id"]) != target_id]
    other_docs_map = await dishes_repo.get_dishes_by_ids(db, other_ids)
    other_with_qty = [
        (other_docs_map[str(it["dish_id"])], int(it["quantity"]))
        for it in cart_items
        if str(it["dish_id"]) != target_id and str(it["dish_id"]) in other_docs_map
    ]

    # Merge cart + saved conversation constraints (tightening diet/allergens only).
    merged_constraints = merge_cart_constraints(
        cart.get("constraints") or {},
        req_diet=saved_constraints.get("diet"),
        req_allergens=saved_constraints.get("exclude_allergens"),
        req_max_total=saved_constraints.get("max_total"),
        replace_max_total=True,
    )
    min_spice = saved_constraints.get("min_spice")
    max_spice = saved_constraints.get("max_spice")
    max_eta = saved_constraints.get("max_eta_minutes")
    less_spicy = wants_less_spicy(message)

    def _evaluate(
        rest: dict[str, Any],
        cand_dishes: list[dict[str, Any]],
        *,
        cross_restaurant: bool,
    ) -> list[SwapCandidate]:
        dist_km = haversine_km(user.lat, user.lng, float(rest["lat"]), float(rest["lng"]))
        same_cuisine = str(rest.get("cuisine", "")).lower() == str(target_rest.get("cuisine", "")).lower()
        results: list[SwapCandidate] = []
        for cand in cand_dishes:
            cid = str(cand["_id"])
            if cid in existing_ids:
                continue
            cand_spice = int(cand.get("spice_level", 0))
            if less_spicy and cand_spice >= int(target_dish.get("spice_level", 0)):
                continue
            if min_spice is not None and cand_spice < int(min_spice):
                continue
            if max_spice is not None and cand_spice > int(max_spice):
                continue

            eta = calculate_eta_minutes(int(cand["prep_minutes"]), dist_km)
            if max_eta is not None and eta > int(max_eta):
                continue

            score, shared = _score_candidate(target_dish, cand, same_cuisine=same_cuisine)
            # For cross-restaurant swaps, require meaningful similarity (same veg_type and shared name token or cuisine).
            if cross_restaurant and not (
                cand.get("veg_type") == target_dish.get("veg_type")
                and (shared > 0 or same_cuisine)
            ):
                continue

            # Check full candidate cart against server guardrails (no DB write).
            candidate_cart = [(cand, target_qty)] if cross_restaurant else [*other_with_qty, (cand, target_qty)]
            try:
                enforce_guardrails(
                    user=user,
                    restaurant=rest,
                    dishes_with_qty=candidate_cart,
                    req_diet=merged_constraints["diet"],
                    req_allergens=merged_constraints["exclude_allergens"],
                    req_max_total=merged_constraints["max_total"],
                )
            except AppError:
                continue

            results.append(
                SwapCandidate(
                    dish_id=cid,
                    dish_name=str(cand["name"]),
                    price=int(cand["price"]),
                    eta_minutes=eta,
                    restaurant_id=str(rest["_id"]),
                    restaurant_name=str(rest["name"]),
                    cross_restaurant=cross_restaurant,
                    score=score,
                )
            )
        results.sort(key=lambda c: (-c.score, c.eta_minutes, c.price, c.dish_id))
        return results

    # 1. Prefer a different safe similar dish from the SAME restaurant.
    same_rest_dishes = await dishes_repo.list_dishes_by_restaurant(db, cart_rest_id)
    same_matches = _evaluate(target_rest, same_rest_dishes, cross_restaurant=False)
    if same_matches:
        return same_matches[0]

    # 2. Fallback: other open restaurants in the user's city.
    city_rests = await restaurants_repo.list_restaurants_by_city(db, user.city, open_only=True)
    other_rests = [r for r in city_rests if str(r["_id"]) != cart_rest_id]
    if not other_rests:
        return None
    all_other_dishes = await dishes_repo.list_dishes_by_restaurants(
        db, [str(r["_id"]) for r in other_rests]
    )
    by_rest: dict[str, list[dict[str, Any]]] = {}
    for d in all_other_dishes:
        by_rest.setdefault(str(d["restaurant_id"]), []).append(d)

    cross_matches: list[SwapCandidate] = []
    for r in other_rests:
        cross_matches.extend(_evaluate(r, by_rest.get(str(r["_id"]), []), cross_restaurant=True))
    cross_matches.sort(key=lambda c: (-c.score, c.eta_minutes, c.price, c.dish_id))
    return cross_matches[0] if cross_matches else None
