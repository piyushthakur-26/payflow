"""With perfect extraction (the FakeLLM returns the labelled truth), the deterministic checks and the policy agent
must produce exactly the labelled decision and reasons on every generated invoice. A failure here means the rules and
the data generator disagree, and every eval number built on them would be wrong.
"""

import asyncio

import pytest

from backend.tests.helpers import make_context, run_spec, world


@pytest.mark.slow
async def test_decisions_and_reasons_equal_labels_on_every_invoice() -> None:
    sem = asyncio.Semaphore(8)

    async def diff(spec):
        async with sem:
            out = await run_spec(spec, make_context())
        got = (out["decision"]["decision"], set(out["decision"]["reason_codes"]))
        want = (spec.expected_decision.value, {c.value for c in spec.expected_reasons})
        return None if got == want else (spec.invoice_id, spec.scenario, got, want)

    results = await asyncio.gather(*(diff(s) for s in world().invoices))
    mismatches = [r for r in results if r]
    assert mismatches == [], mismatches
