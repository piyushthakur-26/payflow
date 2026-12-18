"""Build the LLM stack from settings: provider(s) -> fallback -> optional cache/recording."""

from __future__ import annotations

from typing import Literal

from backend.app.settings import Settings, get_settings
from backend.llm.base import LLMProvider
from backend.llm.cache import CachingLLM, ReplayLLM
from backend.llm.chain import FallbackLLM
from backend.llm.fake import FakeLLM
from backend.llm.providers import GeminiProvider, GroqProvider

Mode = Literal["live", "cached", "record", "replay", "fake"]


def live_providers(settings: Settings) -> list[LLMProvider]:
    providers: list[LLMProvider] = []
    if settings.llm_provider in ("gemini", "auto") and settings.gemini_api_key:
        providers += [
            GeminiProvider(settings.gemini_api_key, m, settings.llm_timeout_s) for m in settings.gemini_models
        ]
    if settings.llm_provider in ("groq", "auto") and settings.groq_api_key:
        providers.append(GroqProvider(settings.groq_api_key, settings.groq_model, settings.llm_timeout_s))
    return providers


def build_llm(settings: Settings | None = None, mode: Mode | None = None) -> LLMProvider:
    """`mode` overrides `settings.llm_provider`: evals pass cached/record/replay explicitly."""
    settings = settings or get_settings()
    if mode is None:
        mode = (
            "fake"
            if settings.llm_provider == "fake"
            else "replay"
            if settings.llm_provider == "replay"
            else "live"
        )
    if mode == "fake":
        return FakeLLM()
    if mode == "replay":
        return ReplayLLM(settings.llm_replay_dir)
    providers = live_providers(settings)
    if not providers:
        raise RuntimeError(f"LLM_PROVIDER={settings.llm_provider} but no API key is configured")
    chain: LLMProvider = (
        providers[0] if len(providers) == 1 else FallbackLLM(providers, retries=3, base_delay_s=8.0)
    )
    if mode == "cached":
        return CachingLLM(chain, settings.llm_cache_dir)
    if mode == "record":
        return CachingLLM(chain, settings.llm_cache_dir, record_dir=settings.llm_replay_dir)
    return chain
