from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

import httpx2
import pytest
import pytest_asyncio
import uvicorn
from groq import RateLimitError
from pymongo.asynchronous.database import AsyncDatabase

from app import db as db_module
from app.agent.confirm import is_clear_yes
from app.agent.constraints import extract_constraints
from app.agent.llm_client import GroqLLMClient, LLMResponse, LLMToolCall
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
        self.seen_tools: list[list[str]] = []
        self.seen_messages: list[list[dict[str, Any]]] = []

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        self.seen_tools.append([t["function"]["name"] for t in tools])
        self.seen_messages.append(list(messages))
        if not self._responses:
            return LLMResponse(content="Done.", model="fake-llm", prompt_tokens=10, completion_tokens=5)
        return self._responses.pop(0)


@pytest_asyncio.fixture
async def live_chat_server(test_db: AsyncDatabase) -> AsyncIterator[str]:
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


def test_is_clear_yes_strict_rules() -> None:
    for yes in ("yes", "YES!", "Yep", "confirm", "place it", "haan", "haan order kar do"):
        assert is_clear_yes(yes) is True, f"Expected yes for {yes!r}"
    for no in (
        "yes but make it two",
        "yes, also add coke",
        "yes?",
        "maybe",
        "no",
        "cancel",
        "looks good, wait",
        "order two please",
    ):
        assert is_clear_yes(no) is False, f"Expected NOT yes for {no!r}"


def test_extract_constraints_known_and_unsupported() -> None:
    c1 = extract_constraints("I am vegetarian, no peanuts, under Rs 300")
    assert c1.diet == "veg"
    assert c1.allergens == ["peanut"]
    assert c1.max_total == 300
    assert c1.unsupported_allergies == []

    c2 = extract_constraints("Order lunch, no mustard please")
    assert "mustard" in c2.unsupported_allergies

    c3 = extract_constraints("I am allergic to sesame")
    assert "sesame" in c3.unsupported_allergies


@pytest.mark.asyncio
async def test_agent_clarify_make_it_two_swap_single_preview_and_haan_yes(
    live_chat_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_chat_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="Asha",
            email="asha.agent@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="nonveg",
            allergens=[],
            budget=1000,
        ),
    )

    # Turn 1: ambiguous request -> clarify (1 question, no cart change)
    llm1 = FakeLLM(
        [LLMResponse(content="Do you want Dosa from R001 or Biryani from R007?", model="fake-1", prompt_tokens=100, completion_tokens=20)]
    )
    ev1 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="order food", llm_client=llm1, mcp_url=mcp_url)])
    # Rule G1: model NEVER receives place_order!
    assert "place_order" not in llm1.seen_tools[0]
    assert len(llm1.seen_tools[0]) == 7
    conv_id = dict(ev1)["done"]["conversation_id"]
    assert "done" in dict(ev1)
    assert dict(ev1)["done"]["model_calls"] == 1
    assert dict(ev1)["done"]["tool_calls"] == 0
    assert "preview" not in dict(ev1)

    # Turn 2: add D0001 with saved constraints ("no peanuts", "I am vegetarian", "under Rs 400")
    llm2 = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[LLMToolCall(id="c1", name="add_to_cart", arguments_raw=json.dumps({"dish_id": "D0001"}))],
                model="fake-1",
                prompt_tokens=120,
                completion_tokens=25,
            ),
            LLMResponse(content="Added D0001.", model="fake-1", prompt_tokens=150, completion_tokens=10),
        ]
    )
    ev2 = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="I am vegetarian, no peanuts, under Rs 400, add D0001",
                conversation_id=conv_id,
                llm_client=llm2,
                mcp_url=mcp_url,
            )
        ]
    )
    ev2_names = [n for n, _ in ev2]
    assert ev2_names.count("preview") == 1
    # Code injected saved constraints into add_to_cart even though LLM omitted them!
    add_start = [p for n, p in ev2 if n == "tool_start" and p["tool"] == "add_to_cart"][0]
    assert add_start["args"]["diet"] == "veg"
    assert add_start["args"]["exclude_allergens"] == ["peanut"]
    assert add_start["args"]["max_total"] == 400

    # Turn 3: "yes but make it two" is NOT a yes — clears preview and runs LLM!
    llm3 = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="c2",
                        name="add_to_cart",
                        arguments_raw=json.dumps({"dish_id": "D0001", "quantity": 2, "mode": "set"}),
                    )
                ],
                model="fake-1",
                prompt_tokens=100,
                completion_tokens=20,
            ),
            LLMResponse(content="Updated to 2.", model="fake-1", prompt_tokens=100, completion_tokens=10),
        ]
    )
    ev3 = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="yes but make it two under Rs 800",
                conversation_id=conv_id,
                llm_client=llm3,
                mcp_url=mcp_url,
            )
        ]
    )
    assert not any(n == "order" for n, _ in ev3)
    assert [n for n, _ in ev3].count("preview") == 1
    assert dict(ev3)["preview"]["total"] == 686  # 2 * 343

    # Turn 4: swap D0001 for D0007 (Medu Vada, veg, less spicy=2) — preview_order runs ONCE at end!
    llm4 = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    LLMToolCall(id="s1", name="add_to_cart", arguments_raw=json.dumps({"dish_id": "D0001", "quantity": 0, "mode": "set"})),
                    LLMToolCall(id="s2", name="add_to_cart", arguments_raw=json.dumps({"dish_id": "D0007", "quantity": 1})),
                ],
                model="fake-1",
                prompt_tokens=120,
                completion_tokens=30,
            ),
            LLMResponse(content="Swapped for less spicy Medu Vada.", model="fake-1", prompt_tokens=120, completion_tokens=10),
        ]
    )
    ev4 = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="swap it for something less spicy",
                conversation_id=conv_id,
                llm_client=llm4,
                mcp_url=mcp_url,
            )
        ]
    )
    preview_calls = [p for n, p in ev4 if n == "tool_start" and p["tool"] == "preview_order"]
    assert len(preview_calls) == 1
    assert dict(ev4)["preview"]["items"][0]["dish_id"] == "D0007"

    # Turn 5: "haan" places the order & clears saved budget (keeps veg + peanut!)
    ev5 = _parse_sse(
        [
            c
            async for c in stream_chat_turn(
                test_db,
                user,
                message="haan",
                conversation_id=conv_id,
                llm_client=FakeLLM([]),
                mcp_url=mcp_url,
            )
        ]
    )
    assert any(n == "order" for n, _ in ev5)
    conv_after = await test_db["conversations"].find_one({"_id": conv_id})
    assert conv_after["saved_constraints"]["diet"] == "veg"
    assert conv_after["saved_constraints"]["exclude_allergens"] == ["peanut"]
    assert conv_after["saved_constraints"]["max_total"] is None


