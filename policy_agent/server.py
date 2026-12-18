"""The Policy & Fraud agent as an A2A service.

    uvicorn policy_agent.server:app --port 8001

- Agent Card (public): GET /.well-known/agent-card.json
- JSON-RPC endpoint:    POST /a2a/jsonrpc   (header `Authorization: Bearer <A2A_SHARED_TOKEN>`)
- Health:               GET /health

One skill, `check_invoice_policy`: the request is a single data part holding a `PolicyRequest`, the answer a single
data part holding a `PolicyResponse` (or {"error": ...}). Stateless and deterministic: no model, no database. The
service is separate so the fraud rules can be owned, deployed and audited apart from the pipeline that calls them.
"""

from __future__ import annotations

import hmac
import json
import logging
import uuid
from typing import Any

from a2a.helpers.proto_helpers import get_data_parts, new_data_part
from a2a.server.agent_execution.agent_executor import AgentExecutor
from a2a.server.agent_execution.context import RequestContext
from a2a.server.events.event_queue import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import add_a2a_routes_to_fastapi, create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    HTTPAuthSecurityScheme,
    Message,
    Role,
    SecurityRequirement,
    SecurityScheme,
    StringList,
)
from fastapi import FastAPI
from pydantic import ValidationError
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app import logs
from backend.app.logs import configure_logging
from backend.app.settings import get_settings, require_production_ready
from backend.rules.config import PolicyConfig, load_policy
from backend.tracing import RemoteParent, observe
from policy_agent.checks import run_checks
from policy_agent.contract import CONTRACT_VERSION, SKILL_ID, PolicyRequest

log = logging.getLogger(__name__)
RPC_PATH = "/a2a/jsonrpc"
MEDIA_TYPE = "application/json"


def build_agent_card(base_url: str) -> AgentCard:
    return AgentCard(
        name="PayFlow Policy & Fraud Agent",
        description=(
            "Deterministic policy and fraud checks for one supplier invoice: duplicates, bank-detail changes, "
            "amount outliers, split invoices, pressure language, hidden text and prompt injection. Returns "
            "machine-readable findings; it never approves anything."
        ),
        version=f"1.{CONTRACT_VERSION}",
        provider=AgentProvider(organization="PayFlow", url="https://github.com/"),
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=[MEDIA_TYPE],
        default_output_modes=[MEDIA_TYPE],
        skills=[
            AgentSkill(
                id=SKILL_ID,
                name="Check invoice policy",
                description=(
                    "Input: one data part with a PolicyRequest (extracted invoice, vendor master record, approved "
                    "bank accounts, AP history, in-flight invoices, document scan). Output: one data part with a "
                    f"PolicyResponse (contract version {CONTRACT_VERSION}) listing findings with reason codes."
                ),
                tags=["accounts-payable", "fraud", "policy", "india"],
                input_modes=[MEDIA_TYPE],
                output_modes=[MEDIA_TYPE],
            )
        ],
        supported_interfaces=[
            AgentInterface(
                protocol_binding="JSONRPC", protocol_version="1.0", url=f"{base_url.rstrip('/')}{RPC_PATH}"
            )
        ],
        security_schemes={
            "bearer": SecurityScheme(
                http_auth_security_scheme=HTTPAuthSecurityScheme(
                    scheme="Bearer", description="A2A_SHARED_TOKEN"
                )
            )
        },
        security_requirements=[SecurityRequirement(schemes={"bearer": StringList()})],
    )


class PolicyExecutor(AgentExecutor):
    def __init__(self, policy: PolicyConfig) -> None:
        self.policy = policy

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        meta = context.message.metadata if context.message else None
        parent = RemoteParent.parse(str(meta["traceparent"])) if meta and "traceparent" in meta else None
        run_id = str(meta["run_id"]) if meta and "run_id" in meta else None
        logs.run_id.set(run_id)
        with observe(
            "policy_agent.check_invoice_policy", as_type="agent", parent=parent, run_id=run_id
        ) as span:
            payload = self.answer(context.message.parts if context.message else [])
            span.update(
                output={"findings": [f["code"] for f in payload.get("findings", [])]} if "findings" in payload
                else {"error": payload.get("error")},
                metadata={"checks": payload.get("checks_run", []), "run_id": run_id},
                **({"level": "ERROR"} if "error" in payload else {}),
            )  # fmt: skip
        await event_queue.enqueue_event(
            Message(
                message_id=str(uuid.uuid4()),
                role=Role.ROLE_AGENT,
                parts=[new_data_part(payload, media_type=MEDIA_TYPE)],
                context_id=context.context_id or "",
            )
        )

    def answer(self, parts: Any) -> dict[str, Any]:
        data = get_data_parts(parts)
        if len(data) != 1 or not isinstance(data[0], dict):
            return {"error": "expected exactly one data part with a PolicyRequest"}
        try:
            request = PolicyRequest.model_validate(data[0])
        except ValidationError as err:
            return {"error": "invalid PolicyRequest", "detail": json.loads(err.json())[:5]}
        if request.contract_version != CONTRACT_VERSION:
            return {"error": f"unsupported contract version {request.contract_version}"}
        result: dict[str, Any] = run_checks(request, self.policy).model_dump(mode="json")
        return result

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        return None  # every request completes in one step; there is nothing to cancel


class BearerTokenMiddleware:
    """Guards the JSON-RPC endpoint. The Agent Card and /health stay public: discovery needs no secret."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.expected = f"Bearer {token}".encode() if token else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/a2a"):
            given = dict(scope["headers"]).get(b"authorization", b"")
            if self.expected is None or not hmac.compare_digest(given, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})  # fmt: skip
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
        await self.app(scope, receive, send)


def build_app(token: str, base_url: str, policy: PolicyConfig | None = None) -> FastAPI:
    card = build_agent_card(base_url)
    handler = DefaultRequestHandler(
        agent_executor=PolicyExecutor(policy or load_policy()),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    app = FastAPI(title="PayFlow Policy & Fraud Agent", version=card.version)
    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(agent_card=card),
        jsonrpc_routes=create_jsonrpc_routes(request_handler=handler, rpc_url=RPC_PATH),
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "contract_version": CONTRACT_VERSION}

    app.add_middleware(BearerTokenMiddleware, token=token)
    return app


LOCAL_URL = "http://localhost:8001"


def _app() -> FastAPI:
    settings = get_settings()
    require_production_ready(settings, "policy")
    configure_logging(settings.log_level, settings.log_json)
    # POLICY_AGENT_URL is where the coordinator finds this service, and so the URL its agent card advertises.
    return build_app(settings.a2a_shared_token, settings.policy_agent_url or LOCAL_URL)


app = _app()
