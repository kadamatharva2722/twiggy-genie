from fastapi import APIRouter, Depends
from pymongo.asynchronous.database import AsyncDatabase

from app.api.deps import get_current_user
from app.db import get_db
from app.models.auth import UserResponse
from app.models.order import (
    CancelOrderRequest,
    OrderEnvelope,
    OrderListResponse,
    PlaceOrderRequest,
)
from app.services import order_service

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("", response_model=OrderListResponse)
async def list_orders(
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> OrderListResponse:
    orders = await order_service.list_orders(db, current_user)
    return OrderListResponse(orders=orders)


@router.post("", response_model=OrderEnvelope, status_code=201)
async def place_order(
    payload: PlaceOrderRequest,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> OrderEnvelope:
    order = await order_service.place_order(
        db,
        current_user,
        confirmation_id=payload.confirmation_id,
        confirm_high_value=payload.confirm_high_value,
    )
    return OrderEnvelope(order=order)


@router.get("/{order_id}", response_model=OrderEnvelope)
async def get_order(
    order_id: str,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> OrderEnvelope:
    order = await order_service.track_order(db, current_user, order_id)
    return OrderEnvelope(order=order)


@router.post("/{order_id}/cancel", response_model=OrderEnvelope)
async def cancel_order(
    order_id: str,
    payload: CancelOrderRequest | None = None,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_db),
) -> OrderEnvelope:
    req = payload or CancelOrderRequest()
    order = await order_service.cancel_order(db, current_user, order_id, reason=req.reason)
    return OrderEnvelope(order=order)
