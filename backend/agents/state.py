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
    extraction_qa: dict[str, Any]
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
    approval_round: int  # bumped when a re-check fails: approvals from an earlier round no longer count
    last_action: str  # the latest approval action: approve | reject | request_info | (ignored) invalid ...
    recheck: dict[str, Any]
    posting: dict[str, Any]
    status: str
    payment: dict[str, Any] | None
    steps: Annotated[list[dict[str, Any]], operator.add]
    node_visits: Annotated[list[str], operator.add]


# ------------------------------------------------------------------ sub-graph schemas
# A sub-graph reads only its input keys from the coordinator's state, so its list channels (findings, steps,
# node_visits) start empty and it hands back only what it added. With the full state as input, the parent's
# reducers would append the parent's own entries a second time.


class ExtractionInput(TypedDict, total=False):
    run_id: str
    file_uri: str
    mime_type: str
    text_layer: str
    company: dict[str, Any]


class ExtractionState(InvoiceState, total=False):
    suspects: dict[str, str]
    rereads: int
    reread_unchanged: bool


class ExtractionOutput(TypedDict, total=False):
    extracted: dict[str, Any] | None
    extraction_error: str | None
    reread_fields: list[str]
    extraction_qa: dict[str, Any]
    findings: Annotated[list[dict[str, Any]], operator.add]
    steps: Annotated[list[dict[str, Any]], operator.add]
    node_visits: Annotated[list[str], operator.add]


class ReconciliationInput(TypedDict, total=False):
    run_id: str
    extracted: dict[str, Any] | None
    company: dict[str, Any]
    text_layer: str


class ReconciliationOutput(TypedDict, total=False):
    vendor: dict[str, Any] | None
    po: dict[str, Any] | None
    grns: list[dict[str, Any]]
    history: list[dict[str, Any]]
    match: dict[str, Any]
    gst: dict[str, Any]
    findings: Annotated[list[dict[str, Any]], operator.add]
    steps: Annotated[list[dict[str, Any]], operator.add]
    node_visits: Annotated[list[str], operator.add]
