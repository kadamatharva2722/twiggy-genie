from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, OperationFailure

from app.config import get_settings
from app.db import get_client
from app.errors import AppError, ErrorCode
from app.models.auth import UserResponse
from app.models.cart import CartItemResponse, PreviewOrderResponse
from app.models.order import OrderItemResponse, OrderResponse
from app.repos import carts as carts_repo
from app.repos import confirmations as confirmations_repo
from app.repos import dishes as dishes_repo
from app.repos import orders as orders_repo
from app.repos import restaurants as restaurants_repo
from app.repos import users as users_repo
from app.services.auth_service import to_user_response
from app.services.eta import calculate_eta_minutes, haversine_km
from app.services.guardrails import (
    compute_cart_hash,
    compute_profile_hash,
    enforce_guardrails,
    merge_cart_constraints,
)

# Simulator thresholds (in simulated seconds)
ACCEPTED_AT_S = 30.0
PREPARING_AT_S = 60.0
OUT_FOR_DELIVERY_AT_S = 180.0
DELIVERED_AT_S = 360.0
CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED"}


def compute_order_status(
    order_doc: dict[str, Any],
    *,
    now: datetime | None = None,
    sim_speed: float | None = None,
) -> tuple[str, float, datetime | None]:
    """Compute effective status, simulated elapsed seconds, and next transition UTC time."""
    speed = sim_speed if sim_speed is not None else get_settings().SIM_SPEED
    placed_at: datetime = order_doc["placed_at"]
    current = now or datetime.now(timezone.utc)
    real_elapsed = max(0.0, (current - placed_at).total_seconds())
    sim_elapsed = real_elapsed * speed

    if order_doc.get("cancelled_at") is not None:
        return "CANCELLED", sim_elapsed, None

    if sim_elapsed < ACCEPTED_AT_S:
        next_at = placed_at + timedelta(seconds=ACCEPTED_AT_S / speed)
        return "PLACED", sim_elapsed, next_at
    if sim_elapsed < PREPARING_AT_S:
        next_at = placed_at + timedelta(seconds=PREPARING_AT_S / speed)
        return "ACCEPTED", sim_elapsed, next_at
    if sim_elapsed < OUT_FOR_DELIVERY_AT_S:
        next_at = placed_at + timedelta(seconds=OUT_FOR_DELIVERY_AT_S / speed)
        return "PREPARING", sim_elapsed, next_at
    if sim_elapsed < DELIVERED_AT_S:
        next_at = placed_at + timedelta(seconds=DELIVERED_AT_S / speed)
        return "OUT_FOR_DELIVERY", sim_elapsed, next_at
    return "DELIVERED", sim_elapsed, None


def to_order_response(order_doc: dict[str, Any], *, now: datetime | None = None) -> OrderResponse:
    status, sim_elapsed, next_at = compute_order_status(order_doc, now=now)
    items = [
        OrderItemResponse(
            dish_id=it["dish_id"],
            name=it["name"],
            unit_price=int(it["unit_price"]),
            quantity=int(it["quantity"]),
            prep_minutes=int(it["prep_minutes"]),
            line_total=int(it["unit_price"]) * int(it["quantity"]),
        )
        for it in order_doc["items"]
    ]
    return OrderResponse(
        order_id=order_doc["_id"],
        status=status,
        restaurant_id=order_doc["restaurant_id"],
        restaurant_name=order_doc["restaurant_name"],
        city=order_doc["city"],
        delivery_address=order_doc["delivery_address"],
        items=items,
        total=int(order_doc["total"]),
        eta_minutes=int(order_doc["eta_minutes"]),
        high_value_confirmed=bool(order_doc.get("high_value_confirmed", False)),
        placed_at=order_doc["placed_at"],
        elapsed_seconds=round(sim_elapsed, 2),
        can_cancel=status in CANCELLABLE_STATUSES,
        cancelled_at=order_doc.get("cancelled_at"),
        cancel_reason=order_doc.get("cancel_reason"),
        next_status_at=next_at,
    )


