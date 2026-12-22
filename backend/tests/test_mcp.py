from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx2
import pytest
import pytest_asyncio
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pymongo.asynchronous.database import AsyncDatabase

from app import db as db_module
from app.config import get_settings
from app.main import create_app
from app.models.auth import CreateTokenRequest, SignupRequest
from app.services import auth_service


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _parse_tool_json(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None) is not None and not result.is_error:
        return dict(result.structured_content)
    assert result.content, "Expected non-empty MCP tool content"
    return json.loads(result.content[0].text)


@pytest_asyncio.fixture
async def live_mcp_server(test_db: AsyncDatabase) -> AsyncIterator[str]:
    """Boot the real FastAPI app (with /mcp) on an ephemeral port using the TEST database."""
    settings = get_settings()
    test_db_name = test_db.name
    assert test_db_name != settings.MONGODB_DB_NAME

    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    test_app = create_app()

    # Point app lifespan connect_db at the dedicated test DB, never main DB.
    async def _connect_test_db(uri: str | None = None, db_name: str | None = None):
        return await db_module.connect_db(uri=settings.MONGODB_URI, db_name=test_db_name)

    with patch("app.main.connect_db", side_effect=_connect_test_db):
        config = uvicorn.Config(
            test_app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            lifespan="on",
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve())
        try:
            async with httpx2.AsyncClient(timeout=5.0) as probe:
                for _ in range(60):
                    if server.started:
                        break
                    await asyncio.sleep(0.05)
                assert server.started, "Uvicorn MCP test server failed to start"
                h = await probe.get(f"{base_url}/api/health")
                assert h.status_code == 200
            yield base_url
        finally:
            server.should_exit = True
            await task


async def _eval_token(base_url: str, *, city: str = "Bengaluru", diet: str = "nonveg", allergens=None, budget: int = 500) -> str:
    async with httpx2.AsyncClient(timeout=10.0) as client:
        r = await client.post(
            f"{base_url}/api/eval/token",
            json={"city": city, "diet": diet, "allergens": allergens or [], "budget": budget},
        )
        assert r.status_code == 200
        return str(r.json()["token"])


