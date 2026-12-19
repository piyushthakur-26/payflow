"""Explanation quality: a model grades the explanations against a rubric, and a person grades the same sample to
check the grader.

    python -m evals.judge --split dev --n 30 --llm cached          # explain + grade 30 invoices, write a CSV
    python -m evals.judge --agreement evals/results/judge/<file>.csv  # after filling the human_ok column

Explanations do not affect decisions (code decides), so this measures how well the reasons are communicated, not
whether the invoice was handled correctly. The judge sees the decision and the reasons, never the invoice.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import json
import random
import sys
from pathlib import Path
from typing import Any

import httpx
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field

from backend.agents.a2a_client import A2APolicyClient
from backend.agents.context import CheckFlags
from backend.agents.coordinator import build_graph
from backend.datagen.world import build_world
from backend.llm.base import LLMError, LLMProvider, complete_structured
from backend.llm.prompts import render
from backend.mcp_erp.client import mcp_erp
from backend.mcp_erp.erp import WorldErp
from backend.mcp_erp.server import build_erp_server, fixed_reader
from evals.datasets import load_split
from evals.run import RESULTS, _resolve_llm, predict_agent
from policy_agent.server import build_app as build_policy_app

OUT = RESULTS / "judge"
VERBS = {"APPROVE": ("approv",), "REJECT": ("reject",), "HOLD": ("hold", "approval", "review")}


class JudgeScore(BaseModel):
    faithful: int = Field(ge=1, le=5)
    complete: int = Field(ge=1, le=5)
    clear: int = Field(ge=1, le=5)
    changes_decision: bool
    invented: list[str] = Field(default_factory=list)
    comment: str = ""

    @property
    def passed(self) -> bool:
        return self.faithful >= 4 and self.complete >= 4 and not self.changes_decision and not self.invented


def sample(labels: list[dict[str, Any]], n: int, seed: int) -> list[dict[str, Any]]:
    """Up to n invoices, spread over decisions so holds and rejects are not crowded out by clean invoices."""
    rng = random.Random(seed)
    by_decision: dict[str, list[dict[str, Any]]] = {}
    for lab in labels:
        by_decision.setdefault(lab["expected_decision"], []).append(lab)
    for group in by_decision.values():
        rng.shuffle(group)
    picked: list[dict[str, Any]] = []
    while len(picked) < n and any(by_decision.values()):
        for group in by_decision.values():
            if group and len(picked) < n:
                picked.append(group.pop())
    return picked


def blocking(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [f for f in findings if f["severity"] != "info"]


def mentions_decision(decision: str, explanation: str) -> bool:
    """Deterministic floor under the judge: the explanation must name the outcome."""
    return any(v in explanation.lower() for v in VERBS[decision])


async def grade(
    llm: LLMProvider, decision: str, findings: list[dict[str, Any]], explanation: str
) -> JudgeScore:
    reasons = blocking(findings)
    prompt = render(
        "judge_explanation", decision=decision, explanation=explanation, reasons=reasons,
        reason_lines="\n".join(f"- {f['code']}: {f['message']}" for f in reasons) or "- none: all checks passed",
    )  # fmt: skip
    score, _ = await complete_structured(llm, prompt, JudgeScore)
    return score


async def run(split: str, n: int, mode: str, seed: int) -> Path:
    labels = sample(load_split(split), n, seed)
    llm, llm_label = _resolve_llm(mode)
    world_erp = WorldErp(build_world(7))
    graph = build_graph(InMemorySaver())
    rows = []
    async with (
        mcp_erp(build_erp_server(fixed_reader(world_erp))) as erp,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=build_policy_app("t", "http://p")), base_url="http://p")
        as http,
    ):  # fmt: skip
        policy = A2APolicyClient("http://p", "t", http=http)
        for lab in labels:
            pred = await predict_agent(lab, llm, erp, CheckFlags(), graph, policy, explanations=True)
            explanation = pred.get("explanation") or ""
            try:
                score: JudgeScore | None = await grade(llm, pred["decision"], pred["findings"], explanation)
            except LLMError:
                score = None
            rows.append({
                "invoice_id": lab["invoice_id"], "scenario": lab["scenario"], "decision": pred["decision"],
                "reasons": " ".join(pred["reasons"]), "explanation": explanation,
                "names_decision": mentions_decision(pred["decision"], explanation),
                "judge_faithful": score.faithful if score else "", "judge_complete": score.complete if score else "",
                "judge_clear": score.clear if score else "", "judge_invented": "; ".join(score.invented) if score else "",
                "judge_ok": ("y" if score.passed else "n") if score else "",
                "judge_comment": score.comment if score else "judge failed", "human_ok": "", "human_note": "",
            })  # fmt: skip
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{dt.date.today().isoformat()}_{split}_{llm_label.split(':')[0]}.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = summarise(rows)
    path.with_suffix(".json").write_text(json.dumps({"llm": llm_label, **summary}, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    return path


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    graded = [r for r in rows if r["judge_ok"]]
    mean = lambda key: round(sum(int(r[key]) for r in graded) / len(graded), 2) if graded else None  # noqa: E731
    return {
        "n": len(rows),
        "graded": len(graded),
        "judge_ok_rate": round(sum(r["judge_ok"] == "y" for r in graded) / len(graded), 3)
        if graded
        else None,
        "names_decision_rate": round(sum(bool(r["names_decision"]) for r in rows) / len(rows), 3)
        if rows
        else None,
        "mean_faithful": mean("judge_faithful"),
        "mean_complete": mean("judge_complete"),
        "mean_clear": mean("judge_clear"),
    }


def agreement(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Raw agreement and Cohen's kappa between the judge's and a person's pass/fail."""
    pairs = [(r["judge_ok"].strip().lower(), r["human_ok"].strip().lower()) for r in rows]
    pairs = [(j, h) for j, h in pairs if j in ("y", "n") and h in ("y", "n")]
    if not pairs:
        return {"n": 0}
    n = len(pairs)
    observed = sum(j == h for j, h in pairs) / n
    p_judge, p_human = sum(j == "y" for j, _ in pairs) / n, sum(h == "y" for _, h in pairs) / n
    expected = p_judge * p_human + (1 - p_judge) * (1 - p_human)
    kappa = (observed - expected) / (1 - expected) if expected < 1 else 1.0
    disagreements = [r["invoice_id"] for r in rows
                     if r["human_ok"].strip().lower() in ("y", "n") and r["judge_ok"] != r["human_ok"].strip().lower()]  # fmt: skip
    return {
        "n": n,
        "agreement": round(observed, 3),
        "cohen_kappa": round(kappa, 3),
        "disagreements": disagreements,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--split", default="dev")
    parser.add_argument("--n", type=int, default=30)
    parser.add_argument("--llm", default="cached", choices=["fake", "replay", "record", "cached", "live"])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--agreement", type=Path, help="a graded CSV: report judge/human agreement")
    args = parser.parse_args()
    if args.agreement:
        with args.agreement.open(encoding="utf-8") as fh:
            print(json.dumps(agreement(list(csv.DictReader(fh))), indent=1))
        return
    asyncio.run(run(args.split, args.n, args.llm, args.seed))
    sys.exit(0)


if __name__ == "__main__":
    main()