async def preview_order(
    db: AsyncDatabase,
    user: UserResponse,
    *,
    diet: str | None = None,
    exclude_allergens: list[str] | None = None,
    max_total: int | None = None,
) -> PreviewOrderResponse:
    settings = get_settings()
    cart = await carts_repo.get_cart_by_user(db, user.id)
    existing_constraints = (cart or {}).get("constraints") or {}
    merged_constraints = merge_cart_constraints(
        existing_constraints,
        req_diet=diet,
        req_allergens=exclude_allergens,
        req_max_total=max_total,
        replace_max_total=True,
    )

    if diet is not None or exclude_allergens:
        await carts_repo.save_cart_constraints(db, user.id, merged_constraints)

    if cart is None or not cart.get("items") or not cart.get("restaurant_id"):
        raise AppError(ErrorCode.INVALID_INPUT, "Cart is empty.", status_code=400)

    rest = await restaurants_repo.get_restaurant_by_id(db, cart["restaurant_id"])
    if rest is None:
        raise AppError(ErrorCode.NOT_FOUND, "Restaurant not found.", 404)

    qty_map = {it["dish_id"]: int(it["quantity"]) for it in cart["items"]}
    dishes_map = await dishes_repo.get_dishes_by_ids(db, list(qty_map.keys()))
    if len(dishes_map) != len(qty_map):
        raise AppError(ErrorCode.INVALID_INPUT, "One or more cart dishes are missing.", 400)
    dishes_with_qty = [(dishes_map[did], qty) for did, qty in qty_map.items()]

    # Gate 2 guardrail check against fresh DB docs
    result = enforce_guardrails(
        user=user,
        restaurant=rest,
        dishes_with_qty=dishes_with_qty,
        req_diet=merged_constraints["diet"],
        req_allergens=merged_constraints["exclude_allergens"],
        req_max_total=merged_constraints["max_total"],
    )

    cart_hash = compute_cart_hash(str(rest["_id"]), dishes_with_qty)
    profile_hash = compute_profile_hash(user)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=settings.CONFIRMATION_TTL_SECONDS)
    confirmation_id = f"cfm_{secrets.token_urlsafe(16)}"
    requires_hv = result.total > settings.HIGH_VALUE_THRESHOLD

    await confirmations_repo.insert_confirmation(
        db,
        {
            "_id": confirmation_id,
            "user_id": user.id,
            "restaurant_id": str(rest["_id"]),
            "cart_hash": cart_hash,
            "profile_hash": profile_hash,
            "total": result.total,
            "requires_high_value_confirmation": requires_hv,
            "constraints": merged_constraints,
            "created_at": now,
            "expires_at": expires_at,
            "used_at": None,
        },
    )

    max_prep = max(int(d["prep_minutes"]) for d, _ in dishes_with_qty)
    dist_km = haversine_km(user.lat, user.lng, float(rest["lat"]), float(rest["lng"]))
    eta = calculate_eta_minutes(max_prep, dist_km)

    items_out = [
        CartItemResponse(
            dish_id=str(d["_id"]),
            name=str(d["name"]),
            unit_price=int(d["price"]),
            quantity=q,
            line_total=int(d["price"]) * q,
            prep_minutes=int(d["prep_minutes"]),
            veg_type=str(d["veg_type"]),
            jain_friendly=bool(d["jain_friendly"]),
            spice_level=int(d["spice_level"]),
            allergens=list(d["allergens"]),
        )
        for d, q in dishes_with_qty
    ]
    return PreviewOrderResponse(
        confirmation_id=confirmation_id,
        expires_at=expires_at,
        restaurant_id=str(rest["_id"]),
        restaurant_name=str(rest["name"]),
        delivery_address=user.address,
        items=items_out,
        total=result.total,
        eta_minutes=eta,
        requires_high_value_confirmation=requires_hv,
        budget_warning=result.budget_warning,
        budget_warning_message=result.budget_warning_message,
        effective_diet=result.effective_diet,
        effective_allergens=result.effective_allergens,
    )


