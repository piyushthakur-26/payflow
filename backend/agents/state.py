"""Graph state. Values are plain JSON (Pydantic models are dumped with mode="json") so every checkpoint can be read
back by any version of the code, and nothing in it depends on in-process objects.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class InvoiceState(TypedDict, total=False):
    run_id: str
    source: str  # upload | sample | eval
    file_uri: str
    file_name: str
    mime_type: str
    sha256: str
    page_count: int
    text_layer: str
    scan: dict[str, Any]
    extracted: dict[str, Any] | None
    extraction_error: str | None
    reread_fields: list[str]
    vendor: dict[str, Any] | None
    company: dict[str, Any]
    po: dict[str, Any] | None
    grns: list[dict[str, Any]]
    history: list[dict[str, Any]]
    bank_master: list[dict[str, Any]]
    in_flight: list[dict[str, Any]]
    match: dict[str, Any]
    gst: dict[str, Any]
    policy: dict[str, Any]
    findings: Annotated[list[dict[str, Any]], operator.add]
    decision: dict[str, Any]
    explanation: str
    approvals: Annotated[list[dict[str, Any]], operator.add]
    status: str
    payment: dict[str, Any] | None
    steps: Annotated[list[dict[str, Any]], operator.add]
    node_visits: Annotated[list[str], operator.add]
