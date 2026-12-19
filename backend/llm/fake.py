"""Offline LLM for tests, CI and running the app without API keys.

It implements each prompt's contract deterministically:
- `extract_invoice`: returns the ground-truth fields from the dataset labels, matched by the file's SHA-256. This is
  an *oracle* extractor: offline runs measure the deterministic layers (matching, GST, policy, decision) as if
  extraction were perfect. A heavily degraded scan returns low confidence, and an unknown file returns an empty,
  low-confidence extraction, which the decision engine holds.
- `reread_fields`: the ground truth of just the requested fields.
- `explain_decision`: a template built from the reason codes.
- `baseline_decide`: approves anything without an obvious problem; offline baseline numbers are not meaningful
  and the eval report says so.
- `ask_plan` / `ask_answer`: keyword routing and a template answer.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.llm.base import LLMError, LLMResponse, LLMUsage, RenderedPrompt

LABEL_FILES = ("evals/datasets/labels.jsonl", "evals/datasets/handmade/labels.jsonl")
ROOT = Path(__file__).resolve().parents[2]
CRITICAL = ("vendor_gstin", "invoice_number", "invoice_date", "total", "lines")
TOTALS = ("subtotal", "cgst", "sgst", "igst", "round_off", "total")


@lru_cache
def _labels_by_hash() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for rel in LABEL_FILES:
        path = ROOT / rel
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    out[rec["sha256"]] = rec
    return out


class FakeLLM:
    name = "fake"

    def __init__(
        self,
        *,
        fail_prompts: set[str] | None = None,
        garbage_prompts: set[str] | None = None,
        misread: dict[str, Any] | None = None,
        reread_misread: dict[str, Any] | None = None,
    ) -> None:
        """`fail_prompts` raise, `garbage_prompts` return invalid JSON: used to test fail-closed paths.
        `misread` overrides fields of the first extraction (a model mistake); `reread_misread` does the same for
        re-reads (a mistake the model repeats).
        """
        self.fail_prompts = fail_prompts or set()
        self.garbage_prompts = garbage_prompts or set()
        self.misread = misread or {}
        self.reread_misread = reread_misread or {}
        self.calls: list[RenderedPrompt] = []

    @property
    def model(self) -> str:
        return "fake-1"

    async def complete(
        self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None
    ) -> LLMResponse:
        self.calls.append(prompt)
        if prompt.prompt_id in self.fail_prompts:
            raise LLMError(f"fake failure for {prompt.prompt_id}")
        if prompt.prompt_id in self.garbage_prompts:
            text = "this is not json"
        else:
            handler = getattr(self, f"_{prompt.prompt_id}", None)
            if handler is None:
                raise LLMError(f"FakeLLM has no handler for prompt {prompt.prompt_id}")
            text = handler(prompt)
        usage = LLMUsage(
            prompt_id=prompt.prompt_id,
            provider=self.name,
            model=self.model,
            input_tokens=len(prompt.system + prompt.user) // 4 + 258 * len(prompt.attachments),
            output_tokens=len(text) // 4,
        )
        return LLMResponse(text=text, usage=usage)

    # ------------------------------------------------------------------ prompt contracts
    def _truth(self, prompt: RenderedPrompt) -> dict[str, Any] | None:
        label = next((_labels_by_hash().get(a.sha256) for a in prompt.attachments), None)
        if label is None:
            return None
        truth = dict(label["truth"])
        unreadable = label.get("scan") == "heavy"
        truth["confidence"] = {k: (0.35 if unreadable else 0.97) for k in CRITICAL}
        return truth

    def _extract_invoice(self, prompt: RenderedPrompt) -> str:
        truth = self._truth(prompt)
        if truth is None:
            return json.dumps({"lines": [], "confidence": dict.fromkeys(CRITICAL, 0.2)})
        return json.dumps({**truth, **self.misread})

    def _reread_fields(self, prompt: RenderedPrompt) -> str:
        truth = self._truth(prompt)
        if truth is None:
            return json.dumps({"confidence": dict.fromkeys(CRITICAL, 0.2)})
        fields: list[str] = prompt.variables.get("fields", [])
        keep = {f for name in fields for f in (TOTALS if name == "totals" else (name,))}
        out = {k: v for k, v in truth.items() if k in keep}
        out.update({k: v for k, v in self.reread_misread.items() if k in keep})
        out["confidence"] = truth["confidence"]
        return json.dumps(out)

    def _judge_explanation(self, prompt: RenderedPrompt) -> str:
        """A strict, literal grader for offline runs: each reason's detail must appear in the explanation."""
        explanation = str(prompt.variables.get("explanation", "")).lower()
        reasons: list[dict[str, Any]] = prompt.variables.get("reasons", [])
        covered = sum(r["message"].lower()[:40] in explanation for r in reasons)
        complete = 5 if not reasons or covered == len(reasons) else max(1, 5 - 2 * (len(reasons) - covered))
        verb = {"APPROVE": "approv", "REJECT": "reject", "HOLD": "hold"}[
            str(prompt.variables.get("decision"))
        ]
        faithful = 5 if verb in explanation else 2
        return json.dumps({"faithful": faithful, "complete": complete, "clear": 4, "changes_decision": faithful < 3,
                           "invented": [], "comment": "literal check"})  # fmt: skip

    def _explain_decision(self, prompt: RenderedPrompt) -> str:
        decision = prompt.variables.get("decision", "HOLD")
        reasons: list[dict[str, Any]] = prompt.variables.get("reasons", [])
        if not reasons:
            return (
                "All checks passed: the invoice matches the purchase order and goods receipt, GST is correct and "
                "no fraud signals were found, so it was approved automatically."
            )
        lines = "; ".join(r["message"] for r in reasons[:4])
        verb = {"REJECT": "was rejected", "HOLD": "is on hold for a human approver"}.get(
            decision, "was reviewed"
        )
        return f"This invoice {verb}: {lines}."

    def _baseline_decide(self, prompt: RenderedPrompt) -> str:
        return json.dumps({"decision": "APPROVE", "reason_codes": [], "explanation": "offline placeholder"})

    def _ask_plan(self, prompt: RenderedPrompt) -> str:
        question = str(prompt.variables.get("question", "")).lower()
        if "why" in question:
            words = [w.strip("?.,") for w in question.split()]
            ref = next((w.upper() for w in words if any(ch.isdigit() for ch in w)), None)
            return json.dumps({"tool": "explain_invoice", "args": {"reference": ref}})
        if "vendor" in question:
            return json.dumps({"tool": "vendor_exceptions", "args": {}})
        if "held" in question or "hold" in question or "pending" in question:
            return json.dumps({"tool": "list_invoices", "args": {"status": "awaiting_approval"}})
        return json.dumps({"tool": "summary", "args": {}})

    def _ask_answer(self, prompt: RenderedPrompt) -> str:
        return str(prompt.variables.get("fallback_answer", "Here is what I found."))
