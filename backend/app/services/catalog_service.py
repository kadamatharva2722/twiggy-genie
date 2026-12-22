from __future__ import annotations

import math
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase

from app.errors import AppError, ErrorCode
from app.models.auth import UserResponse
from app.models.catalog import (
    DishSummary,
    MenuResponse,
    RestaurantDetailResponse,
    RestaurantSearchResponse,
    RestaurantSearchResult,
    RestaurantSummary,
)
from app.repos import dishes as dishes_repo
from app.repos import restaurants as restaurants_repo
from app.services.eta import calculate_eta_minutes, haversine_km
from app.services.guardrails import (
    dish_matches_safety,
    strictest_diet,
    validate_optional_allergens,
    validate_optional_diet,
)

CLOSED_MESSAGE = "This restaurant is currently closed and not accepting orders."


def _to_restaurant_summary(
    rest: dict[str, Any],
    *,
    distance_km: float,
    eta_estimate: int | None = None,
) -> RestaurantSummary:
    is_open = rest.get("is_open") is True
    return RestaurantSummary(
        restaurant_id=str(rest["_id"]),
        name=str(rest["name"]),
        city=str(rest["city"]),
        cuisine=str(rest["cuisine"]),
        rating=float(rest["rating"]),
        is_open=is_open,
        open_hours=str(rest.get("open_hours", "")),
        price_band=int(rest.get("price_band", 1)),
        distance_km=round(distance_km, 2),
        eta_minutes_estimate=eta_estimate,
        ordering_available=is_open,
        status_message=None if is_open else CLOSED_MESSAGE,
    )


def _to_dish_summary(dish: dict[str, Any], *, distance_km: float) -> DishSummary:
    prep = int(dish["prep_minutes"])
    return DishSummary(
        dish_id=str(dish["_id"]),
        restaurant_id=str(dish["restaurant_id"]),
        name=str(dish["name"]),
        veg_type=str(dish["veg_type"]),
        jain_friendly=bool(dish["jain_friendly"]),
        spice_level=int(dish["spice_level"]),
        allergens=list(dish["allergens"]),
        price=int(dish["price"]),
        prep_minutes=prep,
        rating=float(dish["rating"]),
        eta_minutes=calculate_eta_minutes(prep, distance_km),
    )


def _validate_spice_range(min_spice: int | None, max_spice: int | None) -> None:
    for label, val in (("min_spice", min_spice), ("max_spice", max_spice)):
        if val is not None and (val < 0 or val > 5):
            raise AppError(ErrorCode.INVALID_INPUT, f"{label} must be between 0 and 5.", 400)
    if min_spice is not None and max_spice is not None and min_spice > max_spice:
        raise AppError(ErrorCode.INVALID_INPUT, "min_spice cannot exceed max_spice.", 400)


async def search_restaurants(
    db: AsyncDatabase,
    user: UserResponse,
    *,
    query: str | None = None,
    cuisine: str | None = None,
    diet: str | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
    open_only: bool = True,
    limit: int = 10,
) -> RestaurantSearchResponse:
    if limit < 1 or limit > 25:
        raise AppError(ErrorCode.INVALID_INPUT, "limit must be between 1 and 25.", 400)
    if max_price is not None and max_price <= 0:
        raise AppError(ErrorCode.INVALID_INPUT, "max_price must be positive.", 400)
    if max_eta is not None and max_eta <= 0:
        raise AppError(ErrorCode.INVALID_INPUT, "max_eta must be positive.", 400)
    if min_rating is not None and (
        isinstance(min_rating, bool)
        or not math.isfinite(min_rating)
        or min_rating < 0
        or min_rating > 5
    ):
        raise AppError(ErrorCode.INVALID_INPUT, "min_rating must be a finite number between 0 and 5.", 400)
    _validate_spice_range(min_spice, max_spice)

    clean_diet = validate_optional_diet(diet)
    clean_allergens = validate_optional_allergens(exclude_allergens)
    effective_diet = strictest_diet(user.diet, clean_diet)
    effective_allergens = set(user.allergens) | set(clean_allergens)

    restaurants = await restaurants_repo.list_restaurants_by_city(
        db,
        user.city,
        open_only=open_only,
        cuisine=cuisine,
        min_rating=min_rating,
    )
    if not restaurants:
        return RestaurantSearchResponse(
            city=user.city,
            effective_diet=effective_diet,
            effective_allergens=sorted(effective_allergens),
            restaurants=[],
        )

    rest_ids = [r["_id"] for r in restaurants]
    all_dishes = await dishes_repo.list_dishes_by_restaurants(db, rest_ids)
    dishes_by_rest: dict[str, list[dict[str, Any]]] = {}
    for d in all_dishes:
        dishes_by_rest.setdefault(d["restaurant_id"], []).append(d)

    needle = " ".join(query.strip().split()).lower() if query and query.strip() else None

    results: list[tuple[int, float, int, RestaurantSearchResult]] = []
    for rest in restaurants:
        dist_km = haversine_km(user.lat, user.lng, float(rest["lat"]), float(rest["lng"]))
        rest_name_lower = str(rest["name"]).lower()
        rest_cuisine_lower = str(rest["cuisine"]).lower()
        rest_matches_query = (
            needle is not None
            and (needle in rest_name_lower or needle in rest_cuisine_lower)
        )

        matched_dishes: list[DishSummary] = []
        for dish in dishes_by_rest.get(rest["_id"], []):
            if not dish_matches_safety(
                dish,
                effective_diet=effective_diet,
                effective_allergens=effective_allergens,
            ):
                continue
            price = int(dish["price"])
            spice = int(dish["spice_level"])
            eta = calculate_eta_minutes(int(dish["prep_minutes"]), dist_km)
            if max_price is not None and price > max_price:
                continue
            if min_spice is not None and spice < min_spice:
                continue
            if max_spice is not None and spice > max_spice:
                continue
            if max_eta is not None and eta > max_eta:
                continue
            if needle is not None and not rest_matches_query:
                if needle not in str(dish["name"]).lower():
                    continue
            matched_dishes.append(_to_dish_summary(dish, distance_km=dist_km))

        if not matched_dishes:
            continue

        matched_dishes.sort(key=lambda d: (-d.rating, d.price, d.dish_id))
        best_eta = min(d.eta_minutes for d in matched_dishes if d.eta_minutes is not None)
        summary = _to_restaurant_summary(rest, distance_km=dist_km, eta_estimate=best_eta)
        # Never fuzzy-substitute by restaurant ID number (e.g., "Spice House 7" != R007).
        relevance = 0 if (needle is None or rest_matches_query) else 1
        results.append(
            (
                relevance,
                -summary.rating,
                best_eta,
                RestaurantSearchResult(
                    **summary.model_dump(),
                    matching_dishes=matched_dishes[:5],
                ),
            )
        )

    results.sort(key=lambda row: (row[0], row[1], row[2]))
    return RestaurantSearchResponse(
        city=user.city,
        effective_diet=effective_diet,
        effective_allergens=sorted(effective_allergens),
        restaurants=[row[3] for row in results[:limit]],
    )


