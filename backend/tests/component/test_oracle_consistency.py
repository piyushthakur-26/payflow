"""With perfect extraction (the FakeLLM returns the labelled truth), the deterministic checks must produce exactly the
labelled reasons on every generated invoice. A failure here means the rules and the data generator disagree, and
every eval number built on them would be wrong.
"""

import asyncio

import pytest

from backend.agents.context import CheckFlags
from backend.rules.models import ReasonCode
from backend.tests.helpers import make_context, run_spec, world

R = ReasonCode
# Raised by the policy agent, which is not in this graph yet.
POLICY_CODES = {
    R.DUPLICATE_PAID, R.DUPLICATE_SUSPECTED, R.BANK_DETAILS_CHANGED, R.AMOUNT_OUTLIER, R.SPLIT_INVOICE_SUSPECTED,
    R.PRESSURE_LANGUAGE, R.WEEKEND_INVOICE, R.HIDDEN_TEXT, R.PROMPT_INJECTION,
}  # fmt: skip
NO_POLICY = CheckFlags(policy=False, injection=False, recheck=False)


@pytest.mark.slow
async def test_match_and_gst_reasons_equal_labels_on_every_invoice() -> None:
    sem = asyncio.Semaphore(8)

    async def diff(spec):
        async with sem:
            out = await run_spec(spec, make_context(checks=NO_POLICY))
        got = set(out["decision"]["reason_codes"]) - POLICY_CODES
        want = {c.value for c in spec.expected_reasons} - POLICY_CODES
        return (
            None if got == want else (spec.invoice_id, spec.scenario, sorted(got - want), sorted(want - got))
        )

    results = await asyncio.gather(*(diff(s) for s in world().invoices))
    mismatches = [r for r in results if r]
    assert mismatches == [], mismatches
