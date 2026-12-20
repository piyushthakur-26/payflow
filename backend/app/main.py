"""The PayFlow API: FastAPI app, middleware, error handling and the MCP ERP server at /mcp.

uvicorn backend.app.main:app          (or `python -m backend.app`, which reads PORT)
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIASGIMiddleware
from sqlalchemy import text
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.agents.coordinator import ResumeFailed
from backend.app import logs
from backend.app.api import approvals, insights, invoices
from backend.app.auth import AuthError
from backend.app.budget import DailyBudgetExceeded
from backend.app.limits import LIMITER, rate_limited
from backend.app.runs import (
    InvalidAction,
    NotAwaitingApproval,
    RunNotFound,
    RunService,
    SameApprover,
    SampleNotFound,
)
from backend.app.samples import load_samples
from backend.app.settings import Settings, get_settings, require_production_ready
from backend.app.wiring import Services, services
from backend.db.engine import session
from backend.guardrails.document import UploadRejected
from backend.mcp_erp.http import build_http_app
from backend.tracing import get_tracer

log = logging.getLogger("payflow.api")
VERSION = "0.2.0"


class RequestIdMiddleware:
    """X-Request-ID in and out (generated when absent), set for the logs of the whole request. Pure ASGI, so
    streamed responses pass through untouched.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        rid = given if given and len(given) <= 64 and given.replace("-", "").isalnum() else uuid.uuid4().hex
        token = logs.request_id.set(rid)
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Any) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            if scope["path"] not in ("/health", "/ping"):
                # forwarded_for: how many X-Forwarded-For entries arrived (never the addresses). Comparing a plain
                # request with one carrying a made-up entry shows how many the host's proxies add, which is what
                # TRUSTED_PROXY_HOPS must be.
                xff = dict(scope["headers"]).get(b"x-forwarded-for", b"")
                log.info("request", extra={"method": scope["method"], "path": scope["path"], "status": status,
                                           "ms": round((time.perf_counter() - started) * 1000),
                                           "forwarded_for": len([p for p in xff.split(b",") if p.strip()])})  # fmt: skip
            logs.request_id.reset(token)


class McpPathFix:
    """The MCP app is mounted at /mcp; clients use /mcp without the trailing slash, which a mount would redirect."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == "/mcp":
            scope = {**scope, "path": "/mcp/", "raw_path": b"/mcp/"}
        await self.app(scope, receive, send)


def _error(status: int, code: str, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": code, "message": message, **extra}, status_code=status)


def install_error_handlers(app: FastAPI) -> None:
    """Domain errors become clear JSON answers; anything unexpected is a 500 with the request id, no traceback."""
    mapping: list[tuple[type[Exception], int, str]] = [
        (UploadRejected, 400, "upload_rejected"), (InvalidAction, 400, "invalid_action"),
        (AuthError, 401, "unauthorized"), (RunNotFound, 404, "not_found"), (SampleNotFound, 404, "not_found"),
        (NotAwaitingApproval, 409, "not_waiting"), (SameApprover, 409, "same_approver"),
        (DailyBudgetExceeded, 503, "daily_budget_reached"), (ResumeFailed, 503, "resume_failed"),
    ]  # fmt: skip
    for exc_type, status, code in mapping:

        async def handler(
            request: Request, exc: Exception, status: int = status, code: str = code
        ) -> JSONResponse:
            return _error(status, code, str(exc) if status != 404 else "Not found.")

        app.add_exception_handler(exc_type, handler)
    app.add_exception_handler(RateLimitExceeded, rate_limited)

    async def invalid(request: Request, exc: Exception) -> JSONResponse:
        errors = exc.errors() if isinstance(exc, RequestValidationError) else []
        return _error(422, "invalid_request", "The request is not valid.",
                      detail=[{"loc": e.get("loc"), "msg": e.get("msg")} for e in errors][:10])  # fmt: skip

    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", extra={"path": request.url.path})
        return _error(
            500, "internal_error", "Something went wrong on our side.", request_id=logs.request_id.get()
        )

    app.add_exception_handler(RequestValidationError, invalid)
    app.add_exception_handler(Exception, unexpected)


def create_app(settings: Settings | None = None, svc: Services | None = None) -> FastAPI:
    """`svc` lets tests hand in prepared services; otherwise they are built in the lifespan."""
    settings = settings or get_settings()
    require_production_ready(settings, "api")
    logs.configure_logging(settings.log_level, settings.log_json)
    # host 0.0.0.0 switches off the SDK's localhost-only Host check: /mcp is reached through the API's own host
    # name, and the bearer token is what guards it.
    mcp_app = build_http_app(settings.mcp_auth_token, host="0.0.0.0", path="/")  # noqa: S104

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(mcp_app.router.lifespan_context(mcp_app))
            app.state.services = svc or await stack.enter_async_context(services(settings))
            status = await RunService(app.state.services).recover()
            log.info("started", extra={"version": VERSION, **status})
            try:
                yield
            finally:
                get_tracer().flush()

    app = FastAPI(
        title="PayFlow API", version=VERSION, lifespan=lifespan,
        description="Accounts-payable agents for Indian companies: 3-way match, GST and fraud checks, human "
        "approval. Demo with synthetic data; not a certified tax or payment system.",
    )  # fmt: skip
    app.state.limiter = LIMITER
    install_error_handlers(app)
    for router in (invoices.router, approvals.router, insights.router):
        app.include_router(router)

    @app.get("/ping", tags=["meta"], summary="Liveness only: for keep-alive monitors")
    async def ping() -> dict[str, str]:
        # No database query: a monitor calling this every few minutes keeps the container awake but lets a
        # serverless database suspend when nobody is using the app.
        return {"status": "ok"}

    @app.get("/health", tags=["meta"], summary="Liveness and dependencies")
    async def health() -> dict[str, Any]:
        db = "ok"
        try:
            async with session() as s:
                await s.execute(text("SELECT 1"))
        except Exception:
            db = "unavailable"
        return {"status": "ok" if db == "ok" else "degraded", "version": VERSION, "db": db,
                "llm": settings.llm_provider, "tracing": settings.langfuse_enabled,
                "samples": len(load_samples())}  # fmt: skip

    app.mount("/mcp", mcp_app)
    # Order: the outermost middleware is added last.
    app.add_middleware(SlowAPIASGIMiddleware)
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"], expose_headers=["X-Request-ID", "Retry-After"],
    )  # fmt: skip
    app.add_middleware(McpPathFix)
    app.add_middleware(RequestIdMiddleware)
    return app


def __getattr__(name: str) -> Any:
    # `uvicorn backend.app.main:app` builds the app on first access, so importing this module (tests) builds none.
    if name == "app":
        return create_app()
    raise AttributeError(name)
