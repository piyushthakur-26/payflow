"""The explanation judge's sampling and the judge/human agreement maths."""

from __future__ import annotations

from evals.judge import JudgeScore, agreement, mentions_decision, sample


def test_sample_spreads_over_decisions() -> None:
    labels = [{"invoice_id": f"c{i}", "expected_decision": "APPROVE"} for i in range(40)]
    labels += [{"invoice_id": f"h{i}", "expected_decision": "HOLD"} for i in range(5)]
    labels += [{"invoice_id": "r0", "expected_decision": "REJECT"}]
    picked = sample(labels, 10, seed=1)
    decisions = [p["expected_decision"] for p in picked]
    assert len(picked) == 10 and decisions.count("REJECT") == 1 and decisions.count("HOLD") == 4
    assert sample(labels, 10, seed=1) == picked


def test_pass_needs_faithful_complete_and_nothing_invented() -> None:
    good = JudgeScore(faithful=5, complete=4, clear=3, changes_decision=False)
    assert good.passed
    assert not good.model_copy(update={"invented": ["a due date"]}).passed
    assert not good.model_copy(update={"changes_decision": True}).passed
    assert not good.model_copy(update={"complete": 3}).passed


def test_agreement_and_kappa() -> None:
    rows = [{"invoice_id": str(i), "judge_ok": j, "human_ok": h}
            for i, (j, h) in enumerate([("y", "y")] * 6 + [("n", "n")] * 2 + [("y", "n"), ("n", "y"), ("y", "")])]  # fmt: skip
    out = agreement(rows)
    assert out["n"] == 10 and out["agreement"] == 0.8
    assert out["cohen_kappa"] == round((0.8 - (0.7 * 0.7 + 0.3 * 0.3)) / (1 - 0.58), 3)
    assert out["disagreements"] == ["8", "9"]


def test_explanation_must_name_the_outcome() -> None:
    assert mentions_decision("HOLD", "This invoice is on hold because ...")
    assert mentions_decision("REJECT", "Rejected: already paid.")
    assert not mentions_decision("APPROVE", "The invoice looks fine.")
