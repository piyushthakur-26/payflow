"""Demo approver login: signed session tokens for a fixed list of demo approvers.

There is no user database. The approver's identity on an approval comes from the token, never from the request
body, so the two-approver rule cannot be met by typing two names. Tokens are HMAC-SHA256 signed with
APP_SECRET_KEY and expire after SESSION_TTL_HOURS.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from pydantic import BaseModel

from backend.app.settings import Settings


class AuthError(Exception):
    """Login failed or the token is not valid. The message is safe to show."""


class Approver(BaseModel):
    username: str
    name: str
    role: str


def demo_approvers(settings: Settings) -> dict[str, Approver]:
    out = {}
    for entry in settings.demo_approvers.split(";"):
        parts = [p.strip() for p in entry.split(":")]
        if len(parts) == 3 and all(parts):
            out[parts[0].lower()] = Approver(username=parts[0].lower(), name=parts[1], role=parts[2])
    return out


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload: str, secret: str) -> str:
    return _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())


def issue_token(approver: Approver, settings: Settings, now: float | None = None) -> str:
    issued = int(now if now is not None else time.time())
    body = {**approver.model_dump(), "iat": issued, "exp": issued + int(settings.session_ttl_hours * 3600)}
    payload = _b64(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    return f"{payload}.{_sign(payload, settings.app_secret_key)}"


def verify_token(token: str, settings: Settings, now: float | None = None) -> Approver:
    try:
        payload, signature = token.split(".")
    except ValueError:
        raise AuthError("Please sign in again.") from None
    if not hmac.compare_digest(signature, _sign(payload, settings.app_secret_key)):
        raise AuthError("Please sign in again.")
    body = json.loads(_unb64(payload))
    if body["exp"] < (now if now is not None else time.time()):
        raise AuthError("Your session has expired; please sign in again.")
    approver = demo_approvers(settings).get(body["username"])
    if approver is None:  # removed from the list since the token was issued
        raise AuthError("This approver no longer exists.")
    return approver


def login(username: str, password: str, settings: Settings) -> tuple[Approver, str]:
    approver = demo_approvers(settings).get(username.strip().lower())
    # Compare even for an unknown user, so the response time does not reveal which usernames exist.
    ok = hmac.compare_digest(password.encode(), settings.demo_approver_password.encode())
    if approver is None or not ok:
        raise AuthError("Unknown approver or wrong password.")
    return approver, issue_token(approver, settings)
