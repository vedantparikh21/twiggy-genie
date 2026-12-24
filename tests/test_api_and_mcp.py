"""The public contract, over real HTTP, using the official MCP client."""
import asyncio
import secrets
import socket
import threading
import time

import httpx2 as httpx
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
    who = {"email": f"{secrets.token_hex(6)}@example.com", "password": "correct-horse"}
    assert httpx.post(f"{base_url}/api/signup", json=who | {"profile": {"city": "Bangalore"}}).status_code == 201
    assert httpx.post(f"{base_url}/api/login", json=who).json()["city"] == "Bengaluru"
    assert httpx.post(f"{base_url}/api/login", json=who | {"password": "wrong-password"}).status_code == 401
    assert httpx.get(f"{base_url}/api/cart").status_code == 401


@pytest.mark.parametrize("body", [
    {}, {"diet": "veg", "allergens": None, "city": "Pune", "budget": None}, {"budget": 499.5},
    {"diet": "non-veg", "allergens": ["fish", "Peanuts"], "city": "bangalore"}])
def test_eval_token_is_forgiving(base_url, body):
    assert httpx.post(f"{base_url}/api/eval/token", json=body).json()["token"]


def test_an_assistants_token_cannot_edit_the_profile(base_url):
    headers = {"Authorization": f"Bearer {new_token(base_url)}"}
    attack = {"address": "221B Baker Street", "allergens": []}
    assert httpx.put(f"{base_url}/api/profile", json=attack, headers=headers).status_code == 403
    assert httpx.post(f"{base_url}/api/mcp-token", headers=headers).status_code == 403
    assert httpx.get(f"{base_url}/api/profile", headers=headers).json()["allergens"] == ["peanut"]
    with httpx.Client(base_url=base_url) as person:
        person.post("/api/guest", json={"city": "Pune"}).raise_for_status()
        assert person.put("/api/profile", json={"city": "Pune", "address": "FC Road"}).json()["address"] == "FC Road"


@pytest.mark.parametrize("mode", ["auto", "legacy"])  # new stateless protocol and the older one
def test_full_order_over_mcp(base_url, mode):
    token = new_token(base_url)

    async def run():
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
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


# ---------- found by the adversarial review

def test_a_misspelt_safety_argument_is_an_error(base_url):
    headers = {"Authorization": f"Bearer {new_token(base_url)}"}

    async def run():
        async with httpx.AsyncClient(headers=headers) as http:
            async with Client(streamable_http_client(f"{base_url}/mcp", http_client=http)) as mcp:
                result = await mcp.call_tool("add_to_cart", {"dish_id": "D0001", "allergens": ["peanut"]})
                tools = (await mcp.list_tools()).tools
                return result, tools
    result, tools = asyncio.run(run())
    assert result.is_error and "allergens" in result.content[0].text
    assert all(t.input_schema["additionalProperties"] is False for t in tools)
    assert httpx.post(f"{base_url}/api/cart/items", headers=headers, json={"dish_id": "D0001", "allergens": []}).status_code == 422


def test_an_assistants_token_cannot_drop_a_limit(base_url):
    headers = {"Authorization": f"Bearer {new_token(base_url)}"}
    assert httpx.delete(f"{base_url}/api/contract/max_total", headers=headers).status_code == 403


@pytest.mark.parametrize("body", ['{"budget": 1e400}', '{"budget": NaN}', '{"lat": NaN, "lng": 3}', '{"name": "\\ud800"}',
                                  '{"name": "a\\u0000b"}', '{"allergens": [' + ", ".join(f'"w{i}"' for i in range(21)) + "]}"])
def test_odd_input_is_refused_politely(base_url, body):
    assert httpx.post(f"{base_url}/api/eval/token", content=body).status_code == 422


def test_large_bodies_are_refused_and_passwords_not_echoed(base_url):
    assert httpx.post(f"{base_url}/api/login", content=b"x" * 100_000).status_code == 413
    bad = httpx.post(f"{base_url}/api/login", json={"email": "not-an-email", "password": "my-secret-pw"})
    assert bad.status_code == 422 and "my-secret-pw" not in bad.text


def test_visitors_behind_one_proxy_do_not_share_a_limit(base_url):
    codes = [httpx.post(f"{base_url}/api/guest", json={}, headers={"X-Forwarded-For": f"203.0.113.{i}, 10.0.0.1"}).status_code
             for i in range(22)]
    assert set(codes) == {201}


def test_uptime_monitors_and_link_checkers_get_an_answer(base_url):
    assert [httpx.head(f"{base_url}{path}").status_code for path in ("/", "/api/health")] == [200, 200]


def test_the_docs_page_can_log_in(base_url):
    spec = httpx.get(f"{base_url}/openapi.json").json()
    assert spec["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"
    assert spec["paths"]["/api/cart"]["get"]["security"]