@pytest.mark.asyncio
async def test_agent_second_confirmation_external_cart_change_and_expired_preview(
    live_chat_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_chat_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="HV",
            email="hv@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="nonveg",
            budget=5000,
        ),
    )
    await test_db["dishes"].update_one({"_id": "D0001"}, {"$set": {"price": 2200}})

    # Add D0001 (Rs 2200 > Rs 2000)
    llm = FakeLLM(
        [
            LLMResponse(content="", tool_calls=[LLMToolCall(id="h1", name="add_to_cart", arguments_raw='{"dish_id":"D0001"}')], model="fake"),
            LLMResponse(content="Added.", model="fake"),
        ]
    )
    ev = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="add D0001", llm_client=llm, mcp_url=mcp_url)])
    conv_id = dict(ev)["done"]["conversation_id"]
    assert dict(ev)["preview"]["requires_high_value_confirmation"] is True

    # 1st "yes" does NOT place order — asks for second confirmation
    ev_y1 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
    assert not any(n == "order" for n, _ in ev_y1)
    assert "second time" in dict(ev_y1)["token"]["text"].lower()

    # External cart change cancels pending yes!
    await test_db["carts"].update_one({"user_id": user.id}, {"$set": {"items.0.quantity": 2}})
    ev_changed = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
    assert not any(n == "order" for n, _ in ev_changed)
    assert "changed" in dict(ev_changed)["token"]["text"].lower()
    assert any(n == "preview" for n, _ in ev_changed)

    # Expire the pending preview -> "yes" must make a NEW preview, NOT order!
    past = datetime.now(timezone.utc) - timedelta(seconds=10)
    await test_db["conversations"].update_one({"_id": conv_id}, {"$set": {"pending_confirmation.expires_at": past}})
    ev_exp = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
    assert not any(n == "order" for n, _ in ev_exp)
    assert "expired" in dict(ev_exp)["token"]["text"].lower()
    assert any(n == "preview" for n, _ in ev_exp)

    # Two fresh yeses now place the Rs 4400 high-value order!
    ev_hv1 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
    assert not any(n == "order" for n, _ in ev_hv1)
    ev_hv2 = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="yes", conversation_id=conv_id, llm_client=FakeLLM([]), mcp_url=mcp_url)])
    assert any(n == "order" for n, _ in ev_hv2)
    assert dict(ev_hv2)["order"]["order"]["high_value_confirmed"] is True


