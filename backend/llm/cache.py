"""Recorded model responses, for reproducible evals.

`CachingLLM` stores each response under a key that covers everything that can change the output (provider, model,
prompt text and version, attachment hashes, schema). `ReplayLLM` only reads: a missing recording is an error, never
a live call, so the CI smoke eval is free and deterministic.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from backend.llm.base import LLMError, LLMProvider, LLMResponse, LLMUsage, RenderedPrompt


def cache_key(provider: str, model: str, prompt: RenderedPrompt, json_schema: dict[str, Any] | None) -> str:
    payload = json.dumps(
        {
            "provider": provider,
            "model": model,
            "prompt": [prompt.prompt_id, prompt.version, prompt.system, prompt.user],
            "attachments": [a.sha256 for a in prompt.attachments],
            "schema": json_schema,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _prompt_key(prompt: RenderedPrompt, json_schema: dict[str, Any] | None) -> str:
    """Provider-independent key used by recordings: replay must not depend on which model answered."""
    return cache_key("any", "any", prompt, json_schema)


class CachingLLM:
    """Wraps a provider; one JSON file per key. With `record_dir`, responses are also saved for replay."""

    def __init__(self, inner: LLMProvider, cache_dir: Path, record_dir: Path | None = None) -> None:
        self.inner = inner
        self.name = inner.name
        self.cache_dir = cache_dir
        self.record_dir = record_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        if record_dir:
            record_dir.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.misses = 0

    @property
    def model(self) -> str:
        return self.inner.model

    async def complete(
        self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None
    ) -> LLMResponse:
        path = self.cache_dir / f"{cache_key(self.inner.name, self.inner.model, prompt, json_schema)}.json"
        if path.is_file():
            self.hits += 1
            response = _load(path)
        else:
            self.misses += 1
            response = await self.inner.complete(prompt, json_schema=json_schema)
            _save(path, response)
        if self.record_dir is not None:
            _save(self.record_dir / f"{_prompt_key(prompt, json_schema)}.json", response)
        return response


class ReplayLLM:
    """Answers only from recordings made by `CachingLLM(record_dir=...)`."""

    name = "replay"

    def __init__(self, record_dir: Path) -> None:
        self.record_dir = record_dir

    @property
    def model(self) -> str:
        return "recorded"

    async def complete(
        self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None
    ) -> LLMResponse:
        path = self.record_dir / f"{_prompt_key(prompt, json_schema)}.json"
        if not path.is_file():
            raise LLMError(f"no recording for {prompt.prompt_id} (record with --llm record)")
        response = _load(path)
        response.usage.cached = True
        return response


def _load(path: Path) -> LLMResponse:
    data = json.loads(path.read_text(encoding="utf-8"))
    # The original latency is kept so a cached eval run still reports what the live call took.
    return LLMResponse(text=data["text"], usage=LLMUsage(**{**data["usage"], "cached": True}))


def _save(path: Path, response: LLMResponse) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"text": response.text, "usage": asdict(response.usage)}, indent=1) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)
