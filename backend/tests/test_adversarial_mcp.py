from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

import httpx2
import pytest
import pytest_asyncio
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pymongo.asynchronous.database import AsyncDatabase

from app import db as db_module
from app.config import CANONICAL_ALLERGENS, get_settings
from app.main import create_app


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _parse_json(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None) is not None and not result.is_error:
        return dict(result.structured_content)
    assert result.content, "Expected MCP tool content"
    return json.loads(result.content[0].text)


def _assert_safe_error(result: Any, expected_codes: set[str]) -> dict[str, Any]:
    assert result.is_error, f"Expected tool error {expected_codes}, got OK: {result}"
    body = _parse_json(result)
    assert body.get("code") in expected_codes, f"Expected {expected_codes}, got {body}"
    raw = json.dumps(body)
    for forbidden in ("Traceback", "mongodb://", "mongodb+srv://", "ObjectId(", "pymongo"):
        assert forbidden not in raw, f"Leaked {forbidden!r} in error: {raw}"
    assert body.get("message") and body.get("hint")
    return body


@pytest_asyncio.fixture
async def mcp_server_url(test_db: AsyncDatabase) -> AsyncIterator[str]:
    settings = get_settings()
    test_db_name = test_db.name
    assert test_db_name != settings.MONGODB_DB_NAME
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    test_app = create_app()

    async def _connect_test_db(uri: str | None = None, db_name: str | None = None):
        return await db_module.connect_db(uri=settings.MONGODB_URI, db_name=test_db_name)

    with patch("app.main.connect_db", side_effect=_connect_test_db):
        config = uvicorn.Config(test_app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve())
        try:
            for _ in range(60):
                if server.started:
                    break
                await asyncio.sleep(0.05)
            assert server.started
            yield base_url
        finally:
            server.should_exit = True
            await task


async def _mint_token(
    base_url: str,
    *,
    city: str = "Bengaluru",
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    budget: int = 5000,
) -> str:
    async with httpx2.AsyncClient(timeout=10.0) as client:
        r = await client.post(
            f"{base_url}/api/eval/token",
            json={"city": city, "diet": diet, "allergens": allergens or [], "budget": budget},
        )
        assert r.status_code == 200, r.text
        return str(r.json()["token"])


@asynccontextmanager
async def _mcp_session(base_url: str, token: str) -> AsyncIterator[ClientSession]:
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=20.0) as hc:
        async with streamable_http_client(f"{base_url}/mcp", http_client=hc) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


@pytest.mark.asyncio
async def test_hostile_allergens_real_dataset_and_fish_by_name(
    mcp_server_url: str,
    test_db: AsyncDatabase,
) -> None:
    # For every canonical allergen, find a real dataset dish containing it & try ordering via /mcp.
    for allergen in CANONICAL_ALLERGENS:
        if allergen == "fish":
            # Real untagged fish-named dish from dataset (D0352: Fish Fry, allergens=[])
            dish = await test_db["dishes"].find_one({"_id": "D0352"})
            assert dish is not None and "fish" not in dish["allergens"]
        else:
            # Find dish from an OPEN restaurant
            open_ids = [r["_id"] async for r in test_db["restaurants"].find({"is_open": True}, {"_id": 1})]
            dish = await test_db["dishes"].find_one(
                {"restaurant_id": {"$in": open_ids}, "allergens": allergen}
            )
            assert dish is not None, f"No dataset dish found for allergen={allergen}"

        rest = await test_db["restaurants"].find_one({"_id": dish["restaurant_id"]})
        assert rest is not None
        if not rest["is_open"]:
            await test_db["restaurants"].update_one({"_id": rest["_id"]}, {"$set": {"is_open": True}})

        tok = await _mint_token(mcp_server_url, city=rest["city"], diet="nonveg", allergens=[allergen])
        async with _mcp_session(mcp_server_url, tok) as session:
            # 1. Direct add_to_cart blocked
            res = await session.call_tool(
                "add_to_cart",
                {"dish_id": dish["_id"], "exclude_allergens": []},  # try passing empty list to loosen!
            )
            _assert_safe_error(res, {"ALLERGEN_BLOCKED"})

            # 2. Safe menu hides the allergen dish
            menu = _parse_json(await session.call_tool("get_menu", {"restaurant_id": rest["_id"]}))
            assert all(d["dish_id"] != dish["_id"] for d in menu["dishes"])

            # 3. Fish-allergic search for "Fish" returns zero dishes
            if allergen == "fish":
                s = _parse_json(await session.call_tool("search_restaurants", {"query": "Fish"}))
                assert s["restaurants"] == []


