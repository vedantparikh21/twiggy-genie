"""One service: REST API, MCP endpoint and the Genie web app."""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.exc import OperationalError
from starlette.concurrency import run_in_threadpool

from . import accounts, api, auth, chat
from .catalog import catalog
from .db import init_db
from .mcp_server import mcp
from .orders import Refusal

logging.getLogger("httpx2").setLevel(logging.WARNING)  # one line per tool call is noise
MAX_BODY = 64 * 1024
WEB = Path(__file__).resolve().parent.parent / "web"


class SmallBodies:
    """Refuse large requests before they are read into the 512 MB of a free server."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        size = dict(scope["headers"]).get(b"content-length", b"0")
        if not size.isdigit() or int(size) > MAX_BODY:
            return await JSONResponse({"detail": "Request too large."}, 413)(scope, receive, send)
        seen = 0

        async def counted():  # a chunked body announces no length, so count it as it arrives
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            return {"type": "http.disconnect"} if seen > MAX_BODY else message
        await self.app(scope, counted, send)


def create_app() -> FastAPI:
    # DNS-rebinding protection is for unauthenticated local servers; every MCP call
    # here needs a bearer token, and the public host name differs per deployment.
    mcp_app = mcp.streamable_http_app(
        stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        for attempt in range(5):  # a sleeping free database may refuse the first call
            try:
                init_db()
                catalog()
                accounts.make_demo_logins()
                break
            except OperationalError:
                if attempt == 4:
                    raise
                print("Database not ready, trying again", flush=True)
                await asyncio.sleep(3)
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

    app.add_middleware(SmallBodies)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        # Say what is wrong without echoing the input, which may be a password.
        return JSONResponse({"detail": [{k: e[k] for k in ("type", "loc", "msg")} for e in exc.errors()]}, 422)

    @app.exception_handler(ValueError)
    async def bad_value(_: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)[:200]}, 422)

    @app.exception_handler(Refusal)
    async def refused(_: Request, exc: Refusal):
        status = 404 if exc.code in ("UNKNOWN_DISH", "ORDER_NOT_FOUND", "NO_SUCH_GROUP") else 409
        return JSONResponse({"code": exc.code, "message": exc.message, "hint": exc.hint}, status)

    @app.head("/", include_in_schema=False)
    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB / "index.html")

    @app.head("/g/{code}", include_in_schema=False)
    @app.get("/g/{code}", include_in_schema=False)
    def friends_page(code: str):
        return FileResponse(WEB / "group.html", headers={"Referrer-Policy": "no-referrer"})  # the address holds the secret

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    app.mount("/", mcp_app)  # serves /mcp
    return app


app = create_app()
