"""The provider-neutral LLM interface.

Every model call goes through `LLMProvider.complete`. Providers (Gemini, Groq, Fake) only translate a `RenderedPrompt`
into an API call and report token usage, so switching models is configuration and tests never touch the network.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ValidationError


class LLMError(RuntimeError):
    """A provider failed permanently (bad request, invalid output after repair, no provider left)."""


class TransientLLMError(LLMError):
    """Retryable: rate limit, timeout, 5xx. The fallback chain moves on."""


class BudgetExceededError(LLMError):
    """The per-run token budget or the daily spend cap is exhausted."""


@dataclass(frozen=True)
class Attachment:
    """A document sent with the prompt (the invoice PDF or image)."""

    data: bytes
    mime_type: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


@dataclass(frozen=True)
class RenderedPrompt:
    """A prompt template filled with variables.

    `variables` travel with the rendered text so the FakeLLM can implement each prompt's contract deterministically
    without parsing prose.
    """

    prompt_id: str
    version: int
    system: str
    user: str
    attachments: tuple[Attachment, ...] = ()
    variables: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMUsage:
    prompt_id: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cached: bool = False

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class LLMResponse:
    text: str
    usage: LLMUsage


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    @property
    def model(self) -> str: ...

    async def complete(
        self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None
    ) -> LLMResponse:
        """Return the model's text; with `json_schema`, ask for JSON matching it."""
        ...


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json_object(text: str) -> Any:
    """Parse JSON from a model reply, tolerating ```json fences and surrounding prose."""
    cleaned = _FENCE.sub("", text.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


async def complete_structured[T: BaseModel](
    llm: LLMProvider, prompt: RenderedPrompt, schema: type[T], *, repair_attempts: int = 1
) -> tuple[T, list[LLMUsage]]:
    """Call `llm` and validate the reply against `schema`.

    On invalid JSON or a schema error, the validation message is sent back once ("repair") before giving up with
    `LLMError`. Returns the parsed object and the usage of every call made.
    """
    json_schema = schema.model_json_schema()
    usages: list[LLMUsage] = []
    current = prompt
    last_error: Exception | None = None
    for _ in range(repair_attempts + 1):
        response = await llm.complete(current, json_schema=json_schema)
        usages.append(response.usage)
        try:
            return schema.model_validate(parse_json_object(response.text)), usages
        except (ValidationError, json.JSONDecodeError, ValueError) as err:
            last_error = err
            current = RenderedPrompt(
                prompt_id=prompt.prompt_id,
                version=prompt.version,
                system=prompt.system,
                user=(
                    f"{prompt.user}\n\nYour previous reply was invalid: {str(err)[:500]}\n"
                    "Reply again with ONLY a JSON object that matches the schema."
                ),
                attachments=prompt.attachments,
                variables={**prompt.variables, "_repair": True},
            )
    raise LLMError(f"{prompt.prompt_id}: invalid structured output after repair: {last_error}")
