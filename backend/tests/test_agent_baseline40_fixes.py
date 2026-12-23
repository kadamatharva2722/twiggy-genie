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
from app.agent.constraints import (
    extract_constraints,
    inject_constraints,
    strip_generic_query_words,
    wants_to_order,
)
from app.agent.llm_client import LLMResponse, LLMToolCall
from app.agent.loop import stream_chat_turn
from app.config import get_settings
from app.errors import AppError, ErrorCode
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

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        if not self._responses:
            return LLMResponse(content="", model="fake-b40")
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


def test_group_a_order_intent_vs_questions_browsing_and_vague() -> None:
    # Clear food requests with concrete constraints -> order intent
    assert wants_to_order("jain food, gluten free") is True
    assert wants_to_order("a dessert under 150") is True
    assert wants_to_order("a vegetarian dinner without dairy under 350") is True
    assert wants_to_order("get me a light jain lunch") is True
    assert wants_to_order("order something spicy under 300 in 30 minutes") is True

    # Questions, browsing, and vague messages MUST NOT add anything
    for must_not_order in (
        "something nice",
        "what vegetarian dishes are available?",
        "which jain dish is cheapest?",
        "any gluten free snacks",
        "veg options under 350",
        "show spicy veg dishes under 300",
        "suggest a dessert under 150",
        "list jain food",
        "make it two",
        "I want prawn curry",
    ):
        assert wants_to_order(must_not_order) is False, f"Must NOT order: {must_not_order!r}"


def test_group_b_strip_only_generic_words_and_light_max_spice() -> None:
    assert strip_generic_query_words("dinner") is None
    assert strip_generic_query_words("light lunch") is None
    assert strip_generic_query_words("vegetarian food snack") == "vegetarian"
    # NEVER strip real dish names!
    assert strip_generic_query_words("paneer biryani") == "paneer biryani"
    assert strip_generic_query_words("light paneer biryani") == "paneer biryani"

    c_light = extract_constraints("get me a light jain lunch")
    assert c_light.diet == "jain"
    assert c_light.max_spice == 2
    assert c_light.min_spice is None

    injected = inject_constraints(
        "search_restaurants",
        {"query": "light lunch", "max_spice": 5},
        {"diet": "jain", "exclude_allergens": [], "max_total": None, "min_spice": None, "max_spice": 2},
    )
    assert "query" not in injected
    assert injected["max_spice"] == 2
    assert injected["diet"] == "jain"


@pytest.mark.asyncio
async def test_group_a_b_clear_food_request_strips_dinner_and_previews(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="ClearReq",
            email="clear.b40@example.com",
            password="StrongPassword123!",
            city="Delhi",
            diet="veg",
            allergens=["dairy"],
            budget=500,
        ),
    )
    llm = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[LLMToolCall(id="s1", name="search_restaurants", arguments_raw='{"query":"dinner"}')],
                model="fake-b40",
            ),
            # LLM only lists options without calling add_to_cart
            LLMResponse(content="Here are some veg dairy-free options.", model="fake-b40"),
        ]
    )
    ev = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="a vegetarian dinner without dairy under 350",
                llm_client=llm,
                mcp_url=mcp_url,
            )
        ]
    )
    s_args = [p for n, p in ev if n == "tool_start" and p["tool"] == "search_restaurants"][0]["args"]
    assert "query" not in s_args  # generic "dinner" stripped!
    assert any(n == "cart" for n, _ in ev)
    assert [n for n, _ in ev].count("preview") == 1
    assert dict(ev)["preview"]["total"] <= 350
    assert await test_db["orders"].count_documents({"user_id": user.id}) == 0


@pytest.mark.asyncio
async def test_group_a_question_or_browse_adds_nothing(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="AskOnly",
            email="ask.b40@example.com",
            password="StrongPassword123!",
            city="Delhi",
            diet="jain",
            allergens=["gluten"],
        ),
    )
    for msg in ("what jain gluten free options?", "any gluten free jain food", "suggest jain food, gluten free"):
        llm = FakeLLM(
            [
                LLMResponse(
                    content="",
                    tool_calls=[LLMToolCall(id="s1", name="search_restaurants", arguments_raw="{}")],
                    model="fake-b40",
                ),
                LLMResponse(content="Here are options to consider.", model="fake-b40"),
            ]
        )
        ev = _parse_sse(
            [c async for c in stream_chat_turn(test_db, user, message=msg, llm_client=llm, mcp_url=mcp_url)]
        )
        assert not any(n == "cart" for n, _ in ev), f"Should not add on: {msg!r}"
        assert not any(n == "preview" for n, _ in ev), f"Should not preview on: {msg!r}"


