from __future__ import annotations

from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings
from app.errors import AppError, ErrorCode
from app.models.auth import UserResponse
from app.models.cart import CartConstraints, CartItemResponse, CartResponse
from app.repos import carts as carts_repo
from app.repos import dishes as dishes_repo
from app.repos import restaurants as restaurants_repo
from app.services.eta import calculate_eta_minutes, haversine_km
from app.services.guardrails import (
    enforce_guardrails,
    merge_cart_constraints,
    validate_quantity,
)


def _empty_cart_response(constraints: dict[str, Any] | None = None) -> CartResponse:
    c = constraints or {}
    return CartResponse(
        is_empty=True,
        constraints=CartConstraints(
            diet=c.get("diet"),
            exclude_allergens=list(c.get("exclude_allergens") or []),
            max_total=c.get("max_total"),
        ),
    )


def _build_cart_response(
    *,
    user: UserResponse,
    restaurant: dict[str, Any],
    dishes_with_qty: list[tuple[dict[str, Any], int]],
    constraints: dict[str, Any],
) -> CartResponse:
    settings = get_settings()
    items_out: list[CartItemResponse] = []
    total = 0
    max_prep = 0
    for dish, qty in dishes_with_qty:
        unit_price = int(dish["price"])
        line_total = unit_price * qty
        prep = int(dish["prep_minutes"])
        total += line_total
        if prep > max_prep:
            max_prep = prep
        items_out.append(
            CartItemResponse(
                dish_id=str(dish["_id"]),
                name=str(dish["name"]),
                unit_price=unit_price,
                quantity=qty,
                line_total=line_total,
                prep_minutes=prep,
                veg_type=str(dish["veg_type"]),
                jain_friendly=bool(dish["jain_friendly"]),
                spice_level=int(dish["spice_level"]),
                allergens=list(dish["allergens"]),
            )
        )

    dist_km = haversine_km(user.lat, user.lng, float(restaurant["lat"]), float(restaurant["lng"]))
    eta = calculate_eta_minutes(max_prep, dist_km)
    budget_warning = user.budget is not None and total > user.budget
    budget_warning_message = (
        f"Total Rs {total} exceeds your profile budget of Rs {user.budget}."
        if budget_warning
        else None
    )
    return CartResponse(
        is_empty=False,
        restaurant_id=str(restaurant["_id"]),
        restaurant_name=str(restaurant["name"]),
        items=items_out,
        total=total,
        eta_minutes=eta,
        budget_warning=budget_warning,
        budget_warning_message=budget_warning_message,
        requires_high_value_confirmation=total > settings.HIGH_VALUE_THRESHOLD,
        constraints=CartConstraints(
            diet=constraints.get("diet"),
            exclude_allergens=list(constraints.get("exclude_allergens") or []),
            max_total=constraints.get("max_total"),
        ),
    )


def _snapshot_item(dish: dict[str, Any], qty: int) -> dict[str, Any]:
    return {
        "dish_id": str(dish["_id"]),
        "name": str(dish["name"]),
        "unit_price": int(dish["price"]),
        "quantity": qty,
        "prep_minutes": int(dish["prep_minutes"]),
        "veg_type": str(dish["veg_type"]),
        "jain_friendly": bool(dish["jain_friendly"]),
        "spice_level": int(dish["spice_level"]),
        "allergens": list(dish["allergens"]),
    }


async def view_cart(db: AsyncDatabase, user: UserResponse) -> CartResponse:
    cart = await carts_repo.get_cart_by_user(db, user.id)
    if cart is None or not cart.get("items") or not cart.get("restaurant_id"):
        return _empty_cart_response(cart.get("constraints") if cart else None)

    rest = await restaurants_repo.get_restaurant_by_id(db, cart["restaurant_id"])
    if rest is None:
        return _empty_cart_response(cart.get("constraints"))

    qty_by_id = {item["dish_id"]: int(item["quantity"]) for item in cart["items"]}
    dishes_map = await dishes_repo.get_dishes_by_ids(db, list(qty_by_id.keys()))
    dishes_with_qty = [(dishes_map[did], qty) for did, qty in qty_by_id.items() if did in dishes_map]
    if not dishes_with_qty:
        return _empty_cart_response(cart.get("constraints"))

    return _build_cart_response(
        user=user,
        restaurant=rest,
        dishes_with_qty=dishes_with_qty,
        constraints=cart.get("constraints") or {},
    )


