"""One service: REST API, MCP endpoint and the Genie web app."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings
from starlette.concurrency import run_in_threadpool

from . import api, auth, chat
from .catalog import catalog
from .db import init_db
from .mcp_server import mcp
from .orders import Refusal

logging.getLogger("httpx2").setLevel(logging.WARNING)  # one line per tool call is noise
WEB = Path(__file__).resolve().parent.parent / "web"


def create_app() -> FastAPI:
    # DNS-rebinding protection is for unauthenticated local servers; every MCP call
    # here needs a bearer token, and the public host name differs per deployment.
    mcp_app = mcp.streamable_http_app(
        stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        init_db()
        catalog()
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
    app.include_router(api.router)
    app.include_router(chat.router)

    @app.middleware("http")
    async def mcp_requires_token(request: Request, call_next):
        if request.url.path.rstrip("/") == "/mcp":
            user = await run_in_threadpool(auth.user_from_header, request.headers.get("authorization"))
            if user is None:
                return JSONResponse({"error": "missing or invalid bearer token"}, 401,
                                    {"WWW-Authenticate": "Bearer"})
        return await call_next(request)

    @app.exception_handler(Refusal)
    async def refused(_: Request, exc: Refusal):
        status = 404 if exc.code in ("UNKNOWN_DISH", "ORDER_NOT_FOUND") else 409
        return JSONResponse({"code": exc.code, "message": exc.message, "hint": exc.hint}, status)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB / "index.html")

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    app.mount("/", mcp_app)  # serves /mcp
    return app


app = create_app()
