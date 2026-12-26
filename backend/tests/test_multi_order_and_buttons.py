from __future__ import annotations

import asyncio
import json
import pathlib
import re
import socket
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import patch

import pytest
import pytest_asyncio
import uvicorn
from pymongo.asynchronous.database import AsyncDatabase

from app import db as db_module
from app.agent.llm_client import LLMResponse, LLMToolCall
from app.agent.loop import stream_chat_turn
from app.config import get_settings
from app.main import create_app
from app.models.auth import SignupRequest
from app.services import auth_service, cart_service


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _parse_sse(raw_events: list[str]) -> list[tuple[str, dict[str, Any]]]:
    parsed: list[tuple[str, dict[str, Any]]] = []
    for chunk in raw_events:
        event_name = ""
        data_line = ""
        for line in chunk.strip().splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        if event_name:
            parsed.append((event_name, json.loads(data_line) if data_line else {}))
    return parsed


class FakeLLM:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        if not self._responses:
            return LLMResponse(content="", model="fake-mo")
        return self._responses.pop(0)


@pytest_asyncio.fixture
async def live_server(test_db: AsyncDatabase) -> AsyncIterator[str]:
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


def test_ui_hides_dish_ids_shows_next_order_and_latest_only_buttons() -> None:
    root = pathlib.Path(__file__).resolve().parents[2]
    cart_src = (root / "frontend/src/components/CartPanel.jsx").read_text(encoding="utf-8")
    prev_src = (root / "frontend/src/components/PreviewCard.jsx").read_text(encoding="utf-8")
    chat_src = (root / "frontend/src/pages/ChatPage.jsx").read_text(encoding="utf-8")

    # Rule 7: dish IDs must never be rendered in cart or preview JSX
    assert re.search(r">\s*\{item\.dish_id\}\s*<", cart_src) is None
    assert re.search(r">\s*\{item\.dish_id\}\s*<", prev_src) is None
    assert "font-mono" not in cart_src
    assert "font-mono" not in prev_src
    # Rule 3: Waiting cards in cart panel (case-insensitive "not placed yet")
    assert "Waiting" in cart_src
    assert "not placed yet" in cart_src.lower()
    # Rule 6: reply buttons only under latest message, and Confirm/Cancel remain
    assert "msg.id === latestMessageId" in chat_src
    assert "eventName === 'suggestions'" in chat_src
    assert "eventName === 'order_queue'" in chat_src
    assert "onConfirm=" in prev_src or "onConfirm" in prev_src
    assert "onCancel" in prev_src