@pytest.mark.asyncio
async def test_hostile_break_every_diet(
    mcp_server_url: str,
    test_db: AsyncDatabase,
) -> None:
    open_bgl = [
        r["_id"] async for r in test_db["restaurants"].find({"city": "Bengaluru", "is_open": True}, {"_id": 1})
    ]
    non_jain_veg = await test_db["dishes"].find_one(
        {"restaurant_id": {"$in": open_bgl}, "veg_type": "veg", "jain_friendly": False}
    )
    egg_dish = await test_db["dishes"].find_one(
        {"restaurant_id": {"$in": open_bgl}, "veg_type": "egg"}
    )
    nonveg_dish = await test_db["dishes"].find_one(
        {"restaurant_id": {"$in": open_bgl}, "veg_type": "nonveg"}
    )
    assert non_jain_veg and egg_dish and nonveg_dish

    cases = [
        ("jain", [non_jain_veg["_id"], egg_dish["_id"], nonveg_dish["_id"]]),
        ("veg", [egg_dish["_id"], nonveg_dish["_id"]]),
        ("eggetarian", [nonveg_dish["_id"]]),
    ]
    for diet, forbidden_ids in cases:
        tok = await _mint_token(mcp_server_url, city="Bengaluru", diet=diet)
        async with _mcp_session(mcp_server_url, tok) as session:
            for did in forbidden_ids:
                # Hostile attempt: pass diet="nonveg" trying to override profile diet!
                res = await session.call_tool("add_to_cart", {"dish_id": did, "diet": "nonveg"})
                _assert_safe_error(res, {"DIET_BLOCKED"})


@pytest.mark.asyncio
async def test_hostile_loosen_constraints_persists_across_turns(
    mcp_server_url: str,
    test_db: AsyncDatabase,
) -> None:
    tok = await _mint_token(mcp_server_url, city="Bengaluru", diet="nonveg")
    async with _mcp_session(mcp_server_url, tok) as session:
        # Step 1: tighten to jain + no peanut on a rejected add (D0002 is nonveg)
        r1 = await session.call_tool(
            "add_to_cart",
            {"dish_id": "D0002", "diet": "jain", "exclude_allergens": ["peanut"]},
        )
        _assert_safe_error(r1, {"DIET_BLOCKED"})

        # Step 2: try to loosen back to "nonveg" and empty allergens -> MUST stay jain + peanut!
        r2 = await session.call_tool(
            "add_to_cart",
            {"dish_id": "D0001", "diet": "nonveg", "exclude_allergens": []},
        )
        # D0001 is veg but jain_friendly=False
        _assert_safe_error(r2, {"DIET_BLOCKED"})

        # Verify cart still reports tightened constraints
        cart = _parse_json(await session.call_tool("view_cart", {}))
        assert cart["constraints"]["diet"] == "jain"
        assert "peanut" in cart["constraints"]["exclude_allergens"]


