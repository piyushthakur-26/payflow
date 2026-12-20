"""Demo login tokens, rate limiting, the daily budget message and the production settings check."""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi.errors import RateLimitExceeded

from backend.app.auth import AuthError, issue_token, login, verify_token
from backend.app.budget import IST, budget_message, today_ist
from backend.app.limits import build_limiter, client_ip, rate_limited
from backend.app.settings import Settings, get_settings, production_problems

SETTINGS = Settings(_env_file=None, app_secret_key="k" * 32)


def test_login_and_token_round_trip() -> None:
    approver, token = login(" Asha ", "demo", SETTINGS)
    assert (approver.username, approver.role) == ("asha", "AP Manager")
    assert verify_token(token, SETTINGS) == approver


@pytest.mark.parametrize(("user", "password"), [("asha", "wrong"), ("mallory", "demo"), ("", "")])
def test_login_refuses_unknown_people_and_wrong_passwords(user: str, password: str) -> None:
    with pytest.raises(AuthError, match="Unknown approver or wrong password"):
        login(user, password, SETTINGS)


def test_tampered_forged_and_expired_tokens_are_refused() -> None:
    _, token = login("asha", "demo", SETTINGS)
    payload, sig = token.split(".")

    def flip(text: str) -> str:
        # always a different last character: a fixed replacement is a no-op when the text already ends with it
        return text[:-1] + ("B" if text.endswith("A") else "A")

    for bad in (f"{flip(payload)}.{sig}", f"{payload}.{flip(sig)}", "garbage", ""):
        with pytest.raises(AuthError):
            verify_token(bad, SETTINGS)
    other_key = Settings(_env_file=None, app_secret_key="z" * 32)
    with pytest.raises(AuthError):
        verify_token(token, other_key)
    old = issue_token(verify_token(token, SETTINGS), SETTINGS, now=0)
    with pytest.raises(AuthError, match="expired"):
        verify_token(old, SETTINGS)


def _app(limit: str) -> FastAPI:
    app = FastAPI()
    limiter = build_limiter()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limited)

    @app.post("/process")
    @limiter.limit(limit)
    async def process(request: Request) -> dict[str, str]:
        return {"ok": "yes"}

    return app


def test_rate_limit_answers_429_with_a_readable_message() -> None:
    client = TestClient(_app("2/minute"))
    assert [client.post("/process").status_code for _ in range(2)] == [200, 200]
    third = client.post("/process")
    assert third.status_code == 429
    assert third.json()["error"] == "rate_limited"
    assert "wait a little" in third.json()["message"]
    assert "retry-after" in {k.lower() for k in third.headers}


def test_client_ip_ignores_what_the_client_puts_in_forwarded_for(monkeypatch: pytest.MonkeyPatch) -> None:
    def ip(hops: int, xff: str) -> str:
        monkeypatch.setattr(get_settings(), "trusted_proxy_hops", hops)
        scope = {"type": "http", "headers": [(b"x-forwarded-for", xff.encode())], "client": ("10.0.0.9", 1)}
        return client_ip(Request(scope))

    assert ip(0, "1.1.1.1") == "10.0.0.9"
    assert ip(1, "6.6.6.6, 203.0.113.7") == "203.0.113.7"  # the spoofed first entry is ignored
    assert ip(2, "6.6.6.6, 203.0.113.7, 35.0.0.1") == "203.0.113.7"


def test_budget_day_and_message_use_india_time() -> None:
    late_utc = dt.datetime(2026, 12, 19, 19, 0, tzinfo=dt.UTC)  # 00:30 on the 20th in India
    assert today_ist(late_utc) == dt.date(2026, 12, 20)
    msg = budget_message(200, dt.datetime(2026, 12, 19, 22, 15, tzinfo=IST))
    assert "₹200" in msg and "in 1 h 45 min" in msg


def test_production_refuses_development_secrets() -> None:
    dev = Settings(_env_file=None, env="prod")
    problems = production_problems(dev)
    assert any("APP_SECRET_KEY" in p for p in problems) and any("LLM_PROVIDER" in p for p in problems)
    ready = Settings(
        _env_file=None, env="prod", app_secret_key="s" * 40, a2a_shared_token="a" * 40, mcp_auth_token="m" * 40,
        llm_provider="auto", allowed_origins="https://payflow.example",
    )  # fmt: skip
    assert production_problems(ready) == []


def test_policy_service_needs_its_own_token_and_an_https_card_url() -> None:
    assert len(production_problems(Settings(_env_file=None, env="prod"), "policy")) == 2
    ok = Settings(
        _env_file=None, env="prod", a2a_shared_token="a" * 40, policy_agent_url="https://policy.run.app"
    )
    assert production_problems(ok, "policy") == []
    # In the same container as the API (one free-tier service), plain http on loopback is fine; elsewhere it is not.
    local = ok.model_copy(update={"policy_agent_url": "http://127.0.0.1:8001"})
    assert production_problems(local, "policy") == []
    public = ok.model_copy(update={"policy_agent_url": "http://policy.example.com"})
    assert len(production_problems(public, "policy")) == 1