async def clear_cart(db: AsyncDatabase, user: UserResponse) -> CartResponse:
    await carts_repo.delete_cart(db, user.id)
    return _empty_cart_response()


async def add_to_cart(
    db: AsyncDatabase,
    user: UserResponse,
    *,
    dish_id: str,
    quantity: int | None = None,
    mode: str = "add",
    replace_cart: bool = False,
    replace_dish_id: str | None = None,
    diet: str | None = None,
    exclude_allergens: list[str] | None = None,
    max_total: int | None = None,
) -> CartResponse:
    if mode not in {"add", "set"}:
        raise AppError(ErrorCode.INVALID_INPUT, "mode must be 'add' or 'set'.", 400)

    if replace_dish_id is not None:
        if not isinstance(replace_dish_id, str) or not replace_dish_id.strip():
            raise AppError(ErrorCode.INVALID_INPUT, "replace_dish_id must be a non-empty string.", 400)
        replace_dish_id = replace_dish_id.strip()
        if quantity is not None:
            validate_quantity(quantity, allow_zero=False)
        if replace_dish_id == dish_id:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "Replacement dish must be different from the dish being replaced.",
                400,
            )
    else:
        if quantity is None:
            quantity = 1
        validate_quantity(quantity, allow_zero=(mode == "set"))

    existing_cart = await carts_repo.get_cart_by_user(db, user.id)
    existing_constraints = (existing_cart or {}).get("constraints") or {}
    merged_constraints = merge_cart_constraints(
        existing_constraints,
        req_diet=diet,
        req_allergens=exclude_allergens,
        req_max_total=max_total,
        replace_max_total=True,
    )

    # Persist tightened diet/allergen constraints even if the upcoming mutation is rejected.
    tightened_only = {
        "diet": merged_constraints["diet"],
        "exclude_allergens": merged_constraints["exclude_allergens"],
        "max_total": existing_constraints.get("max_total"),
    }
    if (diet is not None or exclude_allergens) and tightened_only != existing_constraints:
        await carts_repo.save_cart_constraints(db, user.id, tightened_only)

    # Look up dish & restaurant
    dish = await dishes_repo.get_dish_by_id(db, dish_id)
    if dish is None:
        raise AppError(ErrorCode.NOT_FOUND, "Dish not found.", 404)
    target_rest = await restaurants_repo.get_restaurant_by_id(db, dish["restaurant_id"])
    if target_rest is None:
        raise AppError(ErrorCode.NOT_FOUND, "Restaurant not found.", 404)

    existing_rest_id = existing_cart.get("restaurant_id") if existing_cart else None
    existing_items = list(existing_cart.get("items") or []) if existing_cart else []
    qty_map: dict[str, int] = {it["dish_id"]: int(it["quantity"]) for it in existing_items}

    # Handle removal (mode="set", quantity=0)
    if replace_dish_id is None and mode == "set" and quantity == 0:
        if not existing_rest_id or dish_id not in qty_map:
            raise AppError(ErrorCode.NOT_FOUND, "Dish not found in cart.", 404)
        del qty_map[dish_id]
        if not qty_map:
            await carts_repo.delete_cart(db, user.id)
            return _empty_cart_response()
        dishes_map = await dishes_repo.get_dishes_by_ids(db, list(qty_map.keys()))
        dishes_with_qty = [(dishes_map[did], q) for did, q in qty_map.items()]
        rest = await restaurants_repo.get_restaurant_by_id(db, existing_rest_id)
        if rest is None:
            raise AppError(ErrorCode.NOT_FOUND, "Restaurant not found.", 404)
        enforce_guardrails(
            user=user,
            restaurant=rest,
            dishes_with_qty=dishes_with_qty,
            req_diet=merged_constraints["diet"],
            req_allergens=merged_constraints["exclude_allergens"],
            req_max_total=merged_constraints["max_total"],
        )
        await carts_repo.upsert_cart(
            db,
            user.id,
            restaurant_id=existing_rest_id,
            items=[_snapshot_item(d, q) for d, q in dishes_with_qty],
            constraints=merged_constraints,
        )
        return _build_cart_response(
            user=user,
            restaurant=rest,
            dishes_with_qty=dishes_with_qty,
            constraints=merged_constraints,
        )

    # Atomic single-dish swap path (replace_dish_id)
    if replace_dish_id is not None:
        if not existing_rest_id or replace_dish_id not in qty_map:
            raise AppError(ErrorCode.NOT_FOUND, "Dish to replace is not in your cart.", 404)
        replacement_qty = qty_map[replace_dish_id] if quantity is None else quantity
        validate_quantity(replacement_qty, allow_zero=False)

        if existing_rest_id != target_rest["_id"]:
            # Different restaurant: allow direct replacement ONLY if the cart holds just that one item.
            if len(qty_map) > 1 and not replace_cart:
                raise AppError(
                    ErrorCode.CART_CONFLICT,
                    "Cart contains other items from another restaurant. Ask the user before switching restaurants.",
                )
            candidate_qty_map = {dish_id: replacement_qty}
        else:
            # Same restaurant: atomically remove replace_dish_id and insert dish_id, keeping all other items.
            candidate_qty_map = dict(qty_map)
            del candidate_qty_map[replace_dish_id]
            if dish_id in candidate_qty_map and mode == "add":
                new_qty = candidate_qty_map[dish_id] + replacement_qty
            else:
                new_qty = replacement_qty
            validate_quantity(new_qty, allow_zero=False)
            candidate_qty_map[dish_id] = new_qty
    # Single-restaurant check
    elif existing_rest_id and existing_items and existing_rest_id != target_rest["_id"]:
        if not replace_cart:
            raise AppError(
                ErrorCode.CART_CONFLICT,
                "Cart contains items from another restaurant. Set replace_cart=true to switch.",
            )
        candidate_qty_map = {dish_id: quantity}
    else:
        candidate_qty_map = dict(qty_map)
        if mode == "add":
            new_qty = candidate_qty_map.get(dish_id, 0) + quantity
        else:
            new_qty = quantity
        validate_quantity(new_qty, allow_zero=False)
        candidate_qty_map[dish_id] = new_qty

    # Fetch fresh live DB docs for ALL items in the candidate cart and run guardrails
    # BEFORE writing anything — guarantees replace_cart=true leaves old cart untouched on failure!
    dishes_map = await dishes_repo.get_dishes_by_ids(db, list(candidate_qty_map.keys()))
    if len(dishes_map) != len(candidate_qty_map):
        raise AppError(ErrorCode.INVALID_INPUT, "One or more cart dishes are missing.", 400)
    dishes_with_qty = [(dishes_map[did], q) for did, q in candidate_qty_map.items()]

    enforce_guardrails(
        user=user,
        restaurant=target_rest,
        dishes_with_qty=dishes_with_qty,
        req_diet=merged_constraints["diet"],
        req_allergens=merged_constraints["exclude_allergens"],
        req_max_total=merged_constraints["max_total"],
    )

    await carts_repo.upsert_cart(
        db,
        user.id,
        restaurant_id=str(target_rest["_id"]),
        items=[_snapshot_item(d, q) for d, q in dishes_with_qty],
        constraints=merged_constraints,
    )
    return _build_cart_response(
        user=user,
        restaurant=target_rest,
        dishes_with_qty=dishes_with_qty,
        constraints=merged_constraints,
    )


async def remove_item(db: AsyncDatabase, user: UserResponse, dish_id: str) -> CartResponse:
    return await add_to_cart(db, user, dish_id=dish_id, quantity=0, mode="set")
