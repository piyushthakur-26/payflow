"""Shared request dependencies: the process-wide services and the signed-in approver."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from backend.app.auth import Approver, AuthError, verify_token
from backend.app.runs import RunService
from backend.app.wiring import Services


def services(request: Request) -> Services:
    svc: Services = request.app.state.services
    return svc


SvcDep = Annotated[Services, Depends(services)]


def run_service(svc: SvcDep) -> RunService:
    return RunService(svc)


RunsDep = Annotated[RunService, Depends(run_service)]


def approver(
    svc: SvcDep,
    authorization: Annotated[str, Header(description="Bearer token from POST /auth/login")] = "",
) -> Approver:
    """The person acting, from the signed session token: never from the request body."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise AuthError("Sign in as a demo approver to act on invoices.")
    return verify_token(token, svc.settings)


ApproverDep = Annotated[Approver, Depends(approver)]
