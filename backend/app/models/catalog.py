from pydantic import BaseModel, ConfigDict


class RestaurantSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    price_band: int
    distance_km: float
    eta_minutes_estimate: int | None = None
    ordering_available: bool
    status_message: str | None = None


class DishSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int | None = None


class RestaurantSearchResult(RestaurantSummary):
    matching_dishes: list[DishSummary]


class RestaurantSearchResponse(BaseModel):
    city: str
    effective_diet: str
    effective_allergens: list[str]
    restaurants: list[RestaurantSearchResult]


class RestaurantDetailResponse(BaseModel):
    restaurant: RestaurantSummary


class MenuResponse(BaseModel):
    restaurant: RestaurantSummary
    effective_diet: str
    effective_allergens: list[str]
    dishes: list[DishSummary]
