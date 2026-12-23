"""One service: REST API, MCP endpoint and (next) the Genie web app."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from mcp.server.transport_security import TransportSecuritySettings
from starlette.concurrency import run_in_threadpool

from . import api, auth
from .catalog import catalog
from .db import init_db
from .guard import UnknownAllergen
from .mcp_server import mcp
from .orders import Refusal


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

    @app.exception_handler(UnknownAllergen)
    async def unknown(_: Request, exc: UnknownAllergen):
        return JSONResponse({"code": "UNVERIFIABLE_ALLERGEN", "message": str(exc)}, 422)

    @app.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/docs")  # replaced by the Genie web app

    app.mount("/", mcp_app)  # serves /mcp
    return app


app = create_app()
