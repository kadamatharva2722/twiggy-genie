"""Smoke-test script for any local or deployed Twiggy Genie MCP server.

Usage:
    python -m scripts.mcp_smoke --url http://127.0.0.1:8000/mcp --token <BEARER_TOKEN>
"""

from __future__ import annotations

import argparse
import asyncio
import json
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def _parse_result(res: Any) -> dict[str, Any]:
    if getattr(res, "structured_content", None) is not None:
        return dict(res.structured_content)
    if getattr(res, "content", None):
        return json.loads(res.content[0].text)
    return {}


async def run_smoke(url: str, token: str) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=30.0) as http_client:
        async with streamable_http_client(url, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                tools_resp = await session.list_tools()
                tool_names = [t.name for t in tools_resp.tools]
                print(f"Tools ({len(tool_names)}): {tool_names}")

                search_res = await session.call_tool("search_restaurants", {"limit": 5})
                if search_res.is_error:
                    raise RuntimeError(f"search_restaurants failed: {search_res.content[0].text}")
                search_data = _parse_result(search_res)
                restaurants = search_data.get("restaurants", [])
                if not restaurants:
                    raise RuntimeError("No matching safe restaurants found for this token's profile.")
                first_dish = restaurants[0]["matching_dishes"][0]
                dish_id = first_dish["dish_id"]
                print(
                    f"Picked {dish_id} ({first_dish['name']}, Rs {first_dish['price']}) "
                    f"from {restaurants[0]['restaurant_id']}"
                )

                add_res = await session.call_tool("add_to_cart", {"dish_id": dish_id})
                if add_res.is_error:
                    raise RuntimeError(f"add_to_cart failed: {add_res.content[0].text}")
                print(f"Added to cart: total=Rs {_parse_result(add_res)['total']}")

                prev_res = await session.call_tool("preview_order", {})
                if prev_res.is_error:
                    raise RuntimeError(f"preview_order failed: {prev_res.content[0].text}")
                prev = _parse_result(prev_res)
                cid = prev["confirmation_id"]
                confirm_hv = bool(prev.get("requires_high_value_confirmation", False))
                print(f"Previewed order: confirmation_id={cid}, total=Rs {prev['total']}")

                place_res = await session.call_tool(
                    "place_order",
                    {"confirmation_id": cid, "confirm_high_value": confirm_hv},
                )
                if place_res.is_error:
                    raise RuntimeError(f"place_order failed: {place_res.content[0].text}")
                order = _parse_result(place_res)
                order_id = order["order_id"]
                print(f"Placed order: order_id={order_id}, status={order['status']}")

                track_res = await session.call_tool("track_order", {"order_id": order_id})
                if track_res.is_error:
                    raise RuntimeError(f"track_order failed: {track_res.content[0].text}")
                tracked = _parse_result(track_res)
                print(f"Tracked order: order_id={order_id}, status={tracked['status']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Smoke-test Twiggy Genie remote MCP server.")
    parser.add_argument("--url", required=True, help="Full MCP URL, e.g. http://127.0.0.1:8000/mcp")
    parser.add_argument("--token", required=True, help="Bearer token ('mcp' or 'eval' kind)")
    args = parser.parse_args()
    asyncio.run(run_smoke(args.url, args.token))


if __name__ == "__main__":
    main()
