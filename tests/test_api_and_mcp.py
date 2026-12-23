"""The public contract, over real HTTP, using the official MCP client."""
import asyncio
import socket
import threading
import time

import httpx
import httpx2
import pytest
import uvicorn
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from app.main import create_app

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"}


@pytest.fixture(scope="module")
def base_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(), port=port, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join()


def new_token(base_url, **profile):
    body = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500} | profile
    return httpx.post(f"{base_url}/api/eval/token", json=body).raise_for_status().json()["token"]


def test_mcp_rejects_missing_token(base_url):
    assert httpx.post(f"{base_url}/mcp", json={}).status_code == 401


def test_signup_login_and_bad_password(base_url):
    who = {"email": "a@example.com", "password": "correct-horse"}
    assert httpx.post(f"{base_url}/api/signup", json=who | {"profile": {"city": "Bangalore"}}).status_code == 201
    assert httpx.post(f"{base_url}/api/login", json=who).json()["city"] == "Bengaluru"
    assert httpx.post(f"{base_url}/api/login", json=who | {"password": "wrong-password"}).status_code == 401
    assert httpx.get(f"{base_url}/api/cart").status_code == 401


@pytest.mark.parametrize("mode", ["auto", "legacy"])  # new stateless protocol and the older one
def test_full_order_over_mcp(base_url, mode):
    token = new_token(base_url)

    async def run():
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
            async with Client(streamable_http_client(f"{base_url}/mcp", http_client=http), mode=mode) as mcp:
                listed = (await mcp.list_tools()).tools
                assert {t.name for t in listed} == TOOLS and all(t.output_schema for t in listed)

                async def call(name, **args):
                    return await mcp.call_tool(name, args)

                found = await call("search_restaurants", min_spice=3, max_price=300, max_eta_minutes=30)
                dish = found.structured_content["results"][0]["dishes"][0]
                await call("add_to_cart", dish_id=dish["dish_id"])
                assert (await call("place_order", confirmation_id="guess")).is_error
                preview = (await call("preview_order", max_total=300)).structured_content
                placed = await call("place_order", confirmation_id=preview["confirmation_id"])
                order_id = placed.structured_content["order_id"]
                tracked = await call("track_order", order_id=order_id)
                assert tracked.structured_content["status"] == "PLACED"
                cancelled = await call("cancel_order", order_id=order_id)
                assert cancelled.structured_content["status"] == "CANCELLED"
                assert (await call("add_to_cart", dish_id="D0002")).is_error  # chicken, veg user

    asyncio.run(run())
