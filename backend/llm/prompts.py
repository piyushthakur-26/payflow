"""Versioned prompt templates in `backend/agents/prompts/*.yaml` (`$name` placeholders, `string.Template`).

The version is part of the response-cache key, so editing a prompt without bumping it is caught by the cache test.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from string import Template
from typing import Any

import yaml

from backend.llm.base import Attachment, RenderedPrompt

PROMPT_DIR = Path(__file__).resolve().parents[1] / "agents" / "prompts"


@lru_cache
def _load(prompt_id: str) -> dict[str, Any]:
    data = yaml.safe_load((PROMPT_DIR / f"{prompt_id}.yaml").read_text(encoding="utf-8"))
    assert data["id"] == prompt_id, f"prompt file {prompt_id}.yaml declares id {data['id']}"
    return dict(data)


def render(prompt_id: str, *, attachments: tuple[Attachment, ...] = (), **variables: Any) -> RenderedPrompt:
    data = _load(prompt_id)
    text_vars = {k: v if isinstance(v, str) else str(v) for k, v in variables.items()}
    return RenderedPrompt(
        prompt_id=prompt_id,
        version=int(data["version"]),
        system=Template(data["system"]).substitute(text_vars),
        user=Template(data["user"]).substitute(text_vars),
        attachments=attachments,
        variables=variables,
    )
