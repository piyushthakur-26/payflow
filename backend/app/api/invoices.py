"""Invoices: process (streamed), list, detail, the original file, and the demo samples."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from sse_starlette.sse import EventSourceResponse

from backend.app import queries
from backend.app.api.deps import RunsDep, SvcDep
from backend.app.limits import LIMITER
from backend.app.runs import RunService
from backend.app.samples import load_samples

router = APIRouter(tags=["invoices"])

STEP_LABELS = {
    "ingest": "Reading the document", "extract": "Extracting fields", "check_extraction": "Checking extraction",
    "reread": "Re-reading unclear fields", "resolve": "Finding vendor and PO", "match": "3-way match",
    "gst": "GST checks", "policy": "Policy & fraud (A2A)", "decide": "Decision", "explain": "Explanation",
    "request_approval": "Waiting for approval", "recheck": "Re-check before payment", "schedule": "Scheduling payment",
    "finalize": "Closing", "reopen": "Re-deciding", "approval": "Waiting for a person",
}  # fmt: skip


def result_view(state: dict[str, Any]) -> dict[str, Any]:
    decision = state.get("decision") or {}
    invoice = state.get("extracted") or {}
    return {
        "run_id": state.get("run_id"), "status": state.get("status"), "decision": decision.get("decision"),
        "reasons": decision.get("reason_codes", []), "required_approvers": decision.get("required_approvers", 1),
        "explanation": state.get("explanation"), "invoice_number": invoice.get("invoice_number"),
        "vendor_name": (state.get("vendor") or {}).get("name") or invoice.get("vendor_name"),
        "total": invoice.get("total"), "posting": state.get("posting"),
    }  # fmt: skip


async def _events(runs: RunService, state: dict[str, Any]) -> AsyncIterator[dict[str, str]]:
    yield {"event": "started", "data": json.dumps({"run_id": state["run_id"]})}
    async for event in runs.stream(state):
        if event["type"] == "step":
            payload = {**event, "label": STEP_LABELS.get(event.get("node", ""), event.get("node"))}
            yield {"event": "step", "data": json.dumps(payload, default=str)}
        elif event["type"] == "result":
            yield {"event": "result", "data": json.dumps(result_view(event["state"]), default=str)}


@router.post("/invoices", summary="Process an invoice (upload or sample); streams the agents' steps")
@LIMITER.limit(lambda: _process_limit())
async def process_invoice(
    request: Request,
    runs: RunsDep,
    file: Annotated[UploadFile | None, File(description="PDF, PNG or JPG, at most 5 MB")] = None,
    sample_id: Annotated[str | None, Form(description="Process a demo sample instead of an upload")] = None,
    stream: Annotated[bool, Query(description="Server-sent events (default) or one JSON result")] = True,
) -> Any:
    if (file is None) == (sample_id is None):
        raise HTTPException(400, "Send either a file or a sample_id.")
    if file is not None:
        await runs.check_budget()  # samples: checked in create_sample, unless their answers are recorded
        limit = int(runs.svc.settings.max_upload_mb * 1024 * 1024)
        data = await file.read(limit + 1)
        state = await runs.create(data, file.filename or "invoice", source="upload")
    else:
        state = await runs.create_sample(sample_id or "")
    if not stream:
        return JSONResponse(result_view(await runs.run(state)))
    # ping keeps proxies from closing a quiet connection while a slow model call runs
    return EventSourceResponse(_events(runs, state), ping=10)


def _process_limit() -> str:
    from backend.app.settings import get_settings

    return get_settings().rate_limit_process


@router.get("/invoices", summary="List processed invoices")
async def list_invoices(
    status: str | None = None, decision: str | None = None, vendor: str | None = None, reason: str | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None, since: dt.date | None = None,
    until: dt.date | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:  # fmt: skip
    return await queries.list_invoices(status=status, decision=decision, vendor=vendor, reason=reason, q=q,
                                       since=since, until=until, limit=limit, offset=offset)  # fmt: skip


@router.get(
    "/invoices/{run_id}", summary="One invoice: fields, match table, checks, reasons, timeline, audit"
)
async def get_invoice(run_id: str) -> dict[str, Any]:
    detail = await queries.invoice_detail(run_id)
    if detail is None:
        raise HTTPException(404, "No such invoice.")
    return detail


@router.get("/invoices/{run_id}/file", summary="The original document", response_class=Response)
async def get_file(run_id: str, svc: SvcDep) -> Response:
    found = await queries.file_of(run_id)
    if found is None:
        raise HTTPException(404, "No such invoice.")
    uri, mime, name = found
    try:
        data = await svc.files.get(uri)
    except FileNotFoundError:
        # Uploads are cleared by the daily demo reset and, with local storage, by a container restart.
        raise HTTPException(404, "The original file is no longer stored.") from None
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox",
    })  # fmt: skip


@router.get("/samples", summary="Demo sample invoices")
async def samples() -> list[dict[str, Any]]:
    return [s.model_dump(exclude={"file"}) for s in load_samples().values()]
