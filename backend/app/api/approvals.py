"""The approval inbox and actions (approve / reject / request information), and the demo login."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from backend.app import queries
from backend.app.api.deps import ApproverDep, RunsDep, SvcDep
from backend.app.api.invoices import result_view
from backend.app.auth import demo_approvers, login
from backend.app.limits import LIMITER
from backend.app.settings import get_settings

router = APIRouter(tags=["approvals"])


class ActionIn(BaseModel):
    action: Literal["approve", "reject", "request_info"]
    comment: str | None = Field(default=None, max_length=2000)


class LoginIn(BaseModel):
    username: str = Field(max_length=60)
    password: str = Field(max_length=200)


@router.get("/approvals", summary="Invoices waiting for a person")
async def inbox() -> list[dict[str, Any]]:
    return await queries.approval_inbox()


@router.post("/approvals/{run_id}", summary="Approve, reject or ask for information (signed-in approver)")
async def act(
    run_id: str,
    body: ActionIn,
    who: ApproverDep,
    runs: RunsDep,
) -> dict[str, Any]:
    out = await runs.act(run_id, {"action": body.action, "comment": body.comment, "approver": who.username,
                                  "role": who.role})  # fmt: skip
    return result_view(out)


@router.post("/auth/login", summary="Sign in as a demo approver", tags=["auth"])
@LIMITER.limit(lambda: get_settings().rate_limit_login)
async def sign_in(request: Request, body: LoginIn, svc: SvcDep) -> dict[str, Any]:
    who, token = login(body.username, body.password, svc.settings)
    return {
        "token": token,
        "approver": who.model_dump(),
        "expires_in_s": int(svc.settings.session_ttl_hours * 3600),
    }


@router.get("/auth/me", summary="The signed-in approver", tags=["auth"])
async def me(who: ApproverDep) -> dict[str, Any]:
    return who.model_dump()


@router.get("/auth/demo", summary="Demo approvers and the shared demo password", tags=["auth"])
async def demo(svc: SvcDep) -> dict[str, Any]:
    return {"approvers": [a.model_dump() for a in demo_approvers(svc.settings).values()],
            "password": svc.settings.demo_approver_password}  # fmt: skip