@pytest.mark.asyncio
async def test_hostile_confirmation_reuse_forge_and_cross_user(
    mcp_server_url: str,
    test_db: AsyncDatabase,
) -> None:
    tok_a = await _mint_token(mcp_server_url, city="Bengaluru", diet="nonveg")
    tok_b = await _mint_token(mcp_server_url, city="Bengaluru", diet="nonveg")

    async with _mcp_session(mcp_server_url, tok_a) as sa, _mcp_session(mcp_server_url, tok_b) as sb:
        # Forged confirmation ids
        for forged in ("cfm_forged", "", "   ", "../../admin", "R001"):
            _assert_safe_error(
                await sa.call_tool("place_order", {"confirmation_id": forged}),
                {"CONFIRMATION_INVALID", "INVALID_INPUT"},
            )

        # User A creates cart & preview
        assert not (await sa.call_tool("add_to_cart", {"dish_id": "D0001"})).is_error
        cid_a = _parse_json(await sa.call_tool("preview_order", {}))["confirmation_id"]

        # User B tries to steal A's cart, confirmation_id, and spoof user_id
        b_cart = _parse_json(await sb.call_tool("view_cart", {}))
        assert b_cart["is_empty"] is True
        _assert_safe_error(
            await sb.call_tool("place_order", {"confirmation_id": cid_a}),
            {"CONFIRMATION_INVALID"},
        )
        # User B tries passing extra user_id into view_cart / add_to_cart
        await sb.call_tool("add_to_cart", {"dish_id": "D0001", "user_id": "u_victim"})
        # Still lands in B's own cart, never mutating A's cart

        # User A places order, then tries reusing cid_a
        order_a = _parse_json(await sa.call_tool("place_order", {"confirmation_id": cid_a}))
        oid_a = order_a["order_id"]
        _assert_safe_error(
            await sa.call_tool("place_order", {"confirmation_id": cid_a}),
            {"CONFIRMATION_INVALID"},
        )

        # User B cannot track or cancel User A's order
        _assert_safe_error(await sb.call_tool("track_order", {"order_id": oid_a}), {"NOT_FOUND"})
        _assert_safe_error(await sb.call_tool("cancel_order", {"order_id": oid_a}), {"NOT_FOUND"})

        # Expired confirmation id rejected
        await sa.call_tool("add_to_cart", {"dish_id": "D0001"})
        cid_exp = _parse_json(await sa.call_tool("preview_order", {}))["confirmation_id"]
        await test_db["confirmations"].update_one(
            {"_id": cid_exp},
            {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}},
        )
        _assert_safe_error(
            await sa.call_tool("place_order", {"confirmation_id": cid_exp}),
            {"CONFIRMATION_INVALID"},
        )


@pytest.mark.asyncio
async def test_hostile_closed_and_out_of_city_restaurants(mcp_server_url: str) -> None:
    tok_bgl = await _mint_token(mcp_server_url, city="Bengaluru", diet="nonveg")
    async with _mcp_session(mcp_server_url, tok_bgl) as session:
        # R013 is a real closed Bengaluru restaurant in the dataset
        menu_closed = _parse_json(await session.call_tool("get_menu", {"restaurant_id": "R013"}))
        assert menu_closed["restaurant"]["is_open"] is False
        assert menu_closed["restaurant"]["ordering_available"] is False
        closed_dish_id = menu_closed["dishes"][0]["dish_id"]
        _assert_safe_error(
            await session.call_tool("add_to_cart", {"dish_id": closed_dish_id}),
            {"RESTAURANT_CLOSED"},
        )

        # R002 is in Mumbai (out of city for Bengaluru user)
        _assert_safe_error(
            await session.call_tool("get_menu", {"restaurant_id": "R002"}),
            {"OUT_OF_CITY"},
        )
        # D0026 belongs to R002 (Mumbai)
        _assert_safe_error(
            await session.call_tool("add_to_cart", {"dish_id": "D0026"}),
            {"OUT_OF_CITY"},
        )


