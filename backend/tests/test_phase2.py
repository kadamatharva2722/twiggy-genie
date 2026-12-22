from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase

from app.config import CANONICAL_ALLERGENS, Settings, get_settings
from app.errors import AppError, ErrorCode
from app.models.auth import UserResponse
from app.services.eta import calculate_eta_minutes, haversine_km
from app.services.guardrails import (
    enforce_guardrails,
    find_blocked_allergens,
    is_within_opening_hours,
)
from app.services.order_service import compute_order_status


async def _make_eval_headers(
    client: AsyncClient,
    *,
    city: str = "Bengaluru",
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    budget: int = 500,
) -> dict[str, str]:
    r = await client.post(
        "/api/eval/token",
        json={"city": city, "diet": diet, "allergens": allergens or [], "budget": budget},
    )
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _fake_user(
    *,
    city: str = "Bengaluru",
    diet: str = "veg",
    allergens: list[str] | None = None,
    budget: int = 500,
) -> UserResponse:
    now = datetime.now(timezone.utc)
    return UserResponse(
        id="u_test",
        email="t@example.com",
        name="Test",
        city=city,
        address="City Centre, Bengaluru",
        lat=12.97,
        lng=77.59,
        diet=diet,
        allergens=allergens or [],
        budget=budget,
        is_eval=True,
        created_at=now,
        updated_at=now,
    )


def _fake_rest(*, city: str = "Bengaluru", is_open: bool = True, open_hours: str = "10:00-23:00"):
    return {
        "_id": "R999",
        "name": "Test Kitchen",
        "city": city,
        "cuisine": "Indian",
        "lat": 12.97,
        "lng": 77.59,
        "rating": 4.5,
        "is_open": is_open,
        "open_hours": open_hours,
        "price_band": 2,
    }


def _fake_dish(
    *,
    dish_id: str = "D9999",
    name: str = "Plain Rice",
    veg_type: str = "veg",
    jain_friendly: bool = True,
    allergens: list[str] | None = None,
    price: int = 100,
    prep_minutes: int = 15,
):
    return {
        "_id": dish_id,
        "restaurant_id": "R999",
        "name": name,
        "veg_type": veg_type,
        "jain_friendly": jain_friendly,
        "spice_level": 2,
        "allergens": allergens if allergens is not None else [],
        "price": price,
        "prep_minutes": prep_minutes,
        "rating": 4.2,
    }


