from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

# Genie's LLM receives ONLY these 7 tools — NEVER place_order (Rule G1).
AGENT_ALLOWED_TOOLS: tuple[str, ...] = (
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "track_order",
    "cancel_order",
)
AGENT_ALLOWED_TOOL_SET: frozenset[str] = frozenset(AGENT_ALLOWED_TOOLS)


def parse_mcp_result(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None) is not None and not result.is_error:
        return dict(result.structured_content)
    if getattr(result, "content", None):
        return json.loads(result.content[0].text)
    return {}


def compact_tool_result(tool_name: str, data: dict[str, Any]) -> str:
    """Trim verbose fields to keep Groq free-tier token usage low."""
    if tool_name == "search_restaurants":
        slim_rests = []
        for r in data.get("restaurants", [])[:5]:
            slim_rests.append(
                {
                    "id": r["restaurant_id"],
                    "name": r["name"],
                    "cuisine": r["cuisine"],
                    "rating": r["rating"],
                    "eta": r.get("eta_minutes_estimate"),
                    "open": r["is_open"],
                    "dishes": [
                        {
                            "id": d["dish_id"],
                            "name": d["name"],
                            "price": d["price"],
                            "veg": d["veg_type"],
                            "jain": d["jain_friendly"],
                            "spice": d["spice_level"],
                            "allergens": d["allergens"],
                            "eta": d.get("eta_minutes"),
                        }
                        for d in r.get("matching_dishes", [])[:4]
                    ],
                }
            )
        return json.dumps({"city": data.get("city"), "restaurants": slim_rests}, separators=(",", ":"))

    if tool_name == "get_menu":
        r = data.get("restaurant", {})
        dishes = [
            {
                "id": d["dish_id"],
                "name": d["name"],
                "price": d["price"],
                "veg": d["veg_type"],
                "jain": d["jain_friendly"],
                "spice": d["spice_level"],
                "allergens": d["allergens"],
                "eta": d.get("eta_minutes"),
            }
            for d in data.get("dishes", [])[:15]
        ]
        return json.dumps(
            {
                "restaurant": {
                    "id": r.get("restaurant_id"),
                    "name": r.get("name"),
                    "open": r.get("is_open"),
                    "status_message": r.get("status_message"),
                },
                "total_safe_dishes": len(data.get("dishes", [])),
                "dishes": dishes,
            },
            separators=(",", ":"),
        )

    return json.dumps(data, separators=(",", ":"), default=str)


def to_openai_tool_schemas(tools: list[Any]) -> list[dict[str, Any]]:
    """Convert MCP tools/list output to Groq/OpenAI tool schemas, excluding place_order."""
    schemas: list[dict[str, Any]] = []
    for tool in tools:
        if tool.name not in AGENT_ALLOWED_TOOL_SET:
            continue
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.input_schema or {"type": "object", "properties": {}},
                },
            }
        )
    return schemas


@asynccontextmanager
async def open_mcp_session(mcp_url: str, mcp_token: str) -> AsyncIterator[ClientSession]:
    """Connect to the remote/local /mcp endpoint over Streamable HTTP with an 'mcp' token."""
    headers = {"Authorization": f"Bearer {mcp_token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=30.0) as http_client:
        async with streamable_http_client(mcp_url, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
