"""The HTTP API end to end, in-process against Postgres with the oracle model and in-process policy checks."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import Engine

from backend.app.main import create_app
from backend.app.settings import Settings
from backend.datagen.render import render
from backend.tests.helpers import spec

pytestmark = pytest.mark.integration


@pytest.fixture
async def api(clean_db: Engine, tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(_env_file=None, llm_provider="fake", policy_agent_url="", upload_dir=tmp_path,
                        log_json=False, mcp_auth_token="mcp-test-token")  # type: ignore[call-arg]  # fmt: skip
    app = create_app(settings)
    async with (
        LifespanManager(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://api.test", timeout=60
        ) as client,
    ):
        yield client


def sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events, name = [], "message"
    for line in text.splitlines():
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            events.append((name, json.loads(line.split(":", 1)[1].strip())))
    return events


async def login(api: httpx.AsyncClient, user: str) -> dict[str, str]:
    r = await api.post("/auth/login", json={"username": user, "password": "demo"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def test_health_samples_and_request_ids(api: httpx.AsyncClient) -> None:
    r = await api.get("/health", headers={"X-Request-ID": "abc123"})
    assert r.json()["status"] == "ok" and r.headers["x-request-id"] == "abc123"
    assert len(r.headers.get("x-request-id", "")) > 0
    samples = (await api.get("/samples")).json()
    assert {s["id"] for s in samples} == {
        "clean",
        "overbilling",
        "duplicate",
        "bank_change",
        "wrong_gst",
        "injection",
    }
    assert (await api.get("/openapi.json")).status_code == 200


async def test_sample_streams_its_steps_then_the_result(api: httpx.AsyncClient) -> None:
    r = await api.post("/invoices", data={"sample_id": "clean"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = sse(r.text)
    assert events[0][0] == "started"
    steps = [e for name, e in events if name == "step" and e["status"] != "running"]
    assert [s["node"] for s in steps][:3] == ["ingest", "extract", "check_extraction"]
    assert steps[0]["label"] == "Reading the document"
    name, result = events[-1]
    assert name == "result" and result["decision"] == "APPROVE"
    # Samples are never posted, so every visitor's clean sample stays clean.
    assert result["status"] == "approved" and result["posting"]["skipped"]
    again = (await api.post("/invoices", data={"sample_id": "clean"}, params={"stream": "false"})).json()
    assert again["decision"] == "APPROVE"


async def test_upload_hold_inbox_login_and_approval(api: httpx.AsyncClient) -> None:
    s = spec("price_over_tolerance")
    files = {"file": (s.file_name, render(s), "application/pdf")}
    held = (await api.post("/invoices", files=files, params={"stream": "false"})).json()
    run_id = held["run_id"]
    assert held["status"] == "awaiting_approval" and "PRICE_OVER_TOLERANCE" in held["reasons"]

    listed = (await api.get("/invoices", params={"reason": "PRICE_OVER_TOLERANCE"})).json()
    assert [i["run_id"] for i in listed["items"]] == [run_id]
    detail = (await api.get(f"/invoices/{run_id}")).json()
    assert detail["match"]["lines"] and detail["steps"][0]["node"] == "ingest"
    assert [a["event"] for a in detail["audit"]] == ["decision", "awaiting_approval"]
    pdf = await api.get(f"/invoices/{run_id}/file")
    assert pdf.content.startswith(b"%PDF") and pdf.headers["content-security-policy"] == "sandbox"
    assert [i["run_id"] for i in (await api.get("/approvals")).json()] == [run_id]

    body = {"action": "approve", "comment": "price agreed"}
    assert (await api.post(f"/approvals/{run_id}", json=body)).status_code == 401
    forged = {"Authorization": "Bearer e30.forged"}
    assert (await api.post(f"/approvals/{run_id}", json=body, headers=forged)).status_code == 401
    done = await api.post(f"/approvals/{run_id}", json=body, headers=await login(api, "asha"))
    assert done.status_code == 200 and done.json()["status"] == "scheduled"
    again = await api.post(f"/approvals/{run_id}", json=body, headers=await login(api, "ravi"))
    assert again.status_code == 409 and again.json()["error"] == "not_waiting"
    approvals = (await api.get(f"/invoices/{run_id}")).json()["approvals"]
    assert [(a["approver"], a["role"]) for a in approvals] == [("asha", "AP Manager")]


async def test_bad_requests_get_clear_answers(api: httpx.AsyncClient) -> None:
    bad = await api.post("/invoices", files={"file": ("x.pdf", b"MZ not a pdf", "application/pdf")})
    assert bad.status_code == 400 and bad.json()["error"] == "upload_rejected"
    assert (await api.post("/invoices")).status_code == 400
    assert (await api.post("/invoices", data={"sample_id": "nope"})).status_code == 404
    assert (await api.get("/invoices/does-not-exist")).status_code == 404
    wrong = await api.post("/auth/login", json={"username": "asha", "password": "nope"})
    assert wrong.status_code == 401 and "wrong password" in wrong.json()["message"]
    assert (await api.get("/invoices", params={"limit": 1000})).status_code == 422


async def test_dashboard_vendors_evals_and_ask(api: httpx.AsyncClient) -> None:
    for sample in ("clean", "overbilling", "duplicate"):
        await api.post("/invoices", data={"sample_id": sample}, params={"stream": "false"})
    metrics = (await api.get("/dashboard/metrics")).json()
    assert metrics["processed"] == 3 and metrics["approved"] == 1 and metrics["rejected"] == 1
    assert float(metrics["protected_inr"]) > 0 and len(metrics["trend"]) == 30
    assert {r["code"] for r in metrics["top_reasons"]} >= {"QTY_EXCEEDS_RECEIVED", "DUPLICATE_PAID"}
    vendors = (await api.get("/vendors")).json()
    assert len(vendors) >= 10 and sum(v["invoices"] for v in vendors) == 3
    assert (await api.get("/evals/latest")).json()["runs"]

    held = (await api.get("/invoices", params={"decision": "HOLD"})).json()["items"][0]
    answer = (await api.post("/ask", json={"question": f"Why was {held['invoice_number']} held?"})).json()
    assert answer["tool"] == "invoice_status" and answer["links"][0]["run_id"] == held["run_id"]
    vendors_answer = (
        await api.post("/ask", json={"question": "Which vendors had the most issues this month?"})
    ).json()
    assert vendors_answer["tool"] == "vendor_issues" and vendors_answer["rows"]


async def test_mcp_is_mounted_behind_its_token(api: httpx.AsyncClient) -> None:
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    assert (await api.post("/mcp", json=rpc, headers=headers)).status_code == 401
    ok = await api.post("/mcp", json=rpc, headers={**headers, "Authorization": "Bearer mcp-test-token"})
    assert ok.status_code == 200, ok.text
    names = {t["name"] for t in ok.json()["result"]["tools"]}
    assert "get_po" in names and not any(n.startswith(("post", "schedule")) for n in names)


async def test_ping_answers_without_the_database(api: httpx.AsyncClient) -> None:
    r = await api.get("/ping")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_uploads_kept_in_postgres_survive_a_new_app(clean_db: Engine, tmp_path: Path) -> None:
    """With FILE_STORAGE=postgres an upload is served by a fresh process with an empty disk, and the daily reset
    removes it."""
    from backend.db.seed import reset

    def make() -> httpx.AsyncClient:
        settings = Settings(_env_file=None, llm_provider="fake", policy_agent_url="", file_storage="postgres",
                            upload_dir=tmp_path / "unused", log_json=False)  # type: ignore[call-arg]  # fmt: skip
        return create_app(settings)  # type: ignore[return-value]

    s = spec("clean")
    data = render(s)
    first = make()
    async with (
        LifespanManager(first),
        httpx.AsyncClient(  # type: ignore[arg-type]
            transport=httpx.ASGITransport(app=first),
            base_url="http://api.test",
            timeout=60,  # type: ignore[arg-type]
        ) as client,
    ):
        r = await client.post(
            "/invoices?stream=false", files={"file": (s.file_name, data, "application/pdf")}
        )
        run_id = r.json()["run_id"]
    assert not (tmp_path / "unused").exists()

    second = make()
    async with (
        LifespanManager(second),
        httpx.AsyncClient(  # type: ignore[arg-type]
            transport=httpx.ASGITransport(app=second),
            base_url="http://api.test",
            timeout=60,  # type: ignore[arg-type]
        ) as client,
    ):
        r = await client.get(f"/invoices/{run_id}/file")
        assert r.status_code == 200 and r.content == data
        reset(clean_db)
        assert (await client.get(f"/invoices/{run_id}/file")).status_code == 404