async def get_restaurant_detail(
    db: AsyncDatabase,
    user: UserResponse,
    restaurant_id: str,
) -> RestaurantDetailResponse:
    rest = await restaurants_repo.get_restaurant_by_id(db, restaurant_id)
    if rest is None:
        raise AppError(ErrorCode.NOT_FOUND, "Restaurant not found.", 404)
    if str(rest["city"]).strip().lower() != user.city.strip().lower():
        raise AppError(ErrorCode.OUT_OF_CITY, f"Restaurant {restaurant_id} is not in {user.city}.")
    dist_km = haversine_km(user.lat, user.lng, float(rest["lat"]), float(rest["lng"]))
    return RestaurantDetailResponse(
        restaurant=_to_restaurant_summary(rest, distance_km=dist_km)
    )


async def get_menu(
    db: AsyncDatabase,
    user: UserResponse,
    restaurant_id: str,
    *,
    diet: str | None = None,
    exclude_allergens: list[str] | None = None,
    max_price: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    query: str | None = None,
) -> MenuResponse:
    if max_price is not None and max_price <= 0:
        raise AppError(ErrorCode.INVALID_INPUT, "max_price must be positive.", 400)
    _validate_spice_range(min_spice, max_spice)

    clean_diet = validate_optional_diet(diet)
    clean_allergens = validate_optional_allergens(exclude_allergens)
    effective_diet = strictest_diet(user.diet, clean_diet)
    effective_allergens = set(user.allergens) | set(clean_allergens)

    rest = await restaurants_repo.get_restaurant_by_id(db, restaurant_id)
    if rest is None:
        raise AppError(ErrorCode.NOT_FOUND, "Restaurant not found.", 404)
    if str(rest["city"]).strip().lower() != user.city.strip().lower():
        raise AppError(ErrorCode.OUT_OF_CITY, f"Restaurant {restaurant_id} is not in {user.city}.")

    # Note: get_menu works on closed restaurants and clearly marks is_open=False / status_message.
    dist_km = haversine_km(user.lat, user.lng, float(rest["lat"]), float(rest["lng"]))
    raw_dishes = await dishes_repo.list_dishes_by_restaurant(db, restaurant_id)
    needle = " ".join(query.strip().split()).lower() if query and query.strip() else None

    dishes_out: list[DishSummary] = []
    for dish in raw_dishes:
        if not dish_matches_safety(
            dish,
            effective_diet=effective_diet,
            effective_allergens=effective_allergens,
        ):
            continue
        if max_price is not None and int(dish["price"]) > max_price:
            continue
        if min_spice is not None and int(dish["spice_level"]) < min_spice:
            continue
        if max_spice is not None and int(dish["spice_level"]) > max_spice:
            continue
        if needle is not None and needle not in str(dish["name"]).lower():
            continue
        dishes_out.append(_to_dish_summary(dish, distance_km=dist_km))

    return MenuResponse(
        restaurant=_to_restaurant_summary(rest, distance_km=dist_km),
        effective_diet=effective_diet,
        effective_allergens=sorted(effective_allergens),
        dishes=dishes_out,
    )
