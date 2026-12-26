from fastapi import APIRouter, Depends
from pymongo.asynchronous.database import AsyncDatabase

from app.api.deps import get_current_user
from app.db import get_db
from app.models.auth import UserResponse
from app.models.cart import (
    AddCartItemRequest,
    CartResponse,
    PreviewOrderRequest,
    PreviewOrderResponse,
    UpdateCartItemRequest,
)
from app.services import cart_service, order_service

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartResponse)
async def view_cart(
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> CartResponse:
    return await cart_service.view_cart(db, current_user)


@router.post("/items", response_model=CartResponse)
async def add_cart_item(
    payload: AddCartItemRequest,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> CartResponse:
    return await cart_service.add_to_cart(
        db,
        current_user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        mode=payload.mode,
        replace_cart=payload.replace_cart,
        replace_dish_id=payload.replace_dish_id,
        diet=payload.diet,
        exclude_allergens=payload.exclude_allergens,
        max_total=payload.max_total,
    )


@router.patch("/items/{dish_id}", response_model=CartResponse)
async def update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> CartResponse:
    return await cart_service.add_to_cart(
        db,
        current_user,
        dish_id=dish_id,
        quantity=payload.quantity,
        mode="set",
        diet=payload.diet,
        exclude_allergens=payload.exclude_allergens,
        max_total=payload.max_total,
    )


@router.delete("/items/{dish_id}", response_model=CartResponse)
async def remove_cart_item(
    dish_id: str,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> CartResponse:
    return await cart_service.remove_item(db, current_user, dish_id)


@router.delete("", response_model=CartResponse)
async def clear_cart(
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> CartResponse:
    return await cart_service.clear_cart(db, current_user)


@router.post("/preview", response_model=PreviewOrderResponse)
async def preview_order(
    payload: PreviewOrderRequest | None = None,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> PreviewOrderResponse:
    req = payload or PreviewOrderRequest()
    return await order_service.preview_order(
        db,
        current_user,
        diet=req.diet,
        exclude_allergens=req.exclude_allergens,
        max_total=req.max_total,
    )