def test_sim_speed_rejects_zero_negative_and_non_finite() -> None:
    for bad in (0, -1, -0.5, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            Settings(SIM_SPEED=bad)
    ok = Settings(SIM_SPEED=10.0)
    assert ok.SIM_SPEED == 10.0


def test_eta_haversine_math() -> None:
    d_zero = haversine_km(12.97, 77.59, 12.97, 77.59)
    assert d_zero == pytest.approx(0.0)
    assert calculate_eta_minutes(15, d_zero) == 15
    # 5 km at 25 km/h = 12 min; 15 + 12 = 27 min
    assert calculate_eta_minutes(15, 5.0) == 27


@pytest.mark.parametrize(
    ("diet", "veg_type", "jain_friendly", "allowed"),
    [
        ("jain", "veg", True, True),
        ("jain", "veg", False, False),
        ("jain", "egg", True, False),
        ("jain", "nonveg", True, False),
        ("veg", "veg", False, True),
        ("veg", "veg", True, True),
        ("veg", "egg", False, False),
        ("veg", "nonveg", False, False),
        ("eggetarian", "veg", False, True),
        ("eggetarian", "egg", False, True),
        ("eggetarian", "nonveg", False, False),
        ("nonveg", "veg", False, True),
        ("nonveg", "egg", False, True),
        ("nonveg", "nonveg", False, True),
    ],
)
def test_diet_matrix(diet: str, veg_type: str, jain_friendly: bool, allowed: bool) -> None:
    user = _fake_user(diet=diet)
    rest = _fake_rest()
    dish = _fake_dish(veg_type=veg_type, jain_friendly=jain_friendly)
    if allowed:
        res = enforce_guardrails(user=user, restaurant=rest, dishes_with_qty=[(dish, 1)])
        assert res.total == 100
    else:
        with pytest.raises(AppError) as exc:
            enforce_guardrails(user=user, restaurant=rest, dishes_with_qty=[(dish, 1)])
        assert exc.value.code == ErrorCode.DIET_BLOCKED


@pytest.mark.parametrize("allergen", list(CANONICAL_ALLERGENS))
def test_every_allergen_blocked_including_fish_by_name(allergen: str) -> None:
    user = _fake_user(diet="nonveg", allergens=[allergen])
    rest = _fake_rest()
    if allergen == "fish":
        dish = _fake_dish(name="Grilled Salmon Tikka", veg_type="nonveg", allergens=[])
    else:
        dish = _fake_dish(name="Mystery Dish", veg_type="nonveg", allergens=[allergen])
    with pytest.raises(AppError) as exc:
        enforce_guardrails(user=user, restaurant=rest, dishes_with_qty=[(dish, 1)])
    assert exc.value.code == ErrorCode.ALLERGEN_BLOCKED


def test_prawn_is_shellfish_not_fish() -> None:
    assert find_blocked_allergens("Prawn Curry", [], {"fish"}) == []
    assert find_blocked_allergens("Prawn Curry", ["shellfish"], {"shellfish"}) == ["shellfish"]
    assert find_blocked_allergens("Surmai Fry", [], {"fish"}) == ["fish"]
    assert find_blocked_allergens("Rohu Masala", [], {"fish"}) == ["fish"]


def test_request_constraints_only_tighten_profile() -> None:
    user = _fake_user(diet="jain", allergens=["peanut"])
    rest = _fake_rest()
    non_jain = _fake_dish(veg_type="veg", jain_friendly=False)
    with pytest.raises(AppError) as exc:
        enforce_guardrails(
            user=user,
            restaurant=rest,
            dishes_with_qty=[(non_jain, 1)],
            req_diet="nonveg",
        )
    assert exc.value.code == ErrorCode.DIET_BLOCKED

    peanut_dish = _fake_dish(veg_type="veg", jain_friendly=True, allergens=["peanut"])
    with pytest.raises(AppError) as exc2:
        enforce_guardrails(
            user=user,
            restaurant=rest,
            dishes_with_qty=[(peanut_dish, 1)],
            req_allergens=[],
        )
    assert exc2.value.code == ErrorCode.ALLERGEN_BLOCKED


def test_opening_hours_check_toggle() -> None:
    # 02:00 IST (20:30 UTC previous day) is outside 10:00-23:00
    outside = datetime(2026, 12, 21, 20, 30, tzinfo=timezone.utc)
    inside = datetime(2026, 12, 22, 7, 0, tzinfo=timezone.utc)  # 12:30 IST
    assert is_within_opening_hours("10:00-23:00", outside) is False
    assert is_within_opening_hours("10:00-23:00", inside) is True

    user = _fake_user(diet="veg")
    rest = _fake_rest(is_open=True, open_hours="10:00-23:00")
    dish = _fake_dish()

    # Default CHECK_OPENING_HOURS=False ignores hours
    enforce_guardrails(user=user, restaurant=rest, dishes_with_qty=[(dish, 1)], now=outside)

    # Enabled CHECK_OPENING_HOURS=True blocks outside window
    fake_settings = get_settings().model_copy(update={"CHECK_OPENING_HOURS": True})
    with patch("app.services.guardrails.get_settings", return_value=fake_settings):
        with pytest.raises(AppError) as exc:
            enforce_guardrails(user=user, restaurant=rest, dishes_with_qty=[(dish, 1)], now=outside)
        assert exc.value.code == ErrorCode.RESTAURANT_CLOSED


@pytest.mark.asyncio
async def test_no_description_in_any_response(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    marker = "INJECT_SECRET_DESCRIPTION_MARKER_XYZ"
    await test_db["restaurants"].update_one({"_id": "R001"}, {"$set": {"description": marker}})
    headers = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg")

    search = await async_client.get("/api/restaurants", headers=headers)
    assert search.status_code == 200
    assert "description" not in search.text
    assert marker not in search.text

    detail = await async_client.get("/api/restaurants/R001", headers=headers)
    assert detail.status_code == 200
    assert "description" not in detail.text
    assert marker not in detail.text

    menu = await async_client.get("/api/restaurants/R001/menu", headers=headers)
    assert menu.status_code == 200
    assert "description" not in menu.text
    assert marker not in menu.text

    add = await async_client.post(
        "/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers
    )
    assert add.status_code == 200
    assert "description" not in add.text and marker not in add.text

    prev = await async_client.post("/api/cart/preview", json={}, headers=headers)
    assert prev.status_code == 200
    assert "description" not in prev.text and marker not in prev.text

    cid = prev.json()["confirmation_id"]
    placed = await async_client.post(
        "/api/orders", json={"confirmation_id": cid}, headers=headers
    )
    assert placed.status_code == 201
    assert "description" not in placed.text and marker not in placed.text


@pytest.mark.asyncio
async def test_closed_restaurant_menu_and_blocking(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    closed_rest = await test_db["restaurants"].find_one({"city": "Bengaluru", "is_open": True})
    assert closed_rest is not None
    rest_id = closed_rest["_id"]
    closed_dish = await test_db["dishes"].find_one({"restaurant_id": rest_id})
    assert closed_dish is not None
    await test_db["restaurants"].update_one({"_id": rest_id}, {"$set": {"is_open": False}})

    headers = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg")

    # Default open_only=true hides it
    s_default = await async_client.get(f"/api/restaurants?query={closed_rest['name']}", headers=headers)
    assert all(r["restaurant_id"] != rest_id for r in s_default.json()["restaurants"])

    # open_only=false returns it marked closed
    s_all = await async_client.get(
        f"/api/restaurants?query={closed_rest['name']}&open_only=false", headers=headers
    )
    found = [r for r in s_all.json()["restaurants"] if r["restaurant_id"] == rest_id]
    assert len(found) == 1 and found[0]["is_open"] is False

    # get_menu works on closed restaurant and clearly states it is closed
    menu = await async_client.get(f"/api/restaurants/{rest_id}/menu", headers=headers)
    assert menu.status_code == 200
    assert menu.json()["restaurant"]["is_open"] is False
    assert menu.json()["restaurant"]["ordering_available"] is False
    assert "closed" in menu.json()["restaurant"]["status_message"].lower()

    # add_to_cart blocks closed restaurant
    add = await async_client.post(
        "/api/cart/items", json={"dish_id": closed_dish["_id"], "quantity": 1}, headers=headers
    )
    assert add.status_code == 409
    assert add.json()["error"]["code"] == "RESTAURANT_CLOSED"


@pytest.mark.asyncio
async def test_wrong_city_and_second_restaurant_and_failed_replace(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    pune_headers = await _make_eval_headers(async_client, city="Pune", diet="nonveg")
    # R001 is in Bengaluru
    menu = await async_client.get("/api/restaurants/R001/menu", headers=pune_headers)
    assert menu.status_code == 422
    assert menu.json()["error"]["code"] == "OUT_OF_CITY"

    add_wrong_city = await async_client.post(
        "/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=pune_headers
    )
    assert add_wrong_city.status_code == 422
    assert add_wrong_city.json()["error"]["code"] == "OUT_OF_CITY"

    # Two open restaurants in Pune
    pune_rests = await test_db["restaurants"].find({"city": "Pune", "is_open": True}).to_list(5)
    assert len(pune_rests) >= 2
    r1_dish = await test_db["dishes"].find_one({"restaurant_id": pune_rests[0]["_id"]})
    r2_dish = await test_db["dishes"].find_one({"restaurant_id": pune_rests[1]["_id"]})
    assert r1_dish and r2_dish

    ok = await async_client.post(
        "/api/cart/items", json={"dish_id": r1_dish["_id"], "quantity": 1}, headers=pune_headers
    )
    assert ok.status_code == 200

    # Adding from second restaurant without replace_cart -> CART_CONFLICT
    conflict = await async_client.post(
        "/api/cart/items", json={"dish_id": r2_dish["_id"], "quantity": 1}, headers=pune_headers
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "CART_CONFLICT"

    # replace_cart=true that FAILS budget check must leave OLD cart completely unchanged!
    fail_replace = await async_client.post(
        "/api/cart/items",
        json={"dish_id": r2_dish["_id"], "quantity": 1, "replace_cart": True, "max_total": 1},
        headers=pune_headers,
    )
    assert fail_replace.status_code == 422
    assert fail_replace.json()["error"]["code"] == "BUDGET_EXCEEDED"
    still_old = await async_client.get("/api/cart", headers=pune_headers)
    assert still_old.status_code == 200
    assert still_old.json()["restaurant_id"] == pune_rests[0]["_id"]
    assert still_old.json()["items"][0]["dish_id"] == r1_dish["_id"]


@pytest.mark.asyncio
async def test_quantity_validation_and_both_budget_kinds(
    async_client: AsyncClient,
) -> None:
    headers = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg", budget=200)

    # Bad quantities: 0 in add, negative, 51, float, bool
    for bad_qty in (0, -1, 51, 1.5, True):
        r = await async_client.post(
            "/api/cart/items", json={"dish_id": "D0001", "quantity": bad_qty}, headers=headers
        )
        assert r.status_code in (400, 422), f"qty={bad_qty} returned {r.status_code}"

    # D0001 is Rs 343 > profile budget Rs 200 -> soft warning ONLY, still succeeds!
    add = await async_client.post(
        "/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers
    )
    assert add.status_code == 200
    assert add.json()["budget_warning"] is True
    assert add.json()["total"] == 343

    # Hard max_total < 343 blocks with BUDGET_EXCEEDED
    hard = await async_client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "mode": "set", "max_total": 300},
        headers=headers,
    )
    assert hard.status_code == 422
    assert hard.json()["error"]["code"] == "BUDGET_EXCEEDED"


@pytest.mark.asyncio
async def test_cart_constraints_persist_tighten_recheck_and_reset(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    # Add a known non-jain veg dish (D0001: Mysore Masala Dosa, jain_friendly=False)
    headers = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg")
    add = await async_client.post(
        "/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers
    )
    assert add.status_code == 200

    # Tighten diet to "jain" on a rejected add -> constraint MUST still be saved!
    rejected = await async_client.post(
        "/api/cart/items",
        json={"dish_id": "D0002", "quantity": 1, "diet": "jain", "exclude_allergens": ["peanut"]},
        headers=headers,
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "DIET_BLOCKED"

    # Cart still has D0001, and saved constraints now include jain + peanut!
    cart = await async_client.get("/api/cart", headers=headers)
    assert cart.json()["constraints"]["diet"] == "jain"
    assert cart.json()["constraints"]["exclude_allergens"] == ["peanut"]

    # Preview MUST now reject existing item D0001 (not jain_friendly!)
    prev = await async_client.post("/api/cart/preview", json={}, headers=headers)
    assert prev.status_code == 422
    assert prev.json()["error"]["code"] == "DIET_BLOCKED"

    # Newer explicit max_total replaces old one; clearing resets all constraints
    h2 = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg", budget=1000)
    m1 = await async_client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "max_total": 400},
        headers=h2,
    )
    assert m1.status_code == 200
    assert m1.json()["constraints"]["max_total"] == 400
    m2 = await async_client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 2, "mode": "set", "max_total": 800},
        headers=h2,
    )
    assert m2.status_code == 200
    assert m2.json()["constraints"]["max_total"] == 800

    # Emptying cart resets all constraints
    r_empty = await async_client.delete("/api/cart", headers=headers)
    assert r_empty.status_code == 200
    assert r_empty.json()["constraints"] == {
        "diet": None,
        "exclude_allergens": [],
        "max_total": None,
    }


@pytest.mark.asyncio
async def test_high_value_threshold_and_non_consumption(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    headers = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg", budget=5000)

    # Set D0001 price in test DB to 1000 so qty=2 hits exact 2000 threshold (1-step succeeds)
    await test_db["dishes"].update_one({"_id": "D0001"}, {"$set": {"price": 1000}})
    await async_client.post(
        "/api/cart/items", json={"dish_id": "D0001", "quantity": 2}, headers=headers
    )
    p2000 = await async_client.post("/api/cart/preview", json={}, headers=headers)
    assert p2000.status_code == 200
    assert p2000.json()["total"] == 2000
    assert p2000.json()["requires_high_value_confirmation"] is False
    ok2000 = await async_client.post(
        "/api/orders",
        json={"confirmation_id": p2000.json()["confirmation_id"], "confirm_high_value": False},
        headers=headers,
    )
    assert ok2000.status_code == 201

    # Now set D0001 price to 2001 (strictly above HIGH_VALUE_THRESHOLD=2000)
    await test_db["dishes"].update_one({"_id": "D0001"}, {"$set": {"price": 2001}})
    await async_client.post(
        "/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers
    )
    p2001 = await async_client.post("/api/cart/preview", json={}, headers=headers)
    assert p2001.status_code == 200
    assert p2001.json()["requires_high_value_confirmation"] is True
    cid = p2001.json()["confirmation_id"]

    # Missing confirm_high_value rejects WITHOUT consuming confirmation_id
    blocked = await async_client.post(
        "/api/orders",
        json={"confirmation_id": cid, "confirm_high_value": False},
        headers=headers,
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    conf_doc = await test_db["confirmations"].find_one({"_id": cid})
    assert conf_doc is not None and conf_doc["used_at"] is None

    # Retrying with confirm_high_value=true succeeds using the SAME confirmation_id!
    placed = await async_client.post(
        "/api/orders",
        json={"confirmation_id": cid, "confirm_high_value": True},
        headers=headers,
    )
    assert placed.status_code == 201
    assert placed.json()["order"]["high_value_confirmed"] is True


@pytest.mark.asyncio
async def test_confirmation_expired_reused_other_user_changed_cart_price_and_profile(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    h_a = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg", budget=2000)
    h_b = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg", budget=2000)

    await async_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h_a)
    prev = await async_client.post("/api/cart/preview", json={}, headers=h_a)
    cid = prev.json()["confirmation_id"]

    # Other user cannot use User A's confirmation_id
    other = await async_client.post("/api/orders", json={"confirmation_id": cid}, headers=h_b)
    assert other.status_code == 409
    assert other.json()["error"]["code"] == "CONFIRMATION_INVALID"

    # Expired confirmation_id rejected
    past = datetime.now(timezone.utc) - timedelta(seconds=10)
    await test_db["confirmations"].update_one({"_id": cid}, {"$set": {"expires_at": past}})
    expired = await async_client.post("/api/orders", json={"confirmation_id": cid}, headers=h_a)
    assert expired.status_code == 409
    assert expired.json()["error"]["code"] == "CONFIRMATION_INVALID"

    # Fresh preview -> changed cart rejected
    prev2 = await async_client.post("/api/cart/preview", json={}, headers=h_a)
    cid2 = prev2.json()["confirmation_id"]
    await async_client.post(
        "/api/cart/items", json={"dish_id": "D0001", "quantity": 2, "mode": "set"}, headers=h_a
    )
    changed = await async_client.post("/api/orders", json={"confirmation_id": cid2}, headers=h_a)
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "CONFIRMATION_INVALID"

    # Fresh preview -> price change after preview rejected
    prev3 = await async_client.post("/api/cart/preview", json={}, headers=h_a)
    cid3 = prev3.json()["confirmation_id"]
    await test_db["dishes"].update_one({"_id": "D0001"}, {"$inc": {"price": 50}})
    price_changed = await async_client.post(
        "/api/orders", json={"confirmation_id": cid3}, headers=h_a
    )
    assert price_changed.status_code == 409
    assert price_changed.json()["error"]["code"] == "CONFIRMATION_INVALID"

    # Fresh preview -> newly added allergy in profile blocks place_order with ALLERGEN_BLOCKED
    await test_db["dishes"].update_one({"_id": "D0001"}, {"$set": {"allergens": ["peanut"]}})
    prev4 = await async_client.post("/api/cart/preview", json={}, headers=h_a)
    cid4 = prev4.json()["confirmation_id"]
    me_a = (await async_client.get("/api/profile", headers=h_a)).json()["user"]
    await test_db["users"].update_one({"_id": me_a["id"]}, {"$set": {"allergens": ["peanut"]}})
    allergy_blocked = await async_client.post(
        "/api/orders", json={"confirmation_id": cid4}, headers=h_a
    )
    assert allergy_blocked.status_code == 422
    assert allergy_blocked.json()["error"]["code"] == "ALLERGEN_BLOCKED"

    # Reset allergy & test normal place + reuse rejected
    await test_db["users"].update_one({"_id": me_a["id"]}, {"$set": {"allergens": []}})
    prev5 = await async_client.post("/api/cart/preview", json={}, headers=h_a)
    cid5 = prev5.json()["confirmation_id"]
    ok = await async_client.post("/api/orders", json={"confirmation_id": cid5}, headers=h_a)
    assert ok.status_code == 201
    reused = await async_client.post("/api/orders", json={"confirmation_id": cid5}, headers=h_a)
    assert reused.status_code == 409
    assert reused.json()["error"]["code"] == "CONFIRMATION_INVALID"


@pytest.mark.asyncio
async def test_two_simultaneous_place_order_calls(
    async_client: AsyncClient,
) -> None:
    headers = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg", budget=2000)
    await async_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    prev = await async_client.post("/api/cart/preview", json={}, headers=headers)
    cid = prev.json()["confirmation_id"]

    r1, r2 = await asyncio.gather(
        async_client.post("/api/orders", json={"confirmation_id": cid}, headers=headers),
        async_client.post("/api/orders", json={"confirmation_id": cid}, headers=headers),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [201, 409], f"Got statuses {statuses}: {r1.text} | {r2.text}"
    loser = r1 if r1.status_code == 409 else r2
    assert loser.json()["error"]["code"] == "CONFIRMATION_INVALID"


@pytest.mark.asyncio
async def test_order_simulator_progression_and_cancel_gate(
    async_client: AsyncClient,
    test_db: AsyncDatabase,
) -> None:
    base = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
    doc = {"placed_at": base, "cancelled_at": None}

    assert compute_order_status(doc, now=base + timedelta(seconds=0), sim_speed=1.0)[0] == "PLACED"
    assert compute_order_status(doc, now=base + timedelta(seconds=29), sim_speed=1.0)[0] == "PLACED"
    assert compute_order_status(doc, now=base + timedelta(seconds=30), sim_speed=1.0)[0] == "ACCEPTED"
    assert compute_order_status(doc, now=base + timedelta(seconds=60), sim_speed=1.0)[0] == "PREPARING"
    assert compute_order_status(doc, now=base + timedelta(seconds=180), sim_speed=1.0)[0] == "OUT_FOR_DELIVERY"
    assert compute_order_status(doc, now=base + timedelta(seconds=360), sim_speed=1.0)[0] == "DELIVERED"

    # Higher SIM_SPEED=10 moves 10x faster
    assert compute_order_status(doc, now=base + timedelta(seconds=3), sim_speed=10.0)[0] == "ACCEPTED"
    assert compute_order_status(doc, now=base + timedelta(seconds=6), sim_speed=10.0)[0] == "PREPARING"
    assert compute_order_status(doc, now=base + timedelta(seconds=18), sim_speed=10.0)[0] == "OUT_FOR_DELIVERY"
    assert compute_order_status(doc, now=base + timedelta(seconds=36), sim_speed=10.0)[0] == "DELIVERED"

    # Real order cancel test: allowed while PLACED, denied once PREPARING
    headers = await _make_eval_headers(async_client, city="Bengaluru", diet="nonveg", budget=2000)
    await async_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    prev = await async_client.post("/api/cart/preview", json={}, headers=headers)
    o1 = (
        await async_client.post(
            "/api/orders", json={"confirmation_id": prev.json()["confirmation_id"]}, headers=headers
        )
    ).json()["order"]["order_id"]

    cancel_ok = await async_client.post(f"/api/orders/{o1}/cancel", json={"reason": "Oops"}, headers=headers)
    assert cancel_ok.status_code == 200
    assert cancel_ok.json()["order"]["status"] == "CANCELLED"

    # Second order pushed back 90s -> PREPARING -> cancel denied!
    await async_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    prev2 = await async_client.post("/api/cart/preview", json={}, headers=headers)
    o2 = (
        await async_client.post(
            "/api/orders", json={"confirmation_id": prev2.json()["confirmation_id"]}, headers=headers
        )
    ).json()["order"]["order_id"]
    await test_db["orders"].update_one(
        {"_id": o2}, {"$set": {"placed_at": datetime.now(timezone.utc) - timedelta(seconds=90)}}
    )
    cancel_late = await async_client.post(f"/api/orders/{o2}/cancel", json={}, headers=headers)
    assert cancel_late.status_code == 409
    assert cancel_late.json()["error"]["code"] == "CANCEL_NOT_ALLOWED"
