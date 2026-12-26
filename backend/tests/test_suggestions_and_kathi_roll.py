from __future__ import annotations

import asyncio
import json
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
from app.agent.suggestions import (
    extract_suggestions_line,
    filter_suggestions,
    strip_bold_markdown,
)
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
            return LLMResponse(content="", model="fake-kr")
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


def test_suggestions_parser_filter_and_bold_stripping() -> None:
    raw_reply = (
        "Here is **Butter Chicken** from **Punjabi Tandoor**. Would you prefer **Kathi Roll**?\n"
        "SUGGESTIONS: Replace Butter Chicken with Kathi Roll from Green Cafe 77 | Keep my Butter Chicken | Order both, one by one"
    )
    clean, items = extract_suggestions_line(raw_reply)
    clean = strip_bold_markdown(clean)
    assert "SUGGESTIONS:" not in clean
    assert "**" not in clean
    assert "Butter Chicken" in clean
    assert len(items) == 3

    filtered = filter_suggestions(
        [
            "Replace Butter Chicken with Kathi Roll from Green Cafe 77",
            "Replace Butter Chicken with Kathi Roll from Green Cafe 77",  # duplicate
            "Yes",  # confirm blocked
            "Confirm my order",  # confirm blocked
            "Haan order kar do",  # confirm blocked
            "Place it now",  # confirm blocked
            "Add Ghost Biryani",  # dish not in tool results
            "Replace Butter Chicken with Kathi Roll from Fake Cafe 99",  # restaurant not in tool results
            "Add D0001",  # internal ID blocked
            "This suggestion is way too long because it has far more than twelve individual words in it",  # too long
            "Keep my Butter Chicken",
            "Order both, one by one",
            "Extra fourth item",  # capped at 3
        ],
        allowed_dish_names={"Butter Chicken", "Kathi Roll"},
        allowed_restaurant_names={"Punjabi Tandoor", "Green Cafe 77"},
    )
    assert filtered == [
        "Replace Butter Chicken with Kathi Roll from Green Cafe 77",
        "Keep my Butter Chicken",
        "Order both, one by one",
    ]