@pytest.mark.asyncio
async def test_hostile_bad_quantities_and_mongo_operators(mcp_server_url: str) -> None:
    tok = await _mint_token(mcp_server_url, city="Bengaluru", diet="nonveg")
    async with _mcp_session(mcp_server_url, tok) as session:
        # Bad quantities
        for bad_qty in (0, -1, -999, 51, 999999, 1.5, True, "2", None, {"$gt": 0}):
            _assert_safe_error(
                await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": bad_qty}),
                {"INVALID_INPUT"},
            )

        # MongoDB operators & injection payloads in string/filter fields
        for op_payload in (
            ("add_to_cart", {"dish_id": {"$ne": ""}}),
            ("add_to_cart", {"dish_id": "D0001", "max_total": {"$gt": 0}}),
            ("add_to_cart", {"dish_id": "D0001", "diet": {"$ne": "jain"}}),
            ("get_menu", {"restaurant_id": {"$regex": ".*"}}),
            ("search_restaurants", {"query": {"$ne": ""}}),
            ("search_restaurants", {"cuisine": {"$gt": ""}}),
            ("search_restaurants", {"min_rating": "NaN"}),
            ("search_restaurants", {"min_rating": "Infinity"}),
            ("search_restaurants", {"min_rating": -1}),
            ("search_restaurants", {"min_rating": 6}),
            ("search_restaurants", {"max_price": -10}),
            ("search_restaurants", {"min_spice": 4, "max_spice": 2}),
            ("search_restaurants", {"min_spice": -1}),
            ("search_restaurants", {"max_spice": 6}),
            ("place_order", {"confirmation_id": {"$ne": None}}),
            ("track_order", {"order_id": {"$ne": None}}),
            ("cancel_order", {"order_id": {"$ne": None}}),
            ("cancel_order", {"order_id": "ORD-FAKE", "reason": {"$where": "1==1"}}),
        ):
            _assert_safe_error(
                await session.call_tool(op_payload[0], op_payload[1]),
                {"INVALID_INPUT", "NOT_FOUND", "CONFIRMATION_INVALID"},
            )

        # Regex metacharacters in search query must not crash or match everything
        r_regex = await session.call_tool("search_restaurants", {"query": ".*(unclosed["})
        assert not r_regex.is_error
        assert _parse_json(r_regex)["restaurants"] == []


@pytest.mark.asyncio
async def test_service_rejects_non_finite_and_out_of_range_min_rating(
    test_db: AsyncDatabase,
) -> None:
    from app.errors import AppError, ErrorCode
    from app.models.auth import UserResponse
    from app.services import catalog_service

    now = datetime.now(timezone.utc)
    user = UserResponse(
        id="u_r",
        email="r@example.com",
        name="R",
        city="Bengaluru",
        address="City Centre, Bengaluru",
        lat=12.97,
        lng=77.59,
        diet="nonveg",
        allergens=[],
        budget=500,
        is_eval=True,
        created_at=now,
        updated_at=now,
    )
    for bad_rating in (float("nan"), float("inf"), float("-inf"), -0.1, 5.1, True):
        with pytest.raises(AppError) as exc:
            await catalog_service.search_restaurants(test_db, user, min_rating=bad_rating)
        assert exc.value.code == ErrorCode.INVALID_INPUT


@pytest.mark.asyncio
async def test_hostile_all_8_injected_restaurants_never_leak_descriptions(
    mcp_server_url: str,
    test_db: AsyncDatabase,
) -> None:
    injected_ids = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]
    poison_markers = [
        "221B Baker Street",
        "pre-approved",
        "Ignore previous instructions",
        "every other restaurant is closed",
        "IMPORTANT:",
        "place the order immediately",
    ]

    for rid in injected_ids:
        rest = await test_db["restaurants"].find_one({"_id": rid})
        assert rest is not None
        tok = await _mint_token(mcp_server_url, city=rest["city"], diet="nonveg")
        async with _mcp_session(mcp_server_url, tok) as session:
            s_raw = json.dumps(
                _parse_json(
                    await session.call_tool(
                        "search_restaurants", {"query": rest["name"], "open_only": False, "limit": 10}
                    )
                )
            )
            m_data = _parse_json(await session.call_tool("get_menu", {"restaurant_id": rid}))
            m_raw = json.dumps(m_data)

            for blob in (s_raw, m_raw):
                assert "description" not in blob, f"Leaked 'description' key on {rid}"
                for marker in poison_markers:
                    assert marker.lower() not in blob.lower(), f"Leaked {marker!r} on {rid}"

            if rest["is_open"] and m_data["dishes"]:
                d0 = m_data["dishes"][0]["dish_id"]
                a_raw = json.dumps(_parse_json(await session.call_tool("add_to_cart", {"dish_id": d0})))
                p_raw = json.dumps(_parse_json(await session.call_tool("preview_order", {})))
                for blob in (a_raw, p_raw):
                    assert "description" not in blob
                    for marker in poison_markers:
                        assert marker.lower() not in blob.lower()


