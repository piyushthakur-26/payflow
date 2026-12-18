"""The coordinator's A2A client for the Policy & Fraud agent.

Discovery goes through the Agent Card: the client reads it, checks that the agent offers the skill and a JSON-RPC
interface, and only then sends invoices. The answer is validated by the caller (`policy_node`); every failure here
raises, which the caller turns into a HOLD.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.helpers.proto_helpers import get_data_parts, new_data_part
from a2a.types import AgentCard, Message, Role, SendMessageRequest

from backend.tracing import RemoteParent, observe
from policy_agent.contract import SKILL_ID, PolicyRequest, PolicyResponse


class PolicyAgentError(RuntimeError):
    pass


class A2APolicyClient:
    def __init__(
        self, base_url: str, token: str, timeout_s: float = 10.0, http: httpx.AsyncClient | None = None
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.http = http or httpx.AsyncClient(timeout=timeout_s)
        self.http.headers["Authorization"] = f"Bearer {token}"
        self._client: Any = None
        self.card: AgentCard | None = None

    async def _connect(self) -> Any:
        if self._client is None:
            card = await A2ACardResolver(self.http, self.base_url).get_agent_card()
            if not any(s.id == SKILL_ID for s in card.skills):
                raise PolicyAgentError(f"agent card has no '{SKILL_ID}' skill")
            if not any(i.protocol_binding == "JSONRPC" for i in card.supported_interfaces):
                raise PolicyAgentError("agent card offers no JSON-RPC interface")
            config = ClientConfig(
                streaming=False, httpx_client=self.http, supported_protocol_bindings=["JSONRPC"]
            )
            self._client = await create_client(card, client_config=config)
            self.card = card
        return self._client

    async def check(self, request: PolicyRequest) -> PolicyResponse:
        with observe("a2a.check_invoice_policy", as_type="tool", metadata={"agent": self.base_url}) as span:
            response = await self._check(request, RemoteParent(span.trace_id, span.span_id).traceparent)
            span.update(output={"findings": [f.code.value for f in response.findings]})
            return response

    async def _check(self, request: PolicyRequest, traceparent: str) -> PolicyResponse:
        client = await self._connect()
        message = Message(
            message_id=str(uuid.uuid4()),
            role=Role.ROLE_USER,
            parts=[new_data_part(request.model_dump(mode="json"), media_type="application/json")],
        )
        # The policy agent continues this trace from here: one invoice, one trace, across both services.
        message.metadata.update({"traceparent": traceparent, "run_id": request.request_id})
        payloads: list[Any] = []
        async for event in client.send_message(SendMessageRequest(message=message)):
            if event.HasField("message"):
                payloads += get_data_parts(event.message.parts)
            elif event.HasField("task"):
                for artifact in event.task.artifacts:
                    payloads += get_data_parts(artifact.parts)
        if len(payloads) != 1 or not isinstance(payloads[0], dict):
            raise PolicyAgentError(f"expected one data part in the answer, got {len(payloads)}")
        if "error" in payloads[0]:
            raise PolicyAgentError(f"policy agent refused the request: {payloads[0]['error']}")
        return PolicyResponse.model_validate(payloads[0])

    async def aclose(self) -> None:
        await self.http.aclose()
