"""Starting runs and acting on approvals: the operations behind `POST /invoices` and `POST /approvals/{run_id}`.

The API checks what it can (the run exists, it waits for approval, the approver has not approved this round
already) before resuming, so a person gets a clear error instead of an ignored click. The graph checks again: it
does not rely on the API for the two-approver rule.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from backend.agents.approval import ApprovalAction
from backend.agents.context import RunContext
from backend.agents.coordinator import (
    ACTIVE_STATUSES,
    pending_approval,
    resume_invoice,
    run_config,
    run_invoice,
    stream_invoice,
)
from backend.app.budget import check_daily_budget, record_usage
from backend.app.samples import load_samples, sample_bytes, samples_recorded
from backend.app.storage import FileStorage
from backend.app.wiring import Services
from backend.db import runs as run_db
from backend.guardrails.document import UploadRejected, validate_upload


class RunNotFound(LookupError):
    pass


class NotAwaitingApproval(RuntimeError):
    pass


class SameApprover(RuntimeError):
    pass


class InvalidAction(ValueError):
    pass


class SampleNotFound(LookupError):
    pass


log = logging.getLogger(__name__)
# Runs being processed in the background; kept so the event loop does not garbage-collect them mid-run.
_RUNNING: set[asyncio.Task[None]] = set()


@dataclass(frozen=True)
class StoredUpload:
    uri: str
    sha256: str
    mime_type: str
    file_name: str


async def store_upload(
    files: FileStorage, data: bytes, file_name: str | None, *, max_bytes: int, max_pages: int
) -> StoredUpload:
    """Validate and store an upload. Raises `UploadRejected` with a message safe to show."""
    doc, name = validate_upload(data, file_name, max_bytes=max_bytes, max_pages=max_pages)
    return StoredUpload(await files.put(doc.sha256, doc.mime_type, data), doc.sha256, doc.mime_type, name)


class RunService:
    def __init__(self, svc: Services) -> None:
        self.svc = svc

    async def create(
        self, data: bytes, file_name: str, *, source: str = "upload", sample_id: str | None = None
    ) -> dict[str, Any]:
        """Validate, store and register an upload. Returns the initial graph state; nothing has run yet."""
        s = self.svc.settings
        up = await store_upload(
            self.svc.files,
            data,
            file_name,
            max_bytes=int(s.max_upload_mb * 1024 * 1024),
            max_pages=s.max_pages,
        )
        run_id = str(uuid.uuid4())
        await run_db.create_run(
            run_id, source=source, file_name=up.file_name, file_hash=up.sha256, file_uri=up.uri,
            mime_type=up.mime_type, sample_id=sample_id,
        )  # fmt: skip
        return {"run_id": run_id, "file_uri": up.uri, "file_name": up.file_name, "source": source,
                "mime_type": up.mime_type}  # fmt: skip

    async def create_sample(self, sample_id: str) -> dict[str, Any]:
        sample = load_samples().get(sample_id)
        if sample is None:
            raise SampleNotFound(sample_id)
        # Recorded samples replay free answers, so they keep working after the cap; unrecorded ones call the model.
        if not samples_recorded(self.svc.settings.samples_dir):
            await self.check_budget()
        return await self.create(sample_bytes(sample), sample.file, source="sample", sample_id=sample_id)

    async def check_budget(self) -> None:
        """Raises `DailyBudgetExceeded` (with a message for the user) once today's model spend reaches the cap."""
        await check_daily_budget(self.svc.settings.daily_llm_budget_inr)

    def _context(self, source: str | None, actor: str = "payflow") -> RunContext:
        return self.svc.context(actor, sample=source == "sample")

    async def stream(self, state: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """The run's timeline as it happens, ending with a `result` event.

        The graph runs in its own task: if the client goes away mid-run (closed tab, dropped connection) the
        invoice is still processed to the end and recorded; the client can read the result later.
        """
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        ctx = self._context(state.get("source"))

        async def work() -> None:
            try:
                async for event in stream_invoice(self.svc.graph, state, ctx):
                    await queue.put(event)
            finally:
                await record_usage(state["run_id"], ctx.meter.calls)
                await queue.put(None)

        task = asyncio.create_task(work(), name=f"run-{state['run_id']}")
        _RUNNING.add(task)
        task.add_done_callback(_RUNNING.discard)
        while (event := await queue.get()) is not None:
            yield event

    async def run(self, state: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        async for event in self.stream(state):
            if event["type"] == "result":
                result = event["state"]
        return result

    async def start(self, data: bytes, file_name: str, **kw: Any) -> dict[str, Any]:
        await self.check_budget()
        return await self.run(await self.create(data, file_name, **kw))

    async def recover(self, stale_after_s: float = 120) -> dict[str, int]:
        """On startup: finish runs a restart cut off mid-processing (from their last checkpoint, or from the
        start if they had none) and count the runs waiting for a person. Waiting runs need nothing: they resume
        when someone acts.
        """
        stale = await run_db.stale_processing(stale_after_s)
        for row in stale:
            ctx = self._context(row.source)
            config = run_config(row.run_id, ctx)
            snapshot = await self.svc.graph.aget_state(config)
            try:
                if snapshot.next:
                    await self.svc.graph.ainvoke(None, config, context=ctx)
                    await self.svc.sink.audit(row.run_id, ctx.actor, "recovered", {"from": "checkpoint"})
                else:
                    state = {"run_id": row.run_id, "file_uri": row.file_uri, "file_name": row.file_name,
                             "source": row.source, "mime_type": row.mime_type}  # fmt: skip
                    await run_invoice(self.svc.graph, state, ctx)
                    await self.svc.sink.audit(row.run_id, ctx.actor, "recovered", {"from": "start"})
            except Exception:
                log.exception("recovery failed", extra={"run_id": row.run_id})
        return {"recovered": len(stale), "waiting": await run_db.count_waiting()}

    async def act(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            action = ApprovalAction.model_validate(payload)
        except ValidationError as err:
            raise InvalidAction(str(err.errors()[0]["msg"])) from err
        row = await run_db.get_run(run_id)
        if row is None:
            raise RunNotFound(run_id)
        ctx = self._context(row.source, actor=action.approver)
        waiting = await pending_approval(self.svc.graph, run_id, ctx)
        if row.status not in ACTIVE_STATUSES or waiting is None:
            raise NotAwaitingApproval(f"run {run_id} is {row.status}")
        already = {a.lower() for a in waiting.get("approved_by", [])}
        if action.action == "approve" and action.approver.strip().lower() in already:
            raise SameApprover("a second approval must come from a different person")
        return await resume_invoice(self.svc.graph, run_id, action.model_dump(), ctx)


__all__ = [
    "InvalidAction",
    "NotAwaitingApproval",
    "RunNotFound",
    "RunService",
    "SameApprover",
    "SampleNotFound",
    "UploadRejected",
]