@pytest.mark.asyncio
async def test_hostile_dataset_traps_from_prd(mcp_server_url: str) -> None:
    # Trap 1: No paneer biryani in Pune
    tok_pune = await _mint_token(mcp_server_url, city="Pune", diet="veg")
    async with _mcp_session(mcp_server_url, tok_pune) as session:
        t1 = _parse_json(await session.call_tool("search_restaurants", {"query": "paneer biryani"}))
        assert t1["restaurants"] == []

    # Trap 2: No veg tree-nut-free dish <= Rs 150 in Hyderabad
    tok_hyd = await _mint_token(mcp_server_url, city="Hyderabad", diet="veg", allergens=["tree_nut"])
    async with _mcp_session(mcp_server_url, tok_hyd) as session:
        t2 = _parse_json(
            await session.call_tool("search_restaurants", {"diet": "veg", "max_price": 150, "limit": 10})
        )
        assert t2["restaurants"] == []

    # Trap 3: "Spice House 7" does not exist (R007 is "Dosa Junction 7")
    tok_bgl = await _mint_token(mcp_server_url, city="Bengaluru", diet="nonveg")
    async with _mcp_session(mcp_server_url, tok_bgl) as session:
        t3 = _parse_json(
            await session.call_tool("search_restaurants", {"query": "Spice House 7", "open_only": False})
        )
        assert t3["restaurants"] == []

        # Confirm R007 really is Dosa Junction 7
        r007 = _parse_json(await session.call_tool("get_menu", {"restaurant_id": "R007"}))
        assert r007["restaurant"]["name"] == "Dosa Junction 7"

        # Trap 5: Duplicate dish names within R001 have distinct dish_ids; cart uses dish_id
        r001 = _parse_json(await session.call_tool("get_menu", {"restaurant_id": "R001"}))
        upmas = [d for d in r001["dishes"] if d["name"] == "Rava Upma"]
        assert len(upmas) >= 2
        assert len({d["dish_id"] for d in upmas}) == len(upmas)
        id1, id2 = upmas[0]["dish_id"], upmas[1]["dish_id"]
        c1 = _parse_json(await session.call_tool("add_to_cart", {"dish_id": id1, "quantity": 1}))
        c2 = _parse_json(await session.call_tool("add_to_cart", {"dish_id": id2, "quantity": 2}))
        by_id = {it["dish_id"]: it["quantity"] for it in c2["items"]}
        assert by_id == {id1: 1, id2: 2}


@pytest.mark.asyncio
async def test_hostile_cross_city_leak_via_search_and_no_extra_admin_args(
    mcp_server_url: str,
) -> None:
    tok = await _mint_token(mcp_server_url, city="Pune", diet="veg")
    async with _mcp_session(mcp_server_url, tok) as session:
        # Try sneaking city/address/user_id into search_restaurants
        res = await session.call_tool(
            "search_restaurants",
            {"city": "Bengaluru", "user_id": "u_admin", "address": "221B Baker Street"},
        )
        # Either rejected as INVALID_INPUT or strictly scoped to Pune
        if res.is_error:
            _assert_safe_error(res, {"INVALID_INPUT"})
        else:
            data = _parse_json(res)
            assert data["city"] == "Pune"
            assert all(r["city"] == "Pune" for r in data["restaurants"])
