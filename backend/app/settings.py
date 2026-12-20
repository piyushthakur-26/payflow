"""Runtime configuration from the environment (and `.env` locally).

Everything that differs between a laptop, CI and a deployment lives here, so switching provider, database or limits is a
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
    # The demo approvers' shared password is shown on the login page: it is a demo switch, not a secret.
    demo_approver_password: str = "demo"  # noqa: S105
    # username:Display name:role, separated by semicolons. Two people, so the two-approver rule can be tried.
    demo_approvers: str = "asha:Asha Rao:AP Manager;ravi:Ravi Menon:Finance Head"
    session_ttl_hours: float = 8.0

    # Tracing (optional)
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    # HTTP
    allowed_origins: str = "http://localhost:3000"
    rate_limit_process: str = "20/hour"
    rate_limit_default: str = "120/minute"
    rate_limit_ask: str = "30/hour"
    rate_limit_login: str = "10/minute"
    # Proxies in front of the API that append to X-Forwarded-For. 0: use the socket peer (local, tests).
    trusted_proxy_hops: int = 0
    log_json: bool = True
    log_level: str = "INFO"

    # Uploads: "auto" is a GCS bucket when one is named, else a local directory. "postgres" keeps them in the
    # database, for hosts whose disk is wiped on restart.
    file_storage: Literal["auto", "local", "gcs", "postgres"] = "auto"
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


DEV_SECRETS = {"dev-a2a-token", "dev-mcp-token", "dev-secret-key-change-me", "change-me", ""}


def _is_loopback(url: str) -> bool:
    """The policy service in the same container as the API: plain http never leaves the machine."""
    return url.startswith(("http://127.0.0.1:", "http://localhost:"))


def production_problems(settings: Settings, service: Literal["api", "policy"] = "api") -> list[str]:
    """Settings that must not reach a public deployment. The API and the policy service refuse to start in prod
    while any of these hold.
    """
    problems = []
    if service == "policy":
        if settings.a2a_shared_token in DEV_SECRETS or len(settings.a2a_shared_token) < 24:
            problems.append("A2A_SHARED_TOKEN is a development value or shorter than 24 characters")
        if not (settings.policy_agent_url.startswith("https://") or _is_loopback(settings.policy_agent_url)):
            problems.append("POLICY_AGENT_URL (the agent card's URL) is neither https nor on this machine")
        return problems
    for name in ("app_secret_key", "a2a_shared_token", "mcp_auth_token"):
        value = getattr(settings, name)
        if value in DEV_SECRETS or len(value) < 24:
            problems.append(f"{name.upper()} is a development value or shorter than 24 characters")
    if settings.llm_provider == "fake":
        problems.append("LLM_PROVIDER is fake")
    if any(o.startswith("http://") and "localhost" not in o for o in settings.cors_origins):
        problems.append("ALLOWED_ORIGINS has a non-local http:// origin")
    return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()


def require_production_ready(settings: Settings, service: Literal["api", "policy"]) -> None:
    if settings.env == "prod":
        problems = production_problems(settings, service)
        if problems:
            raise RuntimeError("refusing to start in prod: " + "; ".join(problems))
