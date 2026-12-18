"""Tracing for agent steps, model calls and tool calls, sent to Langfuse when it is configured.

- One trace per run. The trace id is derived from the run id, so a run resumed days later, by another process,
  continues the same trace.
- Agent steps are top-level observations in that trace; model calls (generations), MCP tool calls and the A2A call
  nest under the step that made them.
- The A2A call carries a W3C `traceparent` in the message metadata; the policy agent continues the trace from it, so
  one invoice is one trace across both services.
- Observations carry ids, reason codes, token usage, cost and timings, never the prompt or the document's text:
  uploads in the public demo may be real invoices.

Without Langfuse keys the tracer is a no-op; tests use `MemoryTracer`.
"""

from __future__ import annotations

import contextvars
import hashlib
import logging
import re
import secrets
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

log = logging.getLogger(__name__)

_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")


def trace_id_for(run_id: str) -> str:
    """32 hex chars from the run id; the same derivation as `Langfuse.create_trace_id(seed=...)`."""
    return hashlib.sha256(run_id.encode()).digest()[:16].hex()


@dataclass(frozen=True)
class RemoteParent:
    trace_id: str
    span_id: str

    @property
    def traceparent(self) -> str:
        return f"00-{self.trace_id}-{self.span_id}-01"

    @classmethod
    def parse(cls, header: str | None) -> RemoteParent | None:
        match = _TRACEPARENT.match((header or "").strip().lower())
        return cls(match[1], match[2]) if match else None


class Span(Protocol):
    trace_id: str
    span_id: str

    def update(self, **fields: Any) -> None: ...


class Tracer(Protocol):
    def observe(
        self, name: str, *, as_type: str = "span", run_id: str | None = None, parent: RemoteParent | None = None,
        **fields: Any,
    ) -> Any: ...  # a context manager yielding a Span  # fmt: skip

    def flush(self) -> None: ...


# ---------------------------------------------------------------------------------------------------- no-op


@dataclass
class _NoopSpan:
    trace_id: str = "0" * 32
    span_id: str = "0" * 16

    def update(self, **fields: Any) -> None:
        return None


class NoopTracer:
    @contextmanager
    def observe(
        self, name: str, *, as_type: str = "span", run_id: str | None = None, parent: RemoteParent | None = None,
        **fields: Any,
    ) -> Iterator[_NoopSpan]:  # fmt: skip
        yield _NoopSpan(trace_id_for(run_id) if run_id else parent.trace_id if parent else "0" * 32)

    def flush(self) -> None:
        return None


# ---------------------------------------------------------------------------------------------------- memory


@dataclass
class RecordedSpan:
    name: str
    as_type: str
    trace_id: str
    span_id: str
    parent_id: str | None
    fields: dict[str, Any] = field(default_factory=dict)

    def update(self, **fields: Any) -> None:
        self.fields.update(fields)


_current: contextvars.ContextVar[RecordedSpan | None] = contextvars.ContextVar("memory_span", default=None)


class MemoryTracer:
    """Records observations in memory with the same nesting rules as the Langfuse tracer (tests)."""

    def __init__(self) -> None:
        self.spans: list[RecordedSpan] = []

    @contextmanager
    def observe(
        self, name: str, *, as_type: str = "span", run_id: str | None = None, parent: RemoteParent | None = None,
        **fields: Any,
    ) -> Iterator[RecordedSpan]:  # fmt: skip
        current = _current.get()
        if parent is not None:
            trace_id, parent_id = parent.trace_id, parent.span_id
        elif current is not None:
            trace_id, parent_id = current.trace_id, current.span_id
        else:
            trace_id, parent_id = trace_id_for(run_id) if run_id else secrets.token_hex(16), None
        span = RecordedSpan(name, as_type, trace_id, secrets.token_hex(8), parent_id, dict(fields))
        self.spans.append(span)
        token = _current.set(span)
        try:
            yield span
        finally:
            _current.reset(token)

    def flush(self) -> None:
        return None

    def named(self, prefix: str) -> list[RecordedSpan]:
        return [s for s in self.spans if s.name.startswith(prefix)]


# ---------------------------------------------------------------------------------------------------- Langfuse

_LANGFUSE_FIELDS = {
    "input", "output", "metadata", "level", "status_message", "model", "usage_details", "cost_details",
}  # fmt: skip


@dataclass
class _LangfuseSpan:
    inner: Any

    @property
    def trace_id(self) -> str:
        return str(self.inner.trace_id)

    @property
    def span_id(self) -> str:
        return str(self.inner.id)

    def update(self, **fields: Any) -> None:
        self.inner.update(**{k: v for k, v in fields.items() if k in _LANGFUSE_FIELDS})


class LangfuseTracer:
    def __init__(self, client: Any) -> None:
        self.client = client

    @contextmanager
    def observe(
        self, name: str, *, as_type: str = "span", run_id: str | None = None, parent: RemoteParent | None = None,
        **fields: Any,
    ) -> Iterator[_LangfuseSpan]:  # fmt: skip
        trace_context: dict[str, str] | None = None
        if parent is not None:
            trace_context = {"trace_id": parent.trace_id, "parent_span_id": parent.span_id}
        elif run_id and self.client.get_current_observation_id() is None:
            trace_context = {"trace_id": trace_id_for(run_id)}
        kwargs = {k: v for k, v in fields.items() if k in _LANGFUSE_FIELDS}
        with ExitStack() as stack:
            if trace_context is not None and run_id:
                from langfuse import propagate_attributes

                # Name the trace and group it as a session per run (a resumed run adds to the same session).
                stack.enter_context(
                    propagate_attributes(
                        trace_name="invoice-run", session_id=run_id, metadata={"run_id": run_id}
                    )
                )
            obs = stack.enter_context(
                self.client.start_as_current_observation(
                    name=name, as_type=as_type, trace_context=trace_context, **kwargs
                )
            )
            yield _LangfuseSpan(obs)

    def flush(self) -> None:
        try:
            self.client.flush()
        except Exception:  # tracing must never fail a run
            log.warning("langfuse flush failed", exc_info=True)


# ---------------------------------------------------------------------------------------------------- selection

_tracer: Tracer | None = None


def build_tracer() -> Tracer:
    from backend.app.settings import get_settings

    settings = get_settings()
    if not settings.langfuse_enabled:
        return NoopTracer()
    try:
        from langfuse import Langfuse

        client = Langfuse(
            public_key=settings.langfuse_public_key, secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host, environment=settings.env,
        )  # fmt: skip
        return LangfuseTracer(client)
    except Exception:  # an unreachable or misconfigured Langfuse must not stop the service
        log.warning("langfuse disabled: client could not be created", exc_info=True)
        return NoopTracer()


def get_tracer() -> Tracer:
    global _tracer
    if _tracer is None:
        _tracer = build_tracer()
    return _tracer


def set_tracer(tracer: Tracer | None) -> None:
    """Install a tracer (tests) or reset to the configured one (None)."""
    global _tracer
    _tracer = tracer


@contextmanager
def observe(name: str, *, as_type: str = "span", **kw: Any) -> Iterator[Span]:
    """Open an observation with the current tracer. A tracer failure is logged and the work runs untraced."""
    tracer = get_tracer()
    try:
        cm = tracer.observe(name, as_type=as_type, **kw)
        span = cm.__enter__()
    except Exception:
        log.warning("tracing failed to start an observation", exc_info=True)
        yield _NoopSpan()
        return
    try:
        yield span
    except BaseException as err:
        if not cm.__exit__(type(err), err, err.__traceback__):
            raise
    else:
        cm.__exit__(None, None, None)