async def place_order(
    db: AsyncDatabase,
    user: UserResponse,
    *,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> OrderResponse:
    settings = get_settings()
    client = get_client()
    if client is None:
        raise RuntimeError("Database client is not connected")

    now = datetime.now(timezone.utc)
    try:
        async with client.start_session() as session:
            async with await session.start_transaction():
                conf = await confirmations_repo.get_confirmation_for_user(
                    db, user.id, confirmation_id, session=session
                )
                if conf is None or conf.get("used_at") is not None or conf["expires_at"] <= now:
                    raise AppError(
                        ErrorCode.CONFIRMATION_INVALID,
                        "Confirmation is invalid, expired, or already used.",
                    )

                fresh_user_doc = await users_repo.get_user_by_id(db, user.id)
                if fresh_user_doc is None:
                    raise AppError(ErrorCode.UNAUTHENTICATED, "Authentication required.", 401)
                fresh_user = to_user_response(fresh_user_doc)

                cart = await carts_repo.get_cart_by_user(db, user.id, session=session)
                if cart is None or not cart.get("items") or not cart.get("restaurant_id"):
                    raise AppError(
                        ErrorCode.CONFIRMATION_INVALID,
                        "Cart is empty or changed since preview.",
                    )
                if cart["restaurant_id"] != conf["restaurant_id"]:
                    raise AppError(
                        ErrorCode.CONFIRMATION_INVALID,
                        "Cart restaurant changed since preview.",
                    )

                rest = await restaurants_repo.get_restaurant_by_id(
                    db, cart["restaurant_id"], session=session
                )
                if rest is None:
                    raise AppError(ErrorCode.NOT_FOUND, "Restaurant not found.", 404)

                qty_map = {it["dish_id"]: int(it["quantity"]) for it in cart["items"]}
                dishes_map = await dishes_repo.get_dishes_by_ids(
                    db, list(qty_map.keys()), session=session
                )
                if len(dishes_map) != len(qty_map):
                    raise AppError(
                        ErrorCode.CONFIRMATION_INVALID,
                        "Cart dishes changed since preview.",
                    )
                dishes_with_qty = [(dishes_map[did], qty) for did, qty in qty_map.items()]

                # Check live cart hash (includes fresh dish prices!)
                live_cart_hash = compute_cart_hash(str(rest["_id"]), dishes_with_qty)
                if live_cart_hash != conf["cart_hash"]:
                    raise AppError(
                        ErrorCode.CONFIRMATION_INVALID,
                        "Cart items or prices changed since preview. Please preview again.",
                    )

                # Tighten constraints across preview & current cart
                merged_constraints = merge_cart_constraints(
                    conf.get("constraints"),
                    req_diet=(cart.get("constraints") or {}).get("diet"),
                    req_allergens=(cart.get("constraints") or {}).get("exclude_allergens"),
                    req_max_total=(cart.get("constraints") or {}).get("max_total"),
                    replace_max_total=False,
                )

                # Gate 3 guardrail check against fresh DB docs (catches new allergies immediately)
                result = enforce_guardrails(
                    user=fresh_user,
                    restaurant=rest,
                    dishes_with_qty=dishes_with_qty,
                    req_diet=merged_constraints["diet"],
                    req_allergens=merged_constraints["exclude_allergens"],
                    req_max_total=merged_constraints["max_total"],
                    now=now,
                )

                # Any profile change after preview (even non-violating) requires a new preview
                if compute_profile_hash(fresh_user) != conf.get("profile_hash"):
                    raise AppError(
                        ErrorCode.CONFIRMATION_INVALID,
                        "Profile changed since preview. Please preview again.",
                    )

                # High-value gate strictly > HIGH_VALUE_THRESHOLD; MUST NOT consume confirmation_id
                if result.total > settings.HIGH_VALUE_THRESHOLD and not confirm_high_value:
                    raise AppError(
                        ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED,
                        f"Order total Rs {result.total} exceeds Rs {settings.HIGH_VALUE_THRESHOLD}. "
                        "Confirm again with confirm_high_value=true.",
                    )

                # Atomically consume confirmation_id
                consumed = await confirmations_repo.consume_confirmation_atomic(
                    db,
                    user.id,
                    confirmation_id,
                    now=now,
                    session=session,
                )
                if not consumed:
                    raise AppError(
                        ErrorCode.CONFIRMATION_INVALID,
                        "Confirmation is invalid, expired, or already used.",
                    )

                max_prep = max(int(d["prep_minutes"]) for d, _ in dishes_with_qty)
                dist_km = haversine_km(
                    fresh_user.lat, fresh_user.lng, float(rest["lat"]), float(rest["lng"])
                )
                eta = calculate_eta_minutes(max_prep, dist_km)

                order_doc: dict[str, Any] = {
                    "_id": f"ORD-{now.strftime('%Y%m%d')}-{uuid4().hex[:6].upper()}",
                    "user_id": user.id,
                    "restaurant_id": str(rest["_id"]),
                    "restaurant_name": str(rest["name"]),
                    "city": str(rest["city"]),
                    "delivery_address": fresh_user.address,
                    "items": [
                        {
                            "dish_id": str(d["_id"]),
                            "name": str(d["name"]),
                            "unit_price": int(d["price"]),
                            "quantity": q,
                            "prep_minutes": int(d["prep_minutes"]),
                        }
                        for d, q in dishes_with_qty
                    ],
                    "total": result.total,
                    "eta_minutes": eta,
                    "confirmation_id": confirmation_id,
                    "high_value_confirmed": result.total > settings.HIGH_VALUE_THRESHOLD,
                    "placed_at": now,
                    "cancelled_at": None,
                    "cancel_reason": None,
                }
                await orders_repo.insert_order(db, order_doc, session=session)
                await carts_repo.delete_cart(db, user.id, session=session)
                return to_order_response(order_doc, now=now)
    except AppError:
        raise
    except DuplicateKeyError:
        raise AppError(
            ErrorCode.CONFIRMATION_INVALID,
            "Confirmation is invalid, expired, or already used.",
        )
    except OperationFailure as exc:
        if exc.code == 112 or exc.has_error_label("TransientTransactionError"):
            raise AppError(
                ErrorCode.CONFIRMATION_INVALID,
                "Confirmation is invalid, expired, or already used.",
            )
        raise


async def list_orders(db: AsyncDatabase, user: UserResponse) -> list[OrderResponse]:
    docs = await orders_repo.list_orders_for_user(db, user.id)
    now = datetime.now(timezone.utc)
    return [to_order_response(doc, now=now) for doc in docs]


async def track_order(
    db: AsyncDatabase,
    user: UserResponse,
    order_id: str | None = None,
) -> OrderResponse:
    if order_id is None:
        docs = await orders_repo.list_orders_for_user(db, user.id)
        if not docs:
            raise AppError(ErrorCode.NOT_FOUND, "Order not found.", 404)
        return to_order_response(docs[0])

    doc = await orders_repo.get_order_for_user(db, user.id, order_id)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Order not found.", 404)
    return to_order_response(doc)


async def cancel_order(
    db: AsyncDatabase,
    user: UserResponse,
    order_id: str,
    *,
    reason: str | None = None,
) -> OrderResponse:
    doc = await orders_repo.get_order_for_user(db, user.id, order_id)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Order not found.", 404)

    now = datetime.now(timezone.utc)
    status, _, _ = compute_order_status(doc, now=now)
    if status not in CANCELLABLE_STATUSES:
        raise AppError(
            ErrorCode.CANCEL_NOT_ALLOWED,
            f"Order cannot be cancelled in status {status}.",
        )

    updated = await orders_repo.cancel_order_if_uncancelled(
        db, user.id, order_id, cancelled_at=now, reason=reason
    )
    if updated is None:
        raise AppError(ErrorCode.CANCEL_NOT_ALLOWED, "Order is already cancelled.")
    return to_order_response(updated, now=now)
