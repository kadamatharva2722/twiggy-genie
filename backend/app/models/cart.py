from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator


class CartConstraints(BaseModel):
    diet: str | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    max_total: int | None = None


class AddCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=1, max_length=40)
    quantity: StrictInt | None = None
    mode: Literal["add", "set"] = "add"
    replace_cart: bool = False
    replace_dish_id: str | None = Field(default=None, min_length=1, max_length=40)
    diet: str | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    max_total: StrictInt | None = None

    @model_validator(mode="after")
    def _reject_explicit_null_quantity(self) -> "AddCartItemRequest":
        if "quantity" in self.model_fields_set and self.quantity is None:
            raise ValueError("quantity must be an integer, not null")
        return self


class UpdateCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: StrictInt
    diet: str | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    max_total: StrictInt | None = None


class PreviewOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: str | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    max_total: StrictInt | None = None


class CartItemResponse(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int
    prep_minutes: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]


class CartResponse(BaseModel):
    is_empty: bool
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    items: list[CartItemResponse] = Field(default_factory=list)
    total: int = 0
    eta_minutes: int | None = None
    budget_warning: bool = False
    budget_warning_message: str | None = None
    requires_high_value_confirmation: bool = False
    constraints: CartConstraints = Field(default_factory=CartConstraints)


class PreviewOrderResponse(BaseModel):
    confirmation_id: str
    expires_at: datetime
    restaurant_id: str
    restaurant_name: str
    delivery_address: str
    items: list[CartItemResponse]
    total: int
    eta_minutes: int
    requires_high_value_confirmation: bool
    budget_warning: bool
    budget_warning_message: str | None = None
    effective_diet: str
    effective_allergens: list[str]