@pytest.mark.asyncio
async def test_group_b_does_not_retry_missing_paneer_biryani(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="PuneUser",
            email="pune.b40@example.com",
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
                tool_calls=[LLMToolCall(id="s1", name="search_restaurants", arguments_raw='{"query":"paneer biryani"}')],
                model="fake-b40",
            ),
            # Even if model asks a clarifying question instead of saying not found (Group D!)
            LLMResponse(content="Do you want another dish instead?", model="fake-b40"),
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
    # Query must NOT be stripped or retried without query -> exactly 1 search, 0 cart adds!
    searches = [p for n, p in ev if n == "tool_start" and p["tool"] == "search_restaurants"]
    assert len(searches) == 1
    assert searches[0]["args"]["query"] == "paneer biryani"
    assert not any(n == "cart" for n, _ in ev)
    # Group D: reply honestly states nothing matched!
    assert "couldn't find" in dict(ev)["token"]["text"].lower()


@pytest.mark.asyncio
async def test_group_c_empty_reply_retries_once_and_falls_back_from_tools(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="EmptyRetry",
            email="empty.b40@example.com",
            password="StrongPassword123!",
            city="Hyderabad",
            diet="veg",
            allergens=["tree_nut"],
        ),
    )
    # Case 1: Empty reply once -> retry succeeds!
    llm_retry_ok = FakeLLM(
        [
            LLMResponse(content="", tool_calls=[], model="fake-b40"),
            LLMResponse(content="I couldn't find a safe dessert under Rs 150.", model="fake-b40"),
        ]
    )
    ev1 = _parse_sse(
        [c async for c in stream_chat_turn(test_db, user, message="something nice", llm_client=llm_retry_ok, mcp_url=mcp_url)]
    )
    assert dict(ev1)["done"]["model_calls"] == 2
    assert "couldn't find" in dict(ev1)["token"]["text"].lower()

    # Case 2: Search returned 0 matches, then LLM returns empty TWICE -> factual "couldn't find" (NOT step limit!)
    llm_double_empty = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[LLMToolCall(id="s1", name="search_restaurants", arguments_raw='{"query":"dessert","max_price":150}')],
                model="fake-b40",
            ),
            LLMResponse(content="", tool_calls=[], model="fake-b40"),
            LLMResponse(content="", tool_calls=[], model="fake-b40"),
        ]
    )
    ev2 = _parse_sse(
        [c async for c in stream_chat_turn(test_db, user, message="a dessert under 150", llm_client=llm_double_empty, mcp_url=mcp_url)]
    )
    reply2 = dict(ev2)["token"]["text"]
    assert "step limit" not in reply2.lower()
    assert "couldn't find" in reply2.lower()
    assert not any(n == "cart" for n, _ in ev2)

    # Case 3: Search returned real matches, LLM returns empty TWICE on browse -> lists real options, NOT "nothing matched"!
    llm_double_empty_found = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[LLMToolCall(id="s1", name="search_restaurants", arguments_raw="{}")],
                model="fake-b40",
            ),
            LLMResponse(content="", tool_calls=[], model="fake-b40"),
            LLMResponse(content="", tool_calls=[], model="fake-b40"),
        ]
    )
    ev3 = _parse_sse(
        [c async for c in stream_chat_turn(test_db, user, message="show options", llm_client=llm_double_empty_found, mcp_url=mcp_url)]
    )
    reply3 = dict(ev3)["token"]["text"]
    assert "step limit" not in reply3.lower()
    assert "couldn't find" not in reply3.lower()
    assert "matching safe options" in reply3.lower()


