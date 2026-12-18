"""Ingest: read the stored file, its text layer and the deterministic document scan. No model involved."""

from __future__ import annotations

from typing import Any

from backend.agents.common import agent_step
from backend.agents.context import RunContext
from backend.agents.state import InvoiceState
from backend.guardrails.document import load_document, scan_document


@agent_step("ingest", "coordinator")
async def ingest_node(state: InvoiceState, ctx: RunContext) -> dict[str, Any]:
    data = await ctx.files.get(state["file_uri"])
    doc = load_document(data, max_bytes=50 * 1024 * 1024, max_pages=50)
    scan = scan_document(doc, ctx.policy)
    company = await ctx.erp.get_company_profile()
    return {
        "mime_type": doc.mime_type,
        "sha256": doc.sha256,
        "page_count": doc.page_count,
        "text_layer": doc.text_layer,
        "scan": scan.as_dict(),
        "company": company.model_dump(mode="json"),
        "_detail": {
            "pages": doc.page_count,
            "text_layer": doc.has_text_layer,
            "hidden_spans": len(scan.hidden),
            "injection_hits": len(scan.injection_hits),
        },
    }
