"""Starting runs and acting on approvals: the operations behind `POST /invoices` and `POST /approvals/{run_id}`.

The API checks what it can (the run exists, it waits for approval, the approver has not approved this round
already) before resuming, so a person gets a clear error instead of an ignored click. The graph checks again: it
does not rely on the API for the two-approver rule.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError

from backend.agents.approval import ApprovalAction
from backend.agents.coordinator import ACTIVE_STATUSES, pending_approval, resume_invoice, run_invoice
from backend.app.storage import FileStorage
from backend.app.wiring import Services
from backend.db import runs as run_db
from backend.guardrails.document import UploadRejected, load_document


class RunNotFound(LookupError):
    pass


class NotAwaitingApproval(RuntimeError):
    pass


class SameApprover(RuntimeError):
    pass


class InvalidAction(ValueError):
    pass


async def store_upload(
    files: FileStorage, data: bytes, *, max_bytes: int, max_pages: int
) -> tuple[str, str, str]:
    """Validate and store an upload: (uri, sha256, mime type). Raises `UploadRejected`."""
    doc = load_document(data, max_bytes=max_bytes, max_pages=max_pages)
    return await files.put(doc.sha256, doc.mime_type, data), doc.sha256, doc.mime_type


class RunService:
    def __init__(self, svc: Services) -> None:
        self.svc = svc

    async def create(
        self, data: bytes, file_name: str, *, source: str = "upload", sample_id: str | None = None
    ) -> dict[str, Any]:
        """Validate, store and register an upload. Returns the initial graph state; nothing has run yet."""
        s = self.svc.settings
        uri, sha256, mime = await store_upload(
            self.svc.files, data, max_bytes=int(s.max_upload_mb * 1024 * 1024), max_pages=s.max_pages
        )
        run_id = str(uuid.uuid4())
        await run_db.create_run(
            run_id, source=source, file_name=file_name[:255], file_hash=sha256, file_uri=uri, mime_type=mime,
            sample_id=sample_id,
        )  # fmt: skip
        return {"run_id": run_id, "file_uri": uri, "file_name": file_name[:255], "source": source,
                "mime_type": mime}  # fmt: skip

    async def run(self, state: dict[str, Any]) -> dict[str, Any]:
        return await run_invoice(self.svc.graph, state, self.svc.context())

    async def start(self, data: bytes, file_name: str, **kw: Any) -> dict[str, Any]:
        return await self.run(await self.create(data, file_name, **kw))

    async def act(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            action = ApprovalAction.model_validate(payload)
        except ValidationError as err:
            raise InvalidAction(str(err.errors()[0]["msg"])) from err
        row = await run_db.get_run(run_id)
        if row is None:
            raise RunNotFound(run_id)
        ctx = self.svc.context(actor=action.approver)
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
    "UploadRejected",
]
