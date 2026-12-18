"""Safety invariants of the decision engine and the payment guard, as properties over generated inputs."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from backend.guardrails.safety import merge_decisions, payment_blockers
from backend.rules.config import load_policy
from backend.rules.decision import decide
from backend.rules.models import SEVERITY, Decision, Finding, ReasonCode, Severity
from backend.tests.unit.rule_fixtures import invoice

POLICY = load_policy()
CODES = list(ReasonCode)
RANK = {Decision.APPROVE: 0, Decision.HOLD: 1, Decision.REJECT: 2}

findings_st = st.lists(
    st.sampled_from(CODES).map(lambda c: Finding.of(c, f"{c.value} found", "test")), max_size=6
)


@settings(max_examples=300)
@given(findings_st, findings_st)
def test_more_findings_never_make_the_decision_less_strict(base: list[Finding], extra: list[Finding]) -> None:
    inv = invoice()
    assert RANK[decide(inv, base + extra, POLICY).decision] >= RANK[decide(inv, base, POLICY).decision]


@settings(max_examples=300)
@given(findings_st)
def test_any_blocking_finding_prevents_approval(found: list[Finding]) -> None:
    result = decide(invoice(), found, POLICY)
    blocking = [f for f in found if f.severity is not Severity.INFO]
    if blocking:
        assert result.decision is not Decision.APPROVE
    if result.decision is Decision.REJECT:
        assert any(f.severity is Severity.REJECT for f in result.findings)


@given(st.decimals(min_value=Decimal(1), max_value=Decimal(50_000_000), places=2))
def test_amounts_above_the_limits_need_people(total: Decimal) -> None:
    result = decide(invoice(total=total), [], POLICY)
    if total > POLICY.approval.auto_approve_limit_inr:
        assert result.decision is not Decision.APPROVE
    if total > POLICY.approval.dual_approval_limit_inr:
        assert result.required_approvers == 2


def test_only_weekend_dates_are_informational() -> None:
    info = {c for c, s in SEVERITY.items() if s is Severity.INFO}
    assert info <= {ReasonCode.WEEKEND_INVOICE}


# ------------------------------------------------------------------ payment guard

state_st = st.fixed_dictionaries({
    "decision": st.fixed_dictionaries({
        "decision": st.sampled_from([d.value for d in Decision]),
        "required_approvers": st.integers(1, 2),
    }),
    "approval_round": st.integers(0, 2),
    "approvals": st.lists(st.fixed_dictionaries({
        "approver": st.sampled_from(["asha", "ASHA ", "ravi", "meera"]),
        "action": st.sampled_from(["approve", "reject", "request_info"]),
        "round": st.integers(0, 2),
    }), max_size=5),
    "last_action": st.sampled_from(["approve", "reject", "request_info", "duplicate_approver"]),
    "recheck": st.fixed_dictionaries({"passed": st.booleans(), "round": st.integers(0, 2)}),
})  # fmt: skip


@settings(max_examples=500)
@given(state_st)
def test_payable_only_with_enough_distinct_approvals_and_a_current_passing_recheck(
    state: dict[str, Any],
) -> None:
    payable = not payment_blockers(state)
    decision = state["decision"]
    round_ = state["approval_round"]
    people = {a["approver"].strip().lower() for a in state["approvals"]
              if a["action"] == "approve" and a["round"] == round_}  # fmt: skip
    if decision["decision"] == "REJECT" or state["last_action"] == "reject":
        assert not payable
    if decision["decision"] == "HOLD" and len(people) < decision["required_approvers"]:
        assert not payable
    if not (state["recheck"]["passed"] and state["recheck"]["round"] == round_):
        assert not payable


def test_same_person_in_two_spellings_counts_once() -> None:
    state = {
        "decision": {"decision": "HOLD", "required_approvers": 2},
        "approvals": [
            {"approver": "asha@x.in", "action": "approve"},
            {"approver": " ASHA@x.in", "action": "approve"},
        ],
        "recheck": {"passed": True, "round": 0},
    }
    assert payment_blockers(state) == ["1 of 2 approvals in round 0"]


@given(st.sampled_from(list(Decision)), st.sampled_from(list(Decision)))
def test_a_recomputed_decision_is_never_looser(before: Decision, after: Decision) -> None:
    merged = merge_decisions(
        {"decision": before.value, "reason_codes": ["A"], "required_approvers": 2},
        {"decision": after.value, "reason_codes": ["B"], "required_approvers": 1},
    )
    assert RANK[Decision(merged["decision"])] == max(RANK[before], RANK[after])
    assert merged["reason_codes"] == ["A", "B"] and merged["required_approvers"] == 2