@pytest.mark.asyncio
async def test_mcp_401_cases_and_no_redirect(
    live_mcp_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_mcp_server}/mcp"

    async with httpx2.AsyncClient(follow_redirects=False, timeout=10.0) as client:
        # Missing bearer token -> 401 (NO 307 redirect!)
        r_missing = await client.post(mcp_url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert r_missing.status_code == 401

        # Invalid bearer token -> 401
        r_bad = await client.post(
            mcp_url,
            headers={"Authorization": "Bearer totally_fake_token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert r_bad.status_code == 401

        # Expired eval token -> 401
        expired_tok = await _eval_token(live_mcp_server)
        past = datetime.now(timezone.utc) - timedelta(seconds=10)
        from app.security import hash_token

        await test_db["tokens"].update_one(
            {"token_hash": hash_token(expired_tok)}, {"$set": {"expires_at": past}}
        )
        r_exp = await client.post(
            mcp_url,
            headers={"Authorization": f"Bearer {expired_tok}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert r_exp.status_code == 401

        # Web session token MUST be rejected at /mcp (only 'mcp' and 'eval' allowed)
        user, raw_session, _ = await auth_service.signup(
            test_db,
            SignupRequest(
                name="WebUser",
                email="web@example.com",
                password="StrongPassword123!",
                city="Bengaluru",
                diet="veg",
                allergens=[],
            ),
        )
        r_sess = await client.post(
            mcp_url,
            headers={"Authorization": f"Bearer {raw_session}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert r_sess.status_code == 401

        # Issuing an 'mcp' kind token for that logged-in web user works at /mcp
        raw_mcp_tok, _ = await auth_service.create_mcp_token(
            test_db, user.id, CreateTokenRequest(label="Genie chat")
        )
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {raw_mcp_tok}"},
            follow_redirects=False,
            timeout=10.0,
        ) as mcp_http:
            async with streamable_http_client(mcp_url, http_client=mcp_http) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    assert len(tools.tools) == 8


@pytest.mark.asyncio
async def test_mcp_tools_schemas_and_descriptions(live_mcp_server: str) -> None:
    mcp_url = f"{live_mcp_server}/mcp"
    tok = await _eval_token(live_mcp_server, city="Bengaluru", diet="nonveg")
    expected_tools = {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }

    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok}"}, timeout=10.0) as hc:
        async with streamable_http_client(mcp_url, http_client=hc) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                by_name = {t.name: t for t in tools_resp.tools}
                assert set(by_name.keys()) == expected_tools

                for name, tool in by_name.items():
                    assert tool.input_schema is not None, f"{name} missing input_schema"
                    assert tool.output_schema is not None, f"{name} missing output_schema"
                    props = tool.input_schema.get("properties", {})
                    for forbidden in ("user_id", "city", "address", "delivery_address"):
                        assert forbidden not in props, f"{name} must not expose {forbidden}"

                # Only truly required input for add_to_cart is dish_id
                assert by_name["add_to_cart"].input_schema.get("required") == ["dish_id"]

                # place_order description explicitly covers preview, yes, and second yes
                po_desc = (by_name["place_order"].description or "").lower()
                assert "preview" in po_desc
                assert "yes" in po_desc
                assert "confirm_high_value" in po_desc
                assert "second" in po_desc

                # search_restaurants defaults to limit=5
                assert by_name["search_restaurants"].input_schema["properties"]["limit"]["default"] == 5


@pytest.mark.asyncio
async def test_mcp_full_flow_errors_strict_types_and_isolation(
    live_mcp_server: str,
    test_db: AsyncDatabase,
) -> None:
    mcp_url = f"{live_mcp_server}/mcp"
    tok_a = await _eval_token(live_mcp_server, city="Bengaluru", diet="nonveg", budget=5000)
    tok_b = await _eval_token(live_mcp_server, city="Bengaluru", diet="nonveg", budget=5000)

    # User A: search default limit=5, get_menu R001 (all safe dishes), add D0001, preview, place, track
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok_a}"}, timeout=15.0) as hc_a:
        async with streamable_http_client(mcp_url, http_client=hc_a) as (read, write):
            async with ClientSession(read, write) as session_a:
                await session_a.initialize()

                # search defaults to user's city, limit=5
                s_res = await session_a.call_tool("search_restaurants", {})
                assert not s_res.is_error
                s_data = _parse_tool_json(s_res)
                assert s_data["city"] == "Bengaluru"
                assert len(s_data["restaurants"]) <= 5
                assert "description" not in json.dumps(s_data)

                # limit > 10 rejected cleanly
                s_bad = await session_a.call_tool("search_restaurants", {"limit": 11})
                assert s_bad.is_error
                assert _parse_tool_json(s_bad)["code"] == "INVALID_INPUT"

                # get_menu R001 returns all 25 safe dishes by default, no description
                menu_res = await session_a.call_tool("get_menu", {"restaurant_id": "R001"})
                assert not menu_res.is_error
                menu_data = _parse_tool_json(menu_res)
                assert len(menu_data["dishes"]) == 25
                assert "description" not in json.dumps(menu_data)

                # Strict type checks: "2", true, "true" must NOT coerce!
                for bad_args in (
                    ("add_to_cart", {"dish_id": "D0001", "quantity": "2"}),
                    ("add_to_cart", {"dish_id": "D0001", "quantity": True}),
                    ("add_to_cart", {"dish_id": "D0001", "max_total": "300"}),
                    ("place_order", {"confirmation_id": "cfm_fake", "confirm_high_value": "true"}),
                ):
                    bad = await session_a.call_tool(bad_args[0], bad_args[1])
                    assert bad.is_error, f"Expected strict type error for {bad_args}"
                    err = _parse_tool_json(bad)
                    assert err["code"] == "INVALID_INPUT"
                    assert "hint" in err and "Traceback" not in err["message"]

                # place_order without valid confirmation_id
                no_cid = await session_a.call_tool("place_order", {"confirmation_id": "cfm_invalid"})
                assert no_cid.is_error
                err_cid = _parse_tool_json(no_cid)
                assert err_cid["code"] == "CONFIRMATION_INVALID"
                assert err_cid["message"] and err_cid["hint"]
                assert "Traceback" not in json.dumps(err_cid)

                # add D0001 (only required arg dish_id!) -> preview -> place -> track
                add_res = await session_a.call_tool("add_to_cart", {"dish_id": "D0001"})
                assert not add_res.is_error
                assert _parse_tool_json(add_res)["items"][0]["dish_id"] == "D0001"

                prev_res = await session_a.call_tool("preview_order", {})
                assert not prev_res.is_error
                cid_a = _parse_tool_json(prev_res)["confirmation_id"]

                # User B cannot see A's cart or use A's confirmation_id!
                async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok_b}"}, timeout=15.0) as hc_b:
                    async with streamable_http_client(mcp_url, http_client=hc_b) as (rb, wb):
                        async with ClientSession(rb, wb) as session_b:
                            await session_b.initialize()
                            b_cart = _parse_tool_json(await session_b.call_tool("view_cart", {}))
                            assert b_cart["is_empty"] is True
                            b_steal = await session_b.call_tool("place_order", {"confirmation_id": cid_a})
                            assert b_steal.is_error
                            assert _parse_tool_json(b_steal)["code"] == "CONFIRMATION_INVALID"

                # User A places and tracks order
                place_res = await session_a.call_tool("place_order", {"confirmation_id": cid_a})
                assert not place_res.is_error
                order_a = _parse_tool_json(place_res)
                order_a_id = order_a["order_id"]

                track_res = await session_a.call_tool("track_order", {"order_id": order_a_id})
                assert not track_res.is_error
                assert _parse_tool_json(track_res)["status"] == "PLACED"

                # User B cannot track or cancel User A's order (NOT_FOUND)
                async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok_b}"}, timeout=15.0) as hc_b:
                    async with streamable_http_client(mcp_url, http_client=hc_b) as (rb, wb):
                        async with ClientSession(rb, wb) as session_b:
                            await session_b.initialize()
                            b_track = await session_b.call_tool("track_order", {"order_id": order_a_id})
                            assert b_track.is_error
                            assert _parse_tool_json(b_track)["code"] == "NOT_FOUND"
                            b_cancel = await session_b.call_tool("cancel_order", {"order_id": order_a_id})
                            assert b_cancel.is_error
                            assert _parse_tool_json(b_cancel)["code"] == "NOT_FOUND"

                # High-value > Rs 2000 over MCP: fails without flag, keeps id, succeeds with true
                await test_db["dishes"].update_one({"_id": "D0001"}, {"$set": {"price": 2100}})
                await session_a.call_tool("add_to_cart", {"dish_id": "D0001"})
                hv_prev = _parse_tool_json(await session_a.call_tool("preview_order", {}))
                hv_cid = hv_prev["confirmation_id"]
                assert hv_prev["requires_high_value_confirmation"] is True

                hv_block = await session_a.call_tool(
                    "place_order", {"confirmation_id": hv_cid, "confirm_high_value": False}
                )
                assert hv_block.is_error
                assert _parse_tool_json(hv_block)["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

                hv_ok = await session_a.call_tool(
                    "place_order", {"confirmation_id": hv_cid, "confirm_high_value": True}
                )
                assert not hv_ok.is_error
                assert _parse_tool_json(hv_ok)["high_value_confirmed"] is True

    # Allergen blocked returns structured code + message + hint
    tok_p = await _eval_token(live_mcp_server, city="Bengaluru", diet="nonveg", allergens=["peanut"])
    await test_db["dishes"].update_one({"_id": "D0001"}, {"$set": {"allergens": ["peanut"]}})
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok_p}"}, timeout=15.0) as hc_p:
        async with streamable_http_client(mcp_url, http_client=hc_p) as (rp, wp):
            async with ClientSession(rp, wp) as session_p:
                await session_p.initialize()
                blocked = await session_p.call_tool("add_to_cart", {"dish_id": "D0001"})
                assert blocked.is_error
                err = _parse_tool_json(blocked)
                assert err["code"] == "ALLERGEN_BLOCKED"
                assert err["message"] and err["hint"]

                # Unexpected crash returns safe INTERNAL_ERROR without traceback/DB details/token
                with patch(
                    "app.mcp_server.server.cart_service.view_cart",
                    new=AsyncMock(side_effect=RuntimeError("mongodb://secret_leak_xyz")),
                ):
                    crash = await session_p.call_tool("view_cart", {})
                    assert crash.is_error
                    c_err = _parse_tool_json(crash)
                    assert c_err["code"] == "INTERNAL_ERROR"
                    assert "secret_leak_xyz" not in json.dumps(c_err)
                    assert "Traceback" not in json.dumps(c_err)
                    assert tok_p not in json.dumps(c_err)