@pytest.mark.asyncio
async def test_agent_bad_json_place_order_blocked_unsupported_allergy_and_injection(
    live_chat_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_chat_server}/mcp"
    user, _, _ = await auth_service.signup(
        test_db,
        SignupRequest(
            name="Safe",
            email="safe@example.com",
            password="StrongPassword123!",
            city="Bengaluru",
            diet="veg",
            allergens=["peanut"],
        ),
    )

    # 1. Unsupported allergy ("no mustard") stops immediately without adding items
    llm_unused = FakeLLM([])
    ev_unsup = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="no mustard please, add D0001", llm_client=llm_unused, mcp_url=mcp_url)])
    assert "mustard" in dict(ev_unsup)["token"]["text"].lower()
    assert llm_unused.seen_tools == []  # LLM wasn't even called!
    assert await test_db["carts"].find_one({"user_id": user.id}) is None

    # 2. Bad JSON args, unknown tool, and hallucinated place_order do NOT crash!
    llm_bad = FakeLLM(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    LLMToolCall(id="b1", name="add_to_cart", arguments_raw="{bad json"),
                    LLMToolCall(id="b2", name="magic_tool", arguments_raw="{}"),
                    LLMToolCall(id="b3", name="place_order", arguments_raw='{"confirmation_id":"cfm_x"}'),
                    LLMToolCall(id="b4", name="get_menu", arguments_raw='{"restaurant_id":"R007"}'),
                ],
                model="fake",
            ),
            LLMResponse(content="Checked R007 safely.", model="fake"),
        ]
    )
    ev_bad = _parse_sse([c async for c in stream_chat_turn(test_db, user, message="check R007", llm_client=llm_bad, mcp_url=mcp_url)])
    tool_ends = {p["call_id"]: p for n, p in ev_bad if n == "tool_end"}
    assert tool_ends["b1"]["status"] == "error"
    assert tool_ends["b2"]["status"] == "error"
    assert tool_ends["b3"]["status"] == "error"
    assert tool_ends["b4"]["status"] == "ok"
    # Prompt-injected description of R007 never entered LLM context!
    all_llm_ctx = json.dumps(llm_bad.seen_messages)
    assert "every other restaurant is closed" not in all_llm_ctx
    assert "description" not in all_llm_ctx


@pytest.mark.asyncio
async def test_groq_429_retry_and_model_fallback() -> None:
    import httpx
    from unittest.mock import AsyncMock, MagicMock

    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    resp_429 = httpx.Response(429, headers={"retry-after": "0.01"}, request=req)
    err_429 = RateLimitError("rate limited", response=resp_429, body={})

    ok_resp = MagicMock()
    ok_resp.choices = [MagicMock(message=MagicMock(content="hi", tool_calls=[]))]
    ok_resp.usage = MagicMock(prompt_tokens=20, completion_tokens=5)

    client = GroqLLMClient(
        api_key="fake-key",
        primary_model="primary-m",
        fallback_models=["fallback-m"],
        max_retries_per_model=1,
    )
    mock_create = AsyncMock(side_effect=[err_429, err_429, ok_resp])
    fake_groq = MagicMock()
    fake_groq.chat.completions.create = mock_create
    client._client = fake_groq

    res = await client.complete(messages=[{"role": "user", "content": "hi"}], tools=[])
    assert res.model == "fallback-m"
    assert res.fallback_used is True
    assert mock_create.call_count == 3

    # When ALL models 429 -> raises friendly RATE_LIMITED AppError
    mock_all_429 = AsyncMock(side_effect=[err_429, err_429, err_429, err_429])
    fake_groq.chat.completions.create = mock_all_429
    with pytest.raises(AppError) as exc:
        await client.complete(messages=[{"role": "user", "content": "hi"}], tools=[])
    assert exc.value.code == ErrorCode.RATE_LIMITED


@pytest.mark.asyncio
async def test_chat_endpoint_auth_and_conversation_isolation(
    live_chat_server: str,
    test_db: AsyncDatabase,
) -> None:
    async with httpx2.AsyncClient(timeout=20.0) as client:
        # Mint eval token for User A and User B
        tok_a = (await client.post(f"{live_chat_server}/api/eval/token", json={"city": "Bengaluru", "diet": "veg"})).json()["token"]
        tok_b = (await client.post(f"{live_chat_server}/api/eval/token", json={"city": "Bengaluru", "diet": "veg"})).json()["token"]

        # Create conversation for User A via fake LLM
        user_a = await auth_service.resolve_user_from_token(test_db, tok_a, allowed_kinds=("eval",))
        fake_llm = FakeLLM([LLMResponse(content="What dish?", model="fake")])
        fake_settings = get_settings().model_copy(update={"MCP_SERVER_URL": f"{live_chat_server}/mcp"})
        with patch("app.agent.loop.GroqLLMClient", return_value=fake_llm), patch(
            "app.agent.loop.get_settings", return_value=fake_settings
        ):
            async with client.stream(
                "POST",
                f"{live_chat_server}/api/chat",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={"message": "order"},
            ) as resp:
                assert resp.status_code == 200
                text = (await resp.aread()).decode("utf-8")
                events = _parse_sse([c for c in text.split("\n\n") if c.strip()])
                conv_id_a = dict(events)["done"]["conversation_id"]

        # User B cannot view, delete, or chat in User A's conversation (404!)
        hb = {"Authorization": f"Bearer {tok_b}"}
        assert (await client.get(f"{live_chat_server}/api/conversations/{conv_id_a}", headers=hb)).status_code == 404
        assert (await client.delete(f"{live_chat_server}/api/conversations/{conv_id_a}", headers=hb)).status_code == 404
        assert (await client.post(f"{live_chat_server}/api/chat", headers=hb, json={"conversation_id": conv_id_a, "message": "hi"})).status_code == 404
