from __future__ import annotations

import asyncio
import json
import pathlib
import re
import socket
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import patch

import httpx2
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
            return LLMResponse(content="", model="fake-q")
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


def test_queue_ui_numbered_scrollable_cards_and_no_unexplained_cart() -> None:
    root = pathlib.Path(__file__).resolve().parents[2]
    cart_src = (root / "frontend/src/components/CartPanel.jsx").read_text(encoding="utf-8")
    chat_src = (root / "frontend/src/pages/ChatPage.jsx").read_text(encoding="utf-8")

    # Numbered Active / Waiting cards, Remove buttons, vertical scroll (~2 cards visible)
    assert "1 · Active" in cart_src
    assert "{cardNumber} · Waiting" in cart_src
    assert "max-h-[420px]" in cart_src
    assert "overflow-y-auto" in cart_src
    assert "onRemoveActiveCart" in cart_src
    assert "onRemoveQueued" in cart_src
    assert re.search(r">\s*\{item\.dish_id\}\s*<", cart_src) is None

    # Promoted preview stays active (order handler must exclude assistantMsgId)
    assert "m.id !== assistantMsgId && m.preview && m.previewStatus === 'active'" in chat_src
    # Saved preview restored on conversation load
    assert "const prev = m.preview || null;" in chat_src
    # New order / delete warns when active cart or queue exists
    assert "Clear cart &amp; queue" in chat_src
    assert "Keep cart, clear queue" in chat_src