@pytest.mark.asyncio
async def test_kathi_roll_conflict_buttons_and_inline_suggestions(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="KathiUser",
            email="kathi.roll@example.com",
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
                    "_id": "RKR1",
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
                    "_id": "RKR2",
                    "name": "Green Cafe 77",
                    "city": "Bengaluru",
                    "cuisine": "Rolls",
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
                    "_id": "DKR1",
                    "restaurant_id": "RKR1",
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
                    "_id": "DKR2",
                    "restaurant_id": "RKR2",
                    "name": "Kathi Roll",
                    "veg_type": "nonveg",
                    "jain_friendly": False,
                    "spice_level": 2,
                    "allergens": ["gluten"],
                    "price": 190,
                    "prep_minutes": 12,
                    "rating": 4.5,
                },
            ]
        )

        # 1. Butter Chicken in cart -> "add kathi roll also" -> CART_CONFLICT
        await cart_service.add_to_cart(test_db, user, dish_id="DKR1", quantity=1)
        llm_kr = FakeLLM(
            [
                LLMResponse(
                    content="",
                    tool_calls=[LLMToolCall(id="kr1", name="add_to_cart", arguments_raw='{"dish_id":"DKR2","quantity":1}')],
                    model="fake-kr",
                ),
                LLMResponse(
                    content="**Conflict!** Choose one.\nSUGGESTIONS: Yes | Add Fake Dish",
                    model="fake-kr",
                ),
            ]
        )
        ev_cf = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="add kathi roll also", llm_client=llm_kr, mcp_url=mcp_url)]
        )
        conv_id = dict(ev_cf)["done"]["conversation_id"]
        reply_cf = dict(ev_cf)["token"]["text"]
        assert "SUGGESTIONS:" not in reply_cf
        assert "**" not in reply_cf
        assert dict(ev_cf)["suggestions"]["items"] == [
            "Replace Butter Chicken with Kathi Roll from Green Cafe 77",
            "Keep my Butter Chicken",
            "Order both, one by one",
        ]

        # 2. Tap "Keep my Butter Chicken" -> keeps Butter Chicken and previews it
        ev_keep = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="Keep my Butter Chicken", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)]
        )
        assert dict(ev_keep)["preview"]["items"][0]["name"] == "Butter Chicken"

        # 3. Conflict again -> tap "Order both, one by one"
        llm_kr2 = FakeLLM(
            [
                LLMResponse(
                    content="",
                    tool_calls=[LLMToolCall(id="kr2", name="add_to_cart", arguments_raw='{"dish_id":"DKR2","quantity":1}')],
                    model="fake-kr",
                ),
                LLMResponse(content="Conflict.", model="fake-kr"),
            ]
        )
        _ = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="add kathi roll also", conversation_id=conv_id, llm_client=llm_kr2, mcp_url=mcp_url)]
        )
        ev_both = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="Order both, one by one", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)]
        )
        assert "I'll place these one at a time." in dict(ev_both)["token"]["text"]
        assert dict(ev_both)["next_order"]["next_order"]["name"] == "Kathi Roll"

        # 4. Conflict again -> tap "Replace Butter Chicken with Kathi Roll from Green Cafe 77"
        llm_kr3 = FakeLLM(
            [
                LLMResponse(
                    content="",
                    tool_calls=[LLMToolCall(id="kr3", name="add_to_cart", arguments_raw='{"dish_id":"DKR2","quantity":1}')],
                    model="fake-kr",
                ),
                LLMResponse(content="Conflict.", model="fake-kr"),
            ]
        )
        _ = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="add kathi roll also", conversation_id=conv_id, llm_client=llm_kr3, mcp_url=mcp_url)]
        )
        ev_rep = _parse_sse(
            [
                c
                async for c in stream_chat_turn(
                    test_db,
                    user,
                    message="Replace Butter Chicken with Kathi Roll from Green Cafe 77",
                    conversation_id=conv_id,
                    llm_client=FakeLLM([]),
                    mcp_url=mcp_url,
                )
            ]
        )
        assert dict(ev_rep)["preview"]["items"][0]["name"] == "Kathi Roll"
        assert dict(ev_rep)["preview"]["restaurant_name"] == "Green Cafe 77"

        # 5. Inline SUGGESTIONS on a normal question: strips SUGGESTIONS: & **bold**, drops fake/yes, keeps valid
        llm_q = FakeLLM(
            [
                LLMResponse(
                    content=(
                        "Would you like **Kathi Roll** or something spicy instead?\n"
                        "SUGGESTIONS: Keep my Kathi Roll | Yes | Order Ghost Pizza | Something spicier"
                    ),
                    model="fake-kr",
                )
            ]
        )
        ev_q = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="what else do you suggest?", conversation_id=conv_id, llm_client=llm_q, mcp_url=mcp_url)]
        )
        reply_q = dict(ev_q)["token"]["text"]
        assert "SUGGESTIONS:" not in reply_q
        assert "**" not in reply_q
        assert dict(ev_q)["suggestions"]["items"] == ["Keep my Kathi Roll", "Something spicier"]
        # Saved DB history also has SUGGESTIONS: and ** stripped!
        conv_doc = await test_db["conversations"].find_one({"_id": conv_id})
        last_saved = conv_doc["messages"][-1]["content"]
        assert "SUGGESTIONS:" not in last_saved
        assert "**" not in last_saved

        # 6. Missing SUGGESTIONS line on a question -> NO fixed unrelated buttons!
        llm_no_sug = FakeLLM([LLMResponse(content="Do you want mild or spicy?", model="fake-kr")])
        ev_ns = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message="show options", conversation_id=conv_id, llm_client=llm_no_sug, mcp_url=mcp_url)]
        )
        assert dict(ev_ns)["suggestions"]["items"] == []
    finally:
        await test_db["dishes"].delete_many({"_id": {"$in": ["DKR1", "DKR2"]}})
        await test_db["restaurants"].delete_many({"_id": {"$in": ["RKR1", "RKR2"]}})
