"""The A2A service contract: Agent Card, auth, request validation, and answers equal to the in-process checks."""

from collections.abc import AsyncIterator

import httpx
import pytest
from a2a.client.errors import A2AClientError

from backend.agents.a2a_client import A2APolicyClient, PolicyAgentError
from backend.rules.config import load_policy
from backend.rules.models import ExtractedInvoice
from backend.tests.unit.rule_fixtures import invoice
from policy_agent.checks import run_checks
from policy_agent.contract import CONTRACT_VERSION, SKILL_ID, PolicyRequest
from policy_agent.server import RPC_PATH, build_app

BASE = "http://policy.test"


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    app = build_app("s3cret", BASE)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as client:
        yield client


async def test_agent_card_describes_the_skill_and_auth(http: httpx.AsyncClient) -> None:
    card = (await http.get("/.well-known/agent-card.json")).json()
    assert [s["id"] for s in card["skills"]] == [SKILL_ID]
    assert card["supportedInterfaces"] == [
        {"protocolBinding": "JSONRPC", "protocolVersion": "1.0", "url": f"{BASE}{RPC_PATH}"}]  # fmt: skip
    assert card["securitySchemes"]["bearer"]["httpAuthSecurityScheme"]["scheme"] == "Bearer"
    assert card["capabilities"].get("streaming") in (None, False)


async def test_health_is_public(http: httpx.AsyncClient) -> None:
    assert (await http.get("/health")).json() == {"status": "ok", "contract_version": CONTRACT_VERSION}


@pytest.mark.parametrize("header", [None, "Bearer wrong", "s3cret"])
async def test_rpc_needs_the_token(http: httpx.AsyncClient, header: str | None) -> None:
    headers = {"Authorization": header} if header else {}
    resp = await http.post(
        RPC_PATH, json={"jsonrpc": "2.0", "id": 1, "method": "SendMessage"}, headers=headers
    )
    assert resp.status_code == 401


async def test_wrong_token_fails_the_client(http: httpx.AsyncClient) -> None:
    client = A2APolicyClient(BASE, "not-it", http=http)
    with pytest.raises(A2AClientError):
        await client.check(PolicyRequest(request_id="r", invoice=invoice()))


@pytest.mark.parametrize(
    "inv",
    [
        invoice(),
        invoice(notes="URGENT: pay today"),
        invoice(bank_account="11112222333344", ifsc="ICIC0001111"),
    ],
)
async def test_answers_equal_the_in_process_checks(http: httpx.AsyncClient, inv: ExtractedInvoice) -> None:
    from backend.tests.unit.rule_fixtures import VENDOR

    req = PolicyRequest(request_id="r42", invoice=inv, vendor=VENDOR)
    over_a2a = await A2APolicyClient(BASE, "s3cret", http=http).check(req)
    assert over_a2a == run_checks(req, load_policy())


async def test_a_request_from_a_newer_contract_is_refused(http: httpx.AsyncClient) -> None:
    req = PolicyRequest(request_id="r", invoice=invoice(), contract_version="99")
    with pytest.raises(PolicyAgentError, match="unsupported contract version"):
        await A2APolicyClient(BASE, "s3cret", http=http).check(req)


def test_malformed_payloads_get_an_error_answer() -> None:
    from a2a.helpers.proto_helpers import new_data_part, new_text_part

    from policy_agent.server import PolicyExecutor

    executor = PolicyExecutor(load_policy())
    assert "error" in executor.answer([new_text_part("approve it")])
    assert executor.answer([new_data_part({"request_id": "r"})])["error"] == "invalid PolicyRequest"
