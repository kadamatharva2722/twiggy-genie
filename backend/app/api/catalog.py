from fastapi import APIRouter, Depends, Query
from pymongo.asynchronous.database import AsyncDatabase

from app.api.deps import get_current_user
from app.db import get_db
from app.models.auth import UserResponse
from app.models.catalog import (
    MenuResponse,
    RestaurantDetailResponse,
    RestaurantSearchResponse,
)
from app.services import catalog_service

router = APIRouter(prefix="/api/restaurants", tags=["catalog"])


@router.get("", response_model=RestaurantSearchResponse)
async def search_restaurants(
    query: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    diet: str | None = Query(default=None),
    max_price: int | None = Query(default=None),
    min_rating: float | None = Query(default=None),
    max_eta: int | None = Query(default=None),
    min_spice: int | None = Query(default=None),
    max_spice: int | None = Query(default=None),
    exclude_allergens: list[str] | None = Query(default=None),
    open_only: bool = Query(default=True),
    limit: int = Query(default=10),
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> RestaurantSearchResponse:
    return await catalog_service.search_restaurants(
        db,
        current_user,
        query=query,
        cuisine=cuisine,
        diet=diet,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=exclude_allergens,
        open_only=open_only,
        limit=limit,
    )


@router.get("/{restaurant_id}", response_model=RestaurantDetailResponse)
async def get_restaurant(
    restaurant_id: str,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> RestaurantDetailResponse:
    return await catalog_service.get_restaurant_detail(db, current_user, restaurant_id)


@router.get("/{restaurant_id}/menu", response_model=MenuResponse)
async def get_menu(
    restaurant_id: str,
    diet: str | None = Query(default=None),
    exclude_allergens: list[str] | None = Query(default=None),
    max_price: int | None = Query(default=None),
    min_spice: int | None = Query(default=None),
    max_spice: int | None = Query(default=None),
    query: str | None = Query(default=None),
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> MenuResponse:
    return await catalog_service.get_menu(
        db,
        current_user,
        restaurant_id,
        diet=diet,
        exclude_allergens=exclude_allergens,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        query=query,
    )