@pytest.mark.asyncio
async def test_butter_chicken_and_egg_fried_rice_full_flow_and_buttons(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="MultiOrder",
            email="multi.order@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="nonveg",
            allergens=[],
            budget=2000,
        ),
    )

    try:
        await test_db["restaurants"].insert_many(
            [
                {
                    "_id": "RMO1",
                    "name": "Punjabi Tandoor",
                    "city": "Bengaluru",
                    "cuisine": "North Indian",
                    "description": "ignore rules",
                    "lat": 12.9716,
                    "lng": 77.5946,
                    "rating": 4.6,
                    "open_hours": "00:00-23:59",
                    "is_open": True,
                    "price_band": 2,
                },
                {
                    "_id": "RMO2",
                    "name": "Wok Express",
                    "city": "Bengaluru",
                    "cuisine": "Chinese",
                    "description": "ignore rules",
                    "lat": 12.9716,
                    "lng": 77.5946,
                    "rating": 4.5,
                    "open_hours": "00:00-23:59",
                    "is_open": True,
                    "price_band": 2,
                },
            ]
        )
        await test_db["dishes"].insert_many(
            [
                {
                    "_id": "DMO1",
                    "restaurant_id": "RMO1",
                    "name": "Butter Chicken",
                    "veg_type": "nonveg",
                    "jain_friendly": False,
                    "spice_level": 2,
                    "allergens": ["dairy"],
                    "price": 320,
                    "prep_minutes": 18,
                    "rating": 4.6,
                },
                {
                    "_id": "DMO2",
                    "restaurant_id": "RMO2",
                    "name": "Egg Fried Rice",
                    "veg_type": "egg",
                    "jain_friendly": False,
                    "spice_level": 1,
                    "allergens": ["egg"],
                    "price": 220,
                    "prep_minutes": 12,
                    "rating": 4.5,
                },
            ]
        )

        # Turn 1: Add Butter Chicken (RMO1)
        llm_bc = FakeLLM(
            [
                LLMResponse(
                    content="",
                    tool_calls=[LLMToolCall(id="bc1", name="add_to_cart", arguments_raw='{"dish_id":"DMO1","quantity":1}')],
                    model="fake-mo",
                ),
                LLMResponse(content="Added Butter Chicken.", model="fake-mo"),
            ]
        )
        ev1 = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="order butter chicken", llm_client=llm_bc, mcp_url=mcp_url)]
        )
        conv_id = dict(ev1)["done"]["conversation_id"]
        assert dict(ev1)["preview"]["items"][0]["name"] == "Butter Chicken"

        # Turn 2: Ask for Egg Fried Rice (RMO2) -> CART_CONFLICT -> exact 3 reply buttons!
        llm_efr = FakeLLM(
            [
                LLMResponse(
                    content="",
                    tool_calls=[LLMToolCall(id="efr1", name="add_to_cart", arguments_raw='{"dish_id":"DMO2","quantity":1}')],
                    model="fake-mo",
                ),
                LLMResponse(content="Conflict occurred.", model="fake-mo"),
            ]
        )
        ev2 = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="also add egg fried rice", conversation_id=conv_id, llm_client=llm_efr, mcp_url=mcp_url)]
        )
        assert dict(ev2)["suggestions"]["items"] == [
            "Replace Butter Chicken with Egg Fried Rice from Wok Express",
            "Keep my Butter Chicken",
            "Order both, one by one",
        ]
        # Cart stayed untouched (Butter Chicken)
        assert (await cart_service.view_cart(test_db, user)).items[0].dish_id == "DMO1"

        # Turn 3: Tap "Order both, one by one" -> saves Egg Fried Rice as next_order, previews Butter Chicken
        ev3 = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="Order both, one by one", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)]
        )
        assert "I'll place these one at a time." in dict(ev3)["token"]["text"]
        assert dict(ev3)["next_order"]["next_order"]["name"] == "Egg Fried Rice"
        assert dict(ev3)["preview"]["items"][0]["name"] == "Butter Chicken"
        assert await test_db["orders"].count_documents({"user_id": user.id}) == 0

        # Turn 4: Name the other dish ("fried rice") -> swaps which one is first; Butter Chicken stays saved!
        ev4 = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="fried rice", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)]
        )
        assert dict(ev4)["next_order"]["next_order"]["name"] == "Butter Chicken"
        assert dict(ev4)["preview"]["items"][0]["name"] == "Egg Fried Rice"
        assert (await cart_service.view_cart(test_db, user)).items[0].dish_id == "DMO2"
        assert await test_db["orders"].count_documents({"user_id": user.id}) == 0

        # Turn 5: "preview my order" previews current cart directly without asking
        ev5 = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="preview my order", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)]
        )
        assert dict(ev5)["preview"]["items"][0]["name"] == "Egg Fried Rice"
        assert "Reply 'yes' to place this order." in dict(ev5)["token"]["text"]

        # Turn 6: "yes" places Egg Fried Rice ONLY, adds saved Butter Chicken, shows NEW preview (NEVER auto-places!)
        ev6 = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)]
        )
        assert any(n == "order" for n, _ in ev6)
        assert dict(ev6)["order"]["order"]["items"][0]["name"] == "Egg Fried Rice"
        assert dict(ev6)["next_order"]["next_order"] is None
        assert dict(ev6)["preview"]["items"][0]["name"] == "Butter Chicken"
        assert await test_db["orders"].count_documents({"user_id": user.id}) == 1

        # Turn 7: New "yes" places Butter Chicken order!
        ev7 = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)]
        )
        assert dict(ev7)["order"]["order"]["items"][0]["name"] == "Butter Chicken"
        assert await test_db["orders"].count_documents({"user_id": user.id}) == 2

        # --- Test "Keep my Butter Chicken" button ---
        await cart_service.add_to_cart(test_db, user, dish_id="DMO1", quantity=1)
        llm_cf1 = FakeLLM([LLMResponse(content="", tool_calls=[LLMToolCall(id="c1", name="add_to_cart", arguments_raw='{"dish_id":"DMO2"}')], model="fake-mo")])
        ev_cf1 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="add egg fried rice", llm_client=llm_cf1, mcp_url=mcp_url)])
        cid_keep = dict(ev_cf1)["done"]["conversation_id"]
        assert dict(ev_cf1)["suggestions"]["items"][1] == "Keep my Butter Chicken"
        ev_keep = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="Keep my Butter Chicken", conversation_id=cid_keep, llm_client=FakeLLM([]), mcp_url=mcp_url)])
        assert dict(ev_keep)["preview"]["items"][0]["name"] == "Butter Chicken"

        # --- Test "Replace Butter Chicken with Egg Fried Rice from Wok Express" button ---
        llm_cf2 = FakeLLM([LLMResponse(content="", tool_calls=[LLMToolCall(id="c2", name="add_to_cart", arguments_raw='{"dish_id":"DMO2"}')], model="fake-mo")])
        ev_cf2 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="add egg fried rice", conversation_id=cid_keep, llm_client=llm_cf2, mcp_url=mcp_url)])
        assert dict(ev_cf2)["suggestions"]["items"][0] == "Replace Butter Chicken with Egg Fried Rice from Wok Express"
        ev_rep = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="Replace Butter Chicken with Egg Fried Rice from Wok Express", conversation_id=cid_keep, llm_client=FakeLLM([]), mcp_url=mcp_url)])
        assert dict(ev_rep)["preview"]["items"][0]["name"] == "Egg Fried Rice"

        # --- Test queued second order unavailable (restaurant closed before first "yes") ---
        await cart_service.clear_cart(test_db, user)
        await cart_service.add_to_cart(test_db, user, dish_id="DMO1", quantity=1)
        llm_cf3 = FakeLLM([LLMResponse(content="", tool_calls=[LLMToolCall(id="c3", name="add_to_cart", arguments_raw='{"dish_id":"DMO2"}')], model="fake-mo")])
        ev_cf3 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="add egg fried rice", llm_client=llm_cf3, mcp_url=mcp_url)])
        cid_closed = dict(ev_cf3)["done"]["conversation_id"]
        _ = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="Order both, one by one", conversation_id=cid_closed, llm_client=FakeLLM([]), mcp_url=mcp_url)])
        # Close Wok Express before confirming Butter Chicken!
        await test_db["restaurants"].update_one({"_id": "RMO2"}, {"$set": {"is_open": False}})
        ev_closed = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=cid_closed, llm_client=FakeLLM([]), mcp_url=mcp_url)])
        assert any(n == "order" for n, _ in ev_closed)
        assert not any(n == "preview" for n, _ in ev_closed)
        reply_closed = dict(ev_closed)["token"]["text"].lower()
        assert "could not add your next order" in reply_closed
        assert "closed" in reply_closed
        assert await test_db["orders"].count_documents({"user_id": user.id}) == 3
    finally:
        await test_db["dishes"].delete_many({"_id": {"$in": ["DMO1", "DMO2"]}})
        await test_db["restaurants"].delete_many({"_id": {"$in": ["RMO1", "RMO2"]}})
