"""Runtime configuration from the environment (and `.env` locally).

Everything that differs between a laptop, CI and Cloud Run lives here, so switching provider, database or limits is a
configuration change. Business rules (tolerances, approval limits) are not here: they are in `backend/config/*.yaml`.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"

    # LLM
    llm_provider: Literal["fake", "gemini", "groq", "auto", "replay"] = "fake"
    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    # Comma-separated: tried in order, so an overloaded model falls through to the next one quickly.
    gemini_model: str = "gemini-3.5-flash,gemini-3.5-flash-lite"
    # Text-only fallback: it reads the PDF text layer, so a scanned invoice it cannot read ends in HOLD.
    groq_model: str = "openai/gpt-oss-120b"
    llm_timeout_s: float = 60.0
    llm_cache_dir: Path = REPO_ROOT / "evals" / ".cache" / "llm"
    # Recorded responses used by `--llm replay` (committed for the smoke split).
    llm_replay_dir: Path = REPO_ROOT / "evals" / "recordings"
    daily_llm_budget_inr: float = 200.0
    max_tokens_per_run: int = 60_000

    # Database
    database_url: str = "postgresql://payflow:payflow@localhost:5432/payflow"
    database_url_readonly: str = "postgresql://payflow_reader:payflow_reader@localhost:5432/payflow"

    # Services
    # Empty: run the policy checks in-process (tests, offline evals). Set it to use the A2A service.
    policy_agent_url: str = ""
    policy_agent_timeout_s: float = 10.0
    a2a_shared_token: str = "dev-a2a-token"  # noqa: S105 - local default, overridden in every deployment
    mcp_auth_token: str = "dev-mcp-token"  # noqa: S105
    app_secret_key: str = "dev-secret-key-change-me"  # noqa: S105
    demo_approver_password: str = "demo"  # noqa: S105

    # Tracing (optional)
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    # HTTP
    allowed_origins: str = "http://localhost:3000"
    rate_limit_process: str = "20/hour"
    rate_limit_default: str = "120/minute"

    # Storage: local directory unless a GCS bucket is configured
    gcs_bucket_name: str | None = None
    upload_dir: Path = REPO_ROOT / "uploads"
    samples_dir: Path = REPO_ROOT / "backend" / "samples"
    data_dir: Path = REPO_ROOT / "data"

    # Uploads
    max_upload_mb: float = 5.0
    max_pages: int = 5

    config_dir: Path = Field(default=REPO_ROOT / "backend" / "config")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def gemini_models(self) -> list[str]:
        return [m.strip() for m in self.gemini_model.split(",") if m.strip()]

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
