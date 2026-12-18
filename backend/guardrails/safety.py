"""One-directional safety: the last line of checks before money moves.

The decision engine is monotonic by construction (more findings never make it less strict). These guards hold the
same line at the points where something other than the rules acts: a person's approval, a re-check, a resumed run.
They are deliberately small and repeat checks made earlier, so a routing bug cannot reach the ledger on its own.
"""

from __future__ import annotations

from typing import Any

from backend.rules.models import Decision, stricter


class GuardrailViolation(RuntimeError):
    """Something tried to move an invoice towards payment without the conditions for it."""


def distinct_approvers(approvals: list[dict[str, Any]], round_: int) -> set[str]:
    return {
        a["approver"].strip().lower()
        for a in approvals
        if a.get("round", 0) == round_ and a.get("action") == "approve"
    }


def payment_blockers(state: dict[str, Any]) -> list[str]:
    """Why this run may not be posted and paid; empty when it may.

    Payable means: the rules approved it, or enough different people approved it in the current round; and the
    re-check for the current round ran and passed; and nobody rejected it. A REJECT is never payable.
    """
    decision = state.get("decision") or {}
    verdict = decision.get("decision")
    round_ = state.get("approval_round", 0)
    blockers = []
    if verdict not in (Decision.APPROVE.value, Decision.HOLD.value):
        blockers.append(f"decision is {verdict or 'missing'}")
    if verdict == Decision.HOLD.value:
        need = max(1, int(decision.get("required_approvers", 1)))
        have = len(distinct_approvers(state.get("approvals", []), round_))
        if have < need:
            blockers.append(f"{have} of {need} approvals in round {round_}")
    if state.get("last_action") == "reject":
        blockers.append("rejected by an approver")
    recheck = state.get("recheck") or {}
    if recheck.get("passed") is not True or recheck.get("round") != round_:
        blockers.append("no passing re-check for this round")
    return blockers


def assert_payable(state: dict[str, Any]) -> None:
    blockers = payment_blockers(state)
    if blockers:
        raise GuardrailViolation("not payable: " + "; ".join(blockers))


def merge_decisions(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """A recomputed decision may only be as strict or stricter than the one it replaces, never looser."""
    verdict = stricter(Decision(before["decision"]), Decision(after["decision"]))
    reasons = list(dict.fromkeys([*before.get("reason_codes", []), *after.get("reason_codes", [])]))
    return {
        **after,
        "decision": verdict.value,
        "reason_codes": reasons,
        "required_approvers": max(before.get("required_approvers", 1), after.get("required_approvers", 1)),
    }