@pytest.mark.asyncio
async def test_order_queue_three_max_fourth_refused_remove_cancel_and_second_preview_card(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="QueueUser",
            email="queue.user@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="nonveg",
            allergens=[],
            budget=3000,
        ),
    )
    other_user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="OtherQueue",
            email="other.queue@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="nonveg",
            allergens=[],
            budget=3000,
        ),
    )

    try:
        await test_db["restaurants"].insert_many(
            [
                {"_id": "RQ1", "name": "Rest One", "city": "Bengaluru", "cuisine": "Indian", "description": "x", "lat": 12.97, "lng": 77.59, "rating": 4.5, "open_hours": "00:00-23:59", "is_open": True, "price_band": 2},
                {"_id": "RQ2", "name": "Rest Two", "city": "Bengaluru", "cuisine": "Chinese", "description": "x", "lat": 12.97, "lng": 77.59, "rating": 4.4, "open_hours": "00:00-23:59", "is_open": True, "price_band": 2},
                {"_id": "RQ3", "name": "Rest Three", "city": "Bengaluru", "cuisine": "Rolls", "description": "x", "lat": 12.97, "lng": 77.59, "rating": 4.3, "open_hours": "00:00-23:59", "is_open": True, "price_band": 2},
                {"_id": "RQ4", "name": "Rest Four", "city": "Bengaluru", "cuisine": "Bakery", "description": "x", "lat": 12.97, "lng": 77.59, "rating": 4.2, "open_hours": "00:00-23:59", "is_open": True, "price_band": 2},
            ]
        )
        await test_db["dishes"].insert_many(
            [
                {"_id": "DQ1", "restaurant_id": "RQ1", "name": "Dish One", "veg_type": "veg", "jain_friendly": True, "spice_level": 2, "allergens": [], "price": 200, "prep_minutes": 10, "rating": 4.5},
                {"_id": "DQ2A", "restaurant_id": "RQ2", "name": "Dish Two A", "veg_type": "veg", "jain_friendly": True, "spice_level": 2, "allergens": [], "price": 180, "prep_minutes": 10, "rating": 4.4},
                {"_id": "DQ2B", "restaurant_id": "RQ2", "name": "Dish Two B", "veg_type": "veg", "jain_friendly": True, "spice_level": 1, "allergens": [], "price": 120, "prep_minutes": 10, "rating": 4.4},
                {"_id": "DQ3", "restaurant_id": "RQ3", "name": "Dish Three", "veg_type": "veg", "jain_friendly": True, "spice_level": 2, "allergens": [], "price": 150, "prep_minutes": 10, "rating": 4.3},
                {"_id": "DQ4", "restaurant_id": "RQ4", "name": "Dish Four", "veg_type": "veg", "jain_friendly": True, "spice_level": 1, "allergens": [], "price": 100, "prep_minutes": 10, "rating": 4.2},
            ]
        )

        # 1. Active cart = Rest One (DQ1)
        await cart_service.add_to_cart(test_db, user, dish_id="DQ1", quantity=1)

        # 2. Queue Rest Two (DQ2A) -> 1 active + 1 waiting
        llm_2a = FakeLLM([LLMResponse(content="", tool_calls=[LLMToolCall(id="q2a", name="add_to_cart", arguments_raw='{"dish_id":"DQ2A"}')], model="fake-q")])
        ev_2a = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="add dish two a", llm_client=llm_2a, mcp_url=mcp_url)])
        conv_id = dict(ev_2a)["done"]["conversation_id"]
        ev_b2 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="Order both, one by one", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
        assert len(dict(ev_b2)["order_queue"]["order_queue"]) == 1

        # 2b. Add ANOTHER dish (DQ2B) from already-waiting Rest Two -> merges into slot #2 (does NOT consume slot #3!)
        llm_2b = FakeLLM([LLMResponse(content="", tool_calls=[LLMToolCall(id="q2b", name="add_to_cart", arguments_raw='{"dish_id":"DQ2B"}')], model="fake-q")])
        ev_2b = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="also add dish two b", conversation_id=conv_id, llm_client=llm_2b, mcp_url=mcp_url)])
        q_after_merge = dict(ev_2b)["order_queue"]["order_queue"]
        assert len(q_after_merge) == 1
        assert {it["dish_id"] for it in q_after_merge[0]["items"]} == {"DQ2A", "DQ2B"}

        # 3. Queue Rest Three (DQ3) -> 1 active + 2 waiting (FULL = 3 restaurants total)
        llm_3 = FakeLLM([LLMResponse(content="", tool_calls=[LLMToolCall(id="q3", name="add_to_cart", arguments_raw='{"dish_id":"DQ3"}')], model="fake-q")])
        _ = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="add dish three", conversation_id=conv_id, llm_client=llm_3, mcp_url=mcp_url)])
        ev_b3 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="Order both, one by one", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
        assert len(dict(ev_b3)["order_queue"]["order_queue"]) == 2

        # 4. Attempt 4th restaurant (Rest Four / DQ4) -> REFUSED, cart and queue unchanged!
        llm_4 = FakeLLM([LLMResponse(content="", tool_calls=[LLMToolCall(id="q4", name="add_to_cart", arguments_raw='{"dish_id":"DQ4"}')], model="fake-q")])
        ev_4 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="add dish four", conversation_id=conv_id, llm_client=llm_4, mcp_url=mcp_url)])
        reply_4 = dict(ev_4)["token"]["text"].lower()
        assert "at most 3 restaurants" in reply_4
        conv_mid = await test_db["conversations"].find_one({"_id": conv_id})
        assert len(conv_mid["order_queue"]) == 2
        assert (await cart_service.view_cart(test_db, user)).restaurant_id == "RQ1"

        # 5. Cancel on preview ("no") must NOT lose waiting orders!
        ev_no = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="no", conversation_id=conv_id, llm_client=FakeLLM([LLMResponse(content="Cancelled preview.", model="fake-q")]), mcp_url=mcp_url)])
        assert not any(n == "order" for n, _ in ev_no)
        conv_after_no = await test_db["conversations"].find_one({"_id": conv_id})
        assert len(conv_after_no["order_queue"]) == 2

        # 6. Remove a waiting restaurant via REST endpoint (and check cross-user returns 404!)
        _, tok_user, _ = await auth_service.login(
            test_db,
            type("Req", (), {"email": "queue.user@example.com", "password": "StrongPassword123!"})(),
        )
        _, tok_other, _ = await auth_service.login(
            test_db,
            type("Req", (), {"email": "other.queue@example.com", "password": "StrongPassword123!"})(),
        )
        async with httpx2.AsyncClient(base_url=live_server, timeout=20.0) as client:
            cross_del = await client.delete(
                f"/api/conversations/{conv_id}/queue/RQ3",
                cookies={"twiggy_session": tok_other},
            )
            assert cross_del.status_code == 404
            ok_del = await client.delete(
                f"/api/conversations/{conv_id}/queue/RQ3",
                cookies={"twiggy_session": tok_user},
            )
            assert ok_del.status_code == 200
            assert len(ok_del.json()["order_queue"]) == 1
            assert ok_del.json()["order_queue"][0]["restaurant_id"] == "RQ2"

        # 7. Preview Order 1, then "yes" -> places Order 1 ONLY, promotes Rest Two (both dishes!),
        #    emits preview CARD SSE event AND persists preview on assistant message (never auto-places!)
        _ = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="preview my order", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
        ev_yes1 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
        assert dict(ev_yes1)["order"]["order"]["restaurant_id"] == "RQ1"
        assert dict(ev_yes1)["order_queue"]["order_queue"] == []
        preview2 = dict(ev_yes1)["preview"]
        assert preview2["restaurant_id"] == "RQ2"
        assert {it["dish_id"] for it in preview2["items"]} == {"DQ2A", "DQ2B"}
        assert await test_db["orders"].count_documents({"user_id": user.id}) == 1
        # Persisted on assistant message so reload/reopen restores the PreviewCard!
        conv_after_y1 = await test_db["conversations"].find_one({"_id": conv_id})
        assert conv_after_y1["messages"][-1]["preview"]["confirmation_id"] == preview2["confirmation_id"]
    finally:
        await test_db["dishes"].delete_many({"_id": {"$in": ["DQ1", "DQ2A", "DQ2B", "DQ3", "DQ4"]}})
        await test_db["restaurants"].delete_many({"_id": {"$in": ["RQ1", "RQ2", "RQ3", "RQ4"]}})
