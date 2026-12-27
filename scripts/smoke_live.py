"""End-to-end check of a running Twiggy Genie (local or deployed).

Usage:  python scripts/smoke_live.py https://your-domain.vercel.app [City]
Creates one throwaway evaluator user. Places no order.
"""

from __future__ import annotations

import asyncio
import sys

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main(base: str, city: str) -> None:
    base = base.rstrip("/")
    async with httpx2.AsyncClient(timeout=30) as web:
        health = await web.get(f"{base}/health")
        print("health           ", health.status_code, health.text)
        profile = {"diet": "veg", "allergens": ["peanut"], "city": city, "budget": 500}
        created = await web.post(f"{base}/api/eval/token", json=profile)
        print("eval token       ", created.status_code)
        created.raise_for_status()
        token = created.json()["token"]

        anonymous = await web.post(f"{base}/mcp", json={})
        print("/mcp no token    ", anonymous.status_code, "(expect 401)")

    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=30) as http,
        streamable_http_client(f"{base}/mcp", http_client=http) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = [tool.name for tool in (await session.list_tools()).tools]
        print(f"tools ({len(tools)}/8)      ", ", ".join(tools))

        async def call(name: str, arguments: dict) -> dict:
            result = await session.call_tool(name, arguments)
            data = result.structured_content or {}
            note = data.get("message") or ("ERROR" if result.is_error else "ok")
            print(f"{name:<17}", note[:90])
            return data

        found = await call("search_restaurants", {})
        named = await call("search_restaurants", {"dish_name": "dosa"})
        open_hits = [r for r in named.get("restaurants", []) if r["is_open"]]
        if not found.get("restaurants") or not open_hits:
            print("No open restaurant with dosa here; try another city.")
            return
        restaurant = open_hits[0]
        dish_id = restaurant["matching_dishes"][0]["dish_id"]
        await call("get_menu", {"restaurant_id": restaurant["restaurant_id"]})
        await call("add_to_cart", {"dish_id": dish_id, "quantity": 2})
        cart = await call("view_cart", {})
        total = (cart.get("cart") or {}).get("total")
        print("cart total       ", total)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "Chennai"))
