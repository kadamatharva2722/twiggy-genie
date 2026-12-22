from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(min_length=1, max_length=128)
    confirm_high_value: bool = False


class CancelOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=200)


class OrderItemResponse(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    prep_minutes: int
    line_total: int


class OrderResponse(BaseModel):
    order_id: str
    status: str
    restaurant_id: str
    restaurant_name: str
    city: str
    delivery_address: str
    items: list[OrderItemResponse]
    total: int
    eta_minutes: int
    high_value_confirmed: bool
    placed_at: datetime
    elapsed_seconds: float
    can_cancel: bool
    cancelled_at: datetime | None = None
    cancel_reason: str | None = None
    next_status_at: datetime | None = None


class OrderEnvelope(BaseModel):
    order: OrderResponse


class OrderListResponse(BaseModel):
    orders: list[OrderResponse]