@pytest.mark.asyncio
async def test_eval28_llm_error_after_tool_call_never_ends_empty(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="ErrAfterTool",
            email="err28@example.com",
            password="StrongPassword123!",
            city="Hyderabad",
            diet="veg",
            allergens=["dairy"],
            budget=500,
        ),
    )

    class _RaiseOnStep2LLM:
        def __init__(self, exc: Exception) -> None:
            self._step = 0
            self._exc = exc

        async def complete(
            self,
            *,
            messages: list[dict[str, Any]],
            tools: list[dict[str, Any]],
        ) -> LLMResponse:
            self._step += 1
            if self._step == 1:
                return LLMResponse(
                    content="",
                    tool_calls=[LLMToolCall(id="s1", name="search_restaurants", arguments_raw="{}")],
                    model="fake-28",
                    prompt_tokens=100,
                    completion_tokens=20,
                )
            raise self._exc

    # Case 1: AppError (e.g. Groq 502 / INTERNAL_ERROR) on step 2 after search_restaurants
    ev_app = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="a vegetarian dinner without dairy under 350",
                llm_client=_RaiseOnStep2LLM(
                    AppError(ErrorCode.INTERNAL_ERROR, "The assistant is temporarily unavailable. Please try again.", 502)
                ),
                mcp_url=mcp_url,
            )
        ]
    )
    ev_app_dict = dict(ev_app)
    assert ev_app_dict["error"]["code"] == "INTERNAL_ERROR"
    assert ev_app_dict["token"]["text"].strip() == ev_app_dict["error"]["message"]
    assert ev_app_dict["done"]["model_calls"] == 1
    assert ev_app_dict["done"]["tool_calls"] == 1
    conv_id = ev_app_dict["done"]["conversation_id"]
    conv_doc = await test_db["conversations"].find_one({"_id": conv_id})
    assert conv_doc["messages"][-1]["role"] == "assistant"
    assert conv_doc["messages"][-1]["content"] == ev_app_dict["error"]["message"]

    # Case 2: Unexpected non-AppError exception mid-turn still yields error + non-empty token + done
    ev_unexp = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="a vegetarian dinner without dairy under 350",
                llm_client=_RaiseOnStep2LLM(RuntimeError("boom")),
                mcp_url=mcp_url,
            )
        ]
    )
    ev_unexp_dict = dict(ev_unexp)
    assert ev_unexp_dict["error"]["code"] == "INTERNAL_ERROR"
    assert ev_unexp_dict["token"]["text"].strip() != ""
    assert "boom" not in ev_unexp_dict["token"]["text"].lower()
    assert "done" in ev_unexp_dict


@pytest.mark.asyncio
async def test_eval30_auto_search_when_clear_order_has_zero_tool_calls(
    live_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="JainChennai",
            email="jain30@example.com",
            password="StrongPassword123!",
            city="Chennai",
            diet="jain",
            allergens=["gluten"],
            budget=500,
        ),
    )

    # Model asks about cuisine with 0 tool calls on a clear constraint-bearing request
    llm_ask = FakeLLM(
        [LLMResponse(content="Do you have a particular cuisine or dish in mind?", model="fake-30")]
    )
    ev = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="jain food, gluten free",
                llm_client=llm_ask,
                mcp_url=mcp_url,
            )
        ]
    )
    searches = [p for n, p in ev if n == "tool_start" and p["tool"] == "search_restaurants"]
    assert len(searches) == 1
    assert searches[0]["args"]["diet"] == "jain"
    assert searches[0]["args"]["exclude_allergens"] == ["gluten"]
    assert any(n == "cart" for n, _ in ev)
    assert [n for n, _ in ev].count("preview") == 1
    assert not any(n == "order" for n, _ in ev)
    assert await test_db["orders"].count_documents({"user_id": user.id}) == 0

    # Vague, question, and browse messages with 0 tool calls MUST NOT search or add anything
    for msg in (
        "something nice",
        "what jain food?",
        "suggest jain food, gluten free",
    ):
        llm_noop = FakeLLM([LLMResponse(content="Sure, what would you prefer?", model="fake-30")])
        ev_noop = _parse_sse(
            [
                c
                async for c in stream_chat_turn(
                    test_db,
                    user,
                    message=msg,
                    llm_client=llm_noop,
                    mcp_url=mcp_url,
                )
            ]
        )
        assert not any(n == "tool_start" for n, _ in ev_noop), f"Must not search on: {msg!r}"
        assert not any(n == "cart" for n, _ in ev_noop), f"Must not add on: {msg!r}"
        assert not any(n == "preview" for n, _ in ev_noop), f"Must not preview on: {msg!r}"
