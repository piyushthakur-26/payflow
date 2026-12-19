"""Ask PayFlow's keyword planner (the fallback without a model) and its template answers."""

from __future__ import annotations

import pytest

from backend.app.ask import Plan, PlanArgs, links, rule_plan, template_answer


@pytest.mark.parametrize(
    ("question", "tool", "number"),
    [
        ("Why was GFM/26-27/0086 held?", "invoice_status", "GFM/26-27/0086"),
        ("why was 2627GE0383 rejected", "invoice_status", "2627GE0383"),
        ("What happened to INV-087?", "invoice_status", "INV-087"),
        ("Which vendors had most mismatches this month?", "vendor_issues", None),
        ("What are the most common reasons this week?", "top_reasons", None),
        ("Show rejected invoices", "list_invoices", None),
        ("How much money was protected this quarter?", "totals", None),
        ("What's the weather in Pune?", "none", None),
    ],
)
def test_routes_common_questions(question: str, tool: str, number: str | None) -> None:
    plan = rule_plan(question)
    assert plan.tool == tool and plan.args.invoice_number == number


def test_time_words_set_the_window() -> None:
    assert rule_plan("Top reasons this week").args.days == 7
    assert rule_plan("vendor issues this quarter").args.days == 90


def test_answers_and_links_come_from_rows_only() -> None:
    rows = [{"run_id": "r1", "invoice_number": "GFM/1", "decision": "HOLD", "reasons": ["PRICE_OVER_TOLERANCE"],
             "explanation": None}]  # fmt: skip
    plan = Plan(tool="invoice_status", args=PlanArgs(invoice_number="GFM/1"))
    assert template_answer(plan, rows) == "GFM/1: HOLD (PRICE_OVER_TOLERANCE)."
    assert links(rows) == [{"run_id": "r1", "label": "GFM/1"}]
    assert template_answer(plan, []) == "No invoices match that question."
