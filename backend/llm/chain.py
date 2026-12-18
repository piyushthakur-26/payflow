"""Reliability wrappers: provider fallback with backoff, and per-run token / cost metering."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from backend.llm.base import (
    BudgetExceededError,
    LLMError,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    RenderedPrompt,
    TransientLLMError,
)
from backend.tracing import observe

log = logging.getLogger(__name__)

# Estimated list prices, USD per 1M tokens (input, output). Free tiers cost nothing; these show what the same
# traffic would cost on a paid tier, converted to INR for the ₹/invoice metric.
PRICE_PER_MTOK_USD: dict[str, tuple[float, float]] = {
    "gemini": (0.30, 2.50),
    "groq": (0.15, 0.60),
    "fake": (0.0, 0.0),
}
USD_TO_INR = 88.0


def estimate_cost_inr(usage: LLMUsage) -> float:
    price_in, price_out = PRICE_PER_MTOK_USD.get(usage.provider, (0.0, 0.0))
    return (usage.input_tokens * price_in + usage.output_tokens * price_out) / 1_000_000 * USD_TO_INR


class FallbackLLM:
    """Try each provider in order.

    A transient error moves straight on to the next provider: a fast fallback beats waiting on a busy model. Only the
    last provider is retried, with exponential backoff long enough for per-minute rate limits to reset.
    """

    name = "fallback"

    def __init__(self, providers: list[LLMProvider], retries: int = 2, base_delay_s: float = 1.0) -> None:
        if not providers:
            raise ValueError("FallbackLLM needs at least one provider")
        self.providers = providers
        self.retries = retries
        self.base_delay_s = base_delay_s

    @property
    def model(self) -> str:
        return self.providers[0].model

    async def complete(
        self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None
    ) -> LLMResponse:
        errors: list[str] = []
        for i, provider in enumerate(self.providers):
            attempts = self.retries + 1 if i == len(self.providers) - 1 else 1
            for attempt in range(attempts):
                try:
                    return await provider.complete(prompt, json_schema=json_schema)
                except TransientLLMError as err:
                    errors.append(f"{provider.name}#{attempt}: {err}")
                    if attempt < attempts - 1:
                        await asyncio.sleep(self.base_delay_s * (2**attempt))
                except LLMError as err:
                    errors.append(f"{provider.name}: {err}")
                    break
            log.warning("llm provider failed, falling back", extra={"provider": provider.name})
        raise LLMError("all LLM providers failed: " + " | ".join(e[:200] for e in errors))


@dataclass
class UsageMeter:
    """Usage for one run; enforces the run's token budget."""

    token_budget: int
    calls: list[LLMUsage] = field(default_factory=list)

    def record(self, usage: LLMUsage) -> None:
        self.calls.append(usage)

    @property
    def total_tokens(self) -> int:
        return sum(u.total_tokens for u in self.calls)

    @property
    def cost_inr(self) -> float:
        return round(sum(estimate_cost_inr(u) for u in self.calls), 4)

    def check(self) -> None:
        if self.total_tokens >= self.token_budget:
            raise BudgetExceededError(f"token budget {self.token_budget} exhausted ({self.total_tokens})")


class MeteredLLM:
    """Checks the budget before each call and records usage after it."""

    def __init__(self, inner: LLMProvider, meter: UsageMeter) -> None:
        self.inner = inner
        self.meter = meter
        self.name = inner.name

    @property
    def model(self) -> str:
        return self.inner.model

    async def complete(
        self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None
    ) -> LLMResponse:
        self.meter.check()
        # Prompt id and version only: the prompt holds the document, which is not sent to tracing.
        meta = {"prompt_id": prompt.prompt_id, "provider": self.inner.name}
        with observe(prompt.prompt_id, as_type="generation", model=self.inner.model, metadata=meta) as span:
            try:
                response = await self.inner.complete(prompt, json_schema=json_schema)
            except LLMError as err:
                span.update(level="ERROR", status_message=type(err).__name__)
                raise
            usage = response.usage
            cost_inr = estimate_cost_inr(usage)
            span.update(
                model=usage.model,
                usage_details={"input": usage.input_tokens, "output": usage.output_tokens},
                cost_details={"total": round(cost_inr / USD_TO_INR, 6)},  # Langfuse shows USD
                metadata={
                    **meta,
                    "provider": usage.provider,
                    "cost_inr": round(cost_inr, 4),
                    "cached": usage.cached,
                },
            )
        self.meter.record(response.usage)
        return response
