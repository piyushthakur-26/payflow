# Explanation judge: rubric and calibration

The decision explanation is the one place where model wording reaches an approver. It cannot change the decision,
but it can mislead: name the wrong outcome, drop a reason, or invent a due date. `evals/judge.py` grades it.

## Rubric (`backend/agents/prompts/judge_explanation.yaml`)
The judge sees the decision and the reason codes with their details, never the invoice, and scores:

- **faithful** 1–5: same decision, only facts present in the reasons;
- **complete** 1–5: every listed reason conveyed;
- **clear** 1–5: plain and short enough that a finance person knows what to do next;
- **changes_decision**: suggests a different outcome;
- **invented**: facts not in the reasons.

An explanation **passes** with faithful ≥ 4, complete ≥ 4, no changed decision and nothing invented. A
deterministic check runs alongside: the explanation must name the outcome (approved / on hold / rejected).

## Calibration procedure
1. `python -m evals.judge --split dev --n 30 --llm cached` writes
   `evals/results/judge/<date>_dev_<llm>.csv`: 30 explanations spread over approve / hold / reject, with the judge's
   scores and an empty `human_ok` column.
2. A person reads each explanation next to its reasons and fills `human_ok` (`y`/`n`) using the pass rule above,
   without looking at the judge's columns first, and notes the reason in `human_note` for every `n`.
3. `python -m evals.judge --agreement <csv>` reports raw agreement, Cohen's kappa and the disagreeing invoices.
4. Disagreements are read one by one. If the judge is systematically stricter or looser, the rubric is changed
   (and the prompt version bumped), not the threshold.

The judge is trusted for trend reporting only if agreement is at least 85% and kappa at least 0.6 on the
30-explanation sample.

## Results
| Date | Sample | Judge pass rate | Agreement | Kappa | Notes |
|---|---|---|---|---|---|
| – | – | – | – | – | not yet graded |
