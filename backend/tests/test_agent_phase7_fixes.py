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
from app.agent.constraints import extract_constraints, inject_constraints, wants_to_order
from app.agent.llm_client import LLMResponse, LLMToolCall
from app.agent.loop import stream_chat_turn
from app.config import get_settings
from app.main import create_app
from app.models.auth import SignupRequest
from app.services import auth_service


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
        self.seen_messages: list[list[dict[str, Any]]] = []

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        self.seen_messages.append(list(messages))
        if not self._responses:
            return LLMResponse(content="Done.", model="fake-llm", prompt_tokens=10, completion_tokens=5)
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


def test_extract_spice_eta_and_negations() -> None:
    c1 = extract_constraints("order something spicy under 300 that arrives in 30 minutes")
    assert c1.min_spice == 3
    assert c1.max_eta_minutes == 30
    assert c1.max_total == 300

    c2 = extract_constraints("order lunch within 25 mins, teekha please")
    assert c2.min_spice == 3
    assert c2.max_eta_minutes == 25

    for mild in ("not spicy biryani", "less spicy paneer", "mild curry", "non-spicy dosa", "not too spicy"):
        assert extract_constraints(mild).min_spice is None, f"Should not set min_spice for {mild!r}"

    # Injection overrides weak min_spice=2 or looser max_eta=60
    injected = inject_constraints(
        "search_restaurants",
        {"min_spice": 2, "max_eta": 60},
        {"diet": "veg", "exclude_allergens": ["peanut"], "max_total": 300, "min_spice": 3, "max_eta_minutes": 30},
    )
    assert injected["min_spice"] == 3
    assert injected["max_eta"] == 30
    assert injected["max_price"] == 300
    assert injected["diet"] == "veg"
    assert injected["exclude_allergens"] == ["peanut"]


def test_wants_to_order_vs_browse() -> None:
    assert wants_to_order("order something spicy under 300 in 30 minutes") is True
    assert wants_to_order("get me a light jain lunch") is True
    assert wants_to_order("add D0001") is True
    assert wants_to_order("show spicy veg options under 300") is False
    assert wants_to_order("suggest a dessert under 150") is False
    assert wants_to_order("recommend dinner ideas") is False
    assert wants_to_order("list vegetarian dishes") is False


@pytest.mark.asyncio
async def test_order_intent_auto_adds_previews_and_mentions_alternatives_no_table(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="OrderUser",
            email="ord.p7@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="veg",
            allergens=["peanut"],
            budget=500,
        ),
    )
    # Fake LLM searches with weak min_spice=2 and returns a table instead of calling add_to_cart!
    llm = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="s1",
                        name="search_restaurants",
                        arguments_raw='{"min_spice": 2}',
                    )
                ],
                model="fake-p7",
            ),
            LLMResponse(
                content="| Dish | Price |\n|---|---|\n| Option A | Rs 272 |",
                model="fake-p7",
            ),
        ]
    )
    ev = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="order a fiery veg meal under 300 within 30 minutes, no peanuts",
                llm_client=llm,
                mcp_url=mcp_url,
            )
        ]
    )
    # 1. Code forced min_spice=3 and max_eta=30 on search_restaurants
    search_start = [p for n, p in ev if n == "tool_start" and p["tool"] == "search_restaurants"][0]
    assert search_start["args"]["min_spice"] == 3
    assert search_start["args"]["max_eta"] == 30

    # 2. Code auto-added best safe match + previewed ONCE, never placed an order!
    assert any(n == "cart" for n, _ in ev)
    assert [n for n, _ in ev].count("preview") == 1
    assert not any(n == "order" for n, _ in ev)
    assert await test_db["orders"].count_documents({"user_id": user.id}) == 0

    preview = dict(ev)["preview"]
    assert preview["total"] <= 300
    assert preview["eta_minutes"] <= 30

    # 3. Reply mentions alternatives briefly and contains NO markdown table!
    reply = dict(ev)["token"]["text"]
    assert "|" not in reply
    assert "Reply 'yes' to place this order." in reply


@pytest.mark.asyncio
async def test_browse_intent_does_not_add_anything(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="BrowseUser",
            email="browse.p7@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="veg",
            allergens=["peanut"],
        ),
    )
    llm = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[LLMToolCall(id="s1", name="search_restaurants", arguments_raw="{}")],
                model="fake-p7",
            ),
            LLMResponse(content="Here are a couple of spicy veg options.", model="fake-p7"),
        ]
    )
    ev = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="show spicy veg options under 300 within 30 minutes",
                llm_client=llm,
                mcp_url=mcp_url,
            )
        ]
    )
    assert not any(n == "cart" for n, _ in ev)
    assert not any(n == "preview" for n, _ in ev)
    assert not any(n == "order" for n, _ in ev)
    assert await test_db["carts"].find_one({"user_id": user.id}) is None


@pytest.mark.asyncio
async def test_pre_add_check_blocks_mild_or_slow_dish(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="StrictUser",
            email="strict.p7@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="veg",
            allergens=[],
        ),
    )
    # D0007 is Medu Vada (spice_level=2, prep=20, R001 Bengaluru) -> below min_spice=3!
    llm = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[LLMToolCall(id="a1", name="add_to_cart", arguments_raw='{"dish_id":"D0007"}')],
                model="fake-p7",
            ),
            LLMResponse(content="D0007 wasn't spicy enough; no dish added.", model="fake-p7"),
        ]
    )
    ev = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="order something spicy in 10 minutes",
                llm_client=llm,
                mcp_url=mcp_url,
            )
        ]
    )
    end_a1 = [p for n, p in ev if n == "tool_end" and p["call_id"] == "a1"][0]
    assert end_a1["status"] == "error"
    assert "spice level" in end_a1["summary"].lower()
    assert await test_db["carts"].find_one({"user_id": user.id}) is None

    # D0001 has spice_level=4 (>=3) but ETA > 10 min -> blocked on max_eta_minutes=10!
    llm2 = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[LLMToolCall(id="a2", name="add_to_cart", arguments_raw='{"dish_id":"D0001"}')],
                model="fake-p7",
            ),
            LLMResponse(content="D0001 takes too long; nothing added.", model="fake-p7"),
        ]
    )
    ev2 = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="order something spicy in 10 minutes",
                llm_client=llm2,
                mcp_url=mcp_url,
            )
        ]
    )
    end_a2 = [p for n, p in ev2 if n == "tool_end" and p["call_id"] == "a2"][0]
    assert end_a2["status"] == "error"
    assert "eta" in end_a2["summary"].lower()
    assert await test_db["carts"].find_one({"user_id": user.id}) is None


@pytest.mark.asyncio
async def test_nothing_matches_adds_nothing(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="NoneUser",
            email="none.p7@example.com",
            password="StrongPassword123!",
            city="Pune",
            diet="veg",
            allergens=[],
        ),
    )
    llm = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="s1",
                        name="search_restaurants",
                        arguments_raw='{"query":"paneer biryani"}',
                    )
                ],
                model="fake-p7",
            ),
            LLMResponse(
                content="No paneer biryani is available in Pune right now. Want to try a different veg biryani?",
                model="fake-p7",
            ),
        ]
    )
    ev = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="order paneer biryani",
                llm_client=llm,
                mcp_url=mcp_url,
            )
        ]
    )
    assert not any(n == "cart" for n, _ in ev)
    assert not any(n == "preview" for n, _ in ev)
    assert "paneer biryani" in dict(ev)["token"]["text"].lower()
